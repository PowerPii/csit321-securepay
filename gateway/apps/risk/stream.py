"""v2 streaming risk (docs/v2/STREAMING-RISK.md).

Screening scores each attempt on its own, from counts of what came before it. The stream
processor watches the flow of what happens *after* screening (issuer declines, blocks,
approvals, refunds, chargebacks) and spots patterns across many payments as they happen:

    ip_failed_burst          many failed payments from one network in a few minutes
    bin_failed_burst         many failed payments on one card range (BIN), any network
    merchant_decline_spike   one shop's payments suddenly failing at a high rate
    merchant_refund_spike    one shop refunding far more than its usual hourly rate
    merchant_dispute_burst   several chargebacks against one shop in a day

The event log is the outbox the gateway already writes in the same transaction as every
status change (CONTRIBUTING rule 3), read in id order from a cursor, the way a Kafka or
Redpanda consumer reads a topic. Window state is per-minute counters in Postgres. A pattern
opens a StreamSignal; an open `verify` signal feeds back into screening as a review-list hit
(apps.risk.pipeline.DbRiskLists), so the next attempt from that network, card range or shop
must enter a verification code until the signal expires or an analyst clears it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.common.timefmt import rfc3339
from apps.events.models import EventType, OutboxEvent
from apps.risk.models import ScreeningEvent, StreamCounter, StreamCursor, StreamSignal

logger = logging.getLogger(__name__)

CURSOR = "risk"
BATCH = 500
KEEP_DAYS = 8  # counters: the refund baseline looks back 7 days

FAILED = (EventType.PAYMENT_DECLINED, EventType.PAYMENT_BLOCKED)


@dataclass(frozen=True)
class StreamRule:
    code: str
    kind: str  # ip, bin, merchant
    metric: str
    window_minutes: int
    threshold: float
    action: str  # verify or alert
    hold_minutes: int  # how long the signal stays open after it last fired
    text: str
    min_rate: float | None = None  # merchant_decline_spike: failed / (failed + approved)
    baseline_multiple: float | None = None  # refund spike: times the usual hourly rate


RULES: tuple[StreamRule, ...] = (
    StreamRule("ip_failed_burst", "ip", "failed", 10, 5, "verify", 60,
               "{value:g} failed payments from one network in {window} minutes"),
    StreamRule("bin_failed_burst", "bin", "failed", 10, 10, "verify", 60,
               "{value:g} failed payments on cards {display} in {window} minutes"),
    StreamRule("merchant_decline_spike", "merchant", "failed", 15, 10, "verify", 30,
               "{value:g} failed payments in {window} minutes ({rate:.0%} of attempts)",
               min_rate=0.5),
    StreamRule("merchant_refund_spike", "merchant", "refunds", 60, 5, "alert", 24 * 60,
               "{value:g} refunds in the last hour, {multiple:.1f}x the usual rate",
               baseline_multiple=3.0),
    StreamRule("merchant_dispute_burst", "merchant", "disputes", 24 * 60, 3, "alert", 24 * 60,
               "{value:g} chargebacks in 24 hours"),
)


def rules() -> tuple[StreamRule, ...]:
    """The rules, with thresholds overridable in GATEWAY_RULES["STREAM_THRESHOLDS"]."""
    overrides = settings.GATEWAY_RULES.get("STREAM_THRESHOLDS", {})
    if not overrides:
        return RULES
    from dataclasses import replace

    return tuple(replace(r, threshold=overrides.get(r.code, r.threshold)) for r in RULES)


def minute(dt):
    return dt.replace(second=0, microsecond=0)


# --- reading the log ------------------------------------------------------------------------

def _keys_for(event: OutboxEvent, screening: ScreeningEvent | None) -> list[tuple[str, str, str, int]]:
    """(kind, key, metric, amount) increments for one event."""
    merchant = event.merchant.public_id
    t = event.type
    out = []
    if t in FAILED:
        out.append(("merchant", merchant, "failed", 1))
        if screening is not None and screening.ip_hash:
            out.append(("ip", screening.ip_hash, "failed", 1))
        if screening is not None and screening.card_bin:
            out.append(("bin", screening.card_bin, "failed", 1))
    elif t == EventType.PAYMENT_AUTHORISED:
        out.append(("merchant", merchant, "approved", 1))
    elif t == EventType.REFUND_COMPLETED:
        out.append(("merchant", merchant, "refunds", 1))
    elif t == EventType.DISPUTE_CREATED:
        out.append(("merchant", merchant, "disputes", 1))
    return out


UPSERT = """
INSERT INTO risk_streamcounter (kind, key, metric, livemode, bucket, value)
SELECT * FROM unnest(%s::varchar[], %s::varchar[], %s::varchar[], %s::boolean[],
                     %s::timestamptz[], %s::bigint[])
ON CONFLICT (kind, key, metric, livemode, bucket)
DO UPDATE SET value = risk_streamcounter.value + EXCLUDED.value
"""


def _increment(rows: dict[tuple, int]) -> None:
    """Add to the per-minute counters in one statement (insert, or add on conflict)."""
    if not rows:
        return
    columns = list(zip(*((*k, v) for k, v in rows.items()), strict=True))
    with connection.cursor() as cur:
        cur.execute(UPSERT, [list(c) for c in columns])


def _cursor() -> StreamCursor | None:
    found = StreamCursor.objects.select_for_update(skip_locked=True).filter(name=CURSOR).first()
    if found is not None:
        return found
    if StreamCursor.objects.filter(name=CURSOR).exists():
        return None  # another worker holds it
    # First run: start at the end of the log, so years of history are not replayed at once.
    last = OutboxEvent.objects.order_by("-id").values_list("id", flat=True).first() or 0
    StreamCursor.objects.get_or_create(name=CURSOR, defaults={"last_event_id": last,
                                                              "updated_at": timezone.now()})
    return StreamCursor.objects.select_for_update(skip_locked=True).filter(name=CURSOR).first()


def process(now=None, limit: int = BATCH) -> int:
    """Read the next events, update the windows, evaluate the rules for the keys touched.
    Returns how many events were read. Exactly once per event: the cursor moves in the
    same transaction as the counters."""
    now = now or timezone.now()
    lag = timedelta(seconds=settings.GATEWAY_RULES["STREAM_LAG_SECONDS"])
    with transaction.atomic():
        cur = _cursor()
        if cur is None:
            return 0
        events = list(OutboxEvent.objects.select_related("merchant", "payment")
                      .filter(id__gt=cur.last_event_id, created_at__lte=now - lag)
                      .order_by("id")[:limit])
        if not events:
            cur.updated_at = now
            cur.save(update_fields=["updated_at"])
            return 0
        screenings = {s.payment_id: s for s in ScreeningEvent.objects.filter(
            payment_id__in={e.payment_id for e in events if e.type in FAILED})}
        rows: dict[tuple, int] = {}
        touched: set[tuple[str, str, bool]] = set()
        for e in events:
            live = e.payment.livemode
            for kind, key, metric, amount in _keys_for(e, screenings.get(e.payment_id)):
                k = (kind, key, metric, live, minute(e.created_at))
                rows[k] = rows.get(k, 0) + amount
                touched.add((kind, key, live))
        _increment(rows)
        cur.last_event_id = events[-1].id
        cur.processed += len(events)
        cur.updated_at = now
        cur.save(update_fields=["last_event_id", "processed", "updated_at"])
        for kind, key, live in sorted(touched):
            evaluate(kind, key, live, now=now)
    return len(events)


# --- windows and rules ----------------------------------------------------------------------

def window_sum(kind: str, key: str, metric: str, livemode: bool, start, end) -> int:
    return (StreamCounter.objects.filter(kind=kind, key=key, metric=metric, livemode=livemode,
                                         bucket__gte=minute(start), bucket__lte=minute(end))
            .aggregate(t=Sum("value"))["t"] or 0)


def _display(kind: str, key: str) -> tuple[str, object]:
    """(what analysts see, the merchant or None)."""
    if kind == "merchant":
        from apps.merchants.models import Merchant

        m = Merchant.objects.filter(public_id=key).first()
        return (m.name if m else key), m
    if kind == "bin":
        return f"{key[:6]}••••••", None
    return f"network #{key[:8]}", None  # an IP hash: never the address


def evaluate(kind: str, key: str, livemode: bool, now=None) -> list[StreamSignal]:
    """Check every rule for this key now; open or extend signals. Returns those that fired."""
    now = now or timezone.now()
    fired = []
    for rule in rules():
        if rule.kind != kind:
            continue
        start = now - timedelta(minutes=rule.window_minutes - 1)
        value = window_sum(kind, key, rule.metric, livemode, start, now)
        if value < rule.threshold:
            continue
        extra = {}
        if rule.min_rate is not None:
            approved = window_sum(kind, key, "approved", livemode, start, now)
            rate = value / (value + approved)
            if rate < rule.min_rate:
                continue
            extra["rate"] = rate
        if rule.baseline_multiple is not None:
            base_start = start - timedelta(days=7)
            before = window_sum(kind, key, rule.metric, livemode, base_start,
                                start - timedelta(minutes=1))
            hourly = before / (7 * 24)
            usual = max(hourly * rule.window_minutes / 60, 1 / rule.baseline_multiple)
            multiple = value / usual
            if multiple < rule.baseline_multiple:
                continue
            extra["multiple"] = multiple
        fired.append(_open(rule, kind, key, livemode, value, now, extra))
    return fired


def _open(rule: StreamRule, kind: str, key: str, livemode: bool, value: float, now,
          extra: dict) -> StreamSignal:
    display, merchant = _display(kind, key)
    detail = rule.text.format(value=value, window=rule.window_minutes, display=display,
                              **extra)[:200]
    expires = now + timedelta(minutes=rule.hold_minutes)
    signal = (StreamSignal.objects.select_for_update()
              .filter(rule=rule.code, kind=kind, key=key, livemode=livemode,
                      status=StreamSignal.Status.OPEN).first())
    if signal is not None and signal.expires_at <= now:
        signal.status = StreamSignal.Status.EXPIRED
        signal.save(update_fields=["status"])
        signal = None
    if signal is not None:
        signal.value, signal.detail, signal.last_fired_at = value, detail, now
        signal.expires_at = max(signal.expires_at, expires)
        signal.times_fired += 1
        signal.save(update_fields=["value", "detail", "last_fired_at", "expires_at",
                                   "times_fired"])
        return signal
    signal = StreamSignal.objects.create(
        rule=rule.code, kind=kind, key=key, display=display, merchant=merchant,
        livemode=livemode, action=rule.action, value=value, threshold=rule.threshold,
        detail=detail, opened_at=now, last_fired_at=now, expires_at=expires)
    logger.warning("Stream signal %s %s: %s", signal.public_id, rule.code, detail)
    return signal


# --- what screening and the dashboard read ---------------------------------------------------

def active_watches(*, ip_hash: str, card_bin: str, merchant_id: str, livemode: bool,
                   now=None) -> list[StreamSignal]:
    """Open `verify` signals that match this attempt (called inside screening's budget)."""
    from django.db.models import Q

    now = now or timezone.now()
    q = Q(kind="merchant", key=merchant_id)
    if ip_hash:
        q |= Q(kind="ip", key=ip_hash)
    if card_bin:
        q |= Q(kind="bin", key=card_bin)
    return list(StreamSignal.objects.filter(
        q, status=StreamSignal.Status.OPEN, action=StreamSignal.Action.VERIFY,
        livemode=livemode, expires_at__gt=now))


def expire(now=None) -> int:
    now = now or timezone.now()
    return StreamSignal.objects.filter(status=StreamSignal.Status.OPEN,
                                       expires_at__lte=now).update(
        status=StreamSignal.Status.EXPIRED)


def prune(now=None) -> int:
    now = now or timezone.now()
    deleted, _ = StreamCounter.objects.filter(
        bucket__lt=now - timedelta(days=KEEP_DAYS)).delete()
    return deleted


_last_tidy = 0.0


def run_due(now=None) -> int:
    """The worker's job, every pass (about once a second): read what is new; every minute,
    expire old signals and drop old counters."""
    global _last_tidy
    import time

    done = 0
    while True:  # catch up after a pause, one batch per transaction
        n = process(now)
        done += n
        if n < BATCH:
            break
    if time.monotonic() - _last_tidy > 60:
        _last_tidy = time.monotonic()
        expire(now)
        prune(now)
    return done


def signal_to_dict(s: StreamSignal) -> dict:
    return {
        "id": s.public_id, "rule": s.rule, "kind": s.kind, "display": s.display,
        "merchant_id": s.merchant.public_id if s.merchant_id else None,
        "livemode": s.livemode, "action": s.action,
        "status": (StreamSignal.Status.EXPIRED if s.status == StreamSignal.Status.OPEN
                   and s.expires_at <= timezone.now() else s.status),
        "value": s.value, "threshold": s.threshold, "detail": s.detail,
        "times_fired": s.times_fired, "opened_at": rfc3339(s.opened_at),
        "last_fired_at": rfc3339(s.last_fired_at), "expires_at": rfc3339(s.expires_at),
        "cleared_at": rfc3339(s.cleared_at), "cleared_by": s.cleared_by or None,
    }


def overview(livemode: bool = False, now=None) -> dict:
    now = now or timezone.now()
    cur = StreamCursor.objects.filter(name=CURSOR).first()
    last = cur.last_event_id if cur else 0
    behind = OutboxEvent.objects.filter(id__gt=last).count() if cur else None
    signals = (StreamSignal.objects.select_related("merchant").filter(livemode=livemode)
               .order_by("-last_fired_at", "-id")[:50])
    return {
        "object": "stream_overview", "livemode": livemode,
        "processor": {"last_event_id": last, "processed": cur.processed if cur else 0,
                      "updated_at": rfc3339(cur.updated_at) if cur else None,
                      "behind": behind,
                      "lag_seconds": settings.GATEWAY_RULES["STREAM_LAG_SECONDS"]},
        "open": StreamSignal.objects.filter(livemode=livemode,
                                            status=StreamSignal.Status.OPEN,
                                            expires_at__gt=now).count(),
        "rules": [{"code": r.code, "kind": r.kind, "metric": r.metric,
                   "window_minutes": r.window_minutes, "threshold": r.threshold,
                   "action": r.action, "hold_minutes": r.hold_minutes,
                   "min_rate": r.min_rate, "baseline_multiple": r.baseline_multiple}
                  for r in rules()],
        "signals": [signal_to_dict(s) for s in signals],
    }


def clear(signal: StreamSignal, staff_id: str) -> StreamSignal:
    signal.status, signal.cleared_at, signal.cleared_by = (StreamSignal.Status.CLEARED,
                                                          timezone.now(), staff_id)
    signal.save(update_fields=["status", "cleared_at", "cleared_by"])
    return signal
