"""v2 streaming risk: the event log, windows, signals and the feedback into screening."""
import itertools
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.events.models import EventType, OutboxEvent
from apps.payments.models import Payment
from apps.risk import hashing, stream
from apps.risk.models import ScreeningEvent, StreamCounter, StreamCursor, StreamSignal

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

_seq = itertools.count(100)


def soon(seconds=5):
    return timezone.now() + timedelta(seconds=seconds)


def new_payment(shop, **extra):
    from conftest import valid_body

    r = shop.create_payment(valid_body(**extra))
    assert r.status_code == 201, r.content
    return Payment.objects.get(public_id=r.json()["id"])


def event(payment, type_, *, ip="198.51.100.7", card_bin="411111", at=None):
    """An outbox event as the gateway writes it, and the screening record behind a failure."""
    at = at or timezone.now()
    if type_ in stream.FAILED and not hasattr(payment, "screening"):
        ScreeningEvent.objects.create(
            payment=payment, merchant=payment.merchant, occurred_at=at, amount=payment.amount,
            ip_hash=hashing.ip_hash(ip), card_bin=card_bin, outcome="allow")
    return OutboxEvent.objects.create(merchant=payment.merchant, payment=payment, type=type_,
                                      sequence=next(_seq), payload={}, created_at=at)


def start_cursor():
    """Begin reading at the start of the log (the first run otherwise starts at its end)."""
    StreamCursor.objects.create(name=stream.CURSOR, last_event_id=0)


@pytest.fixture
def cursor(db):
    start_cursor()


# --- the log and the windows ---------------------------------------------------------------

def test_first_run_starts_at_the_end_of_the_log(shop):
    p = new_payment(shop)
    event(p, EventType.PAYMENT_DECLINED, at=timezone.now() - timedelta(minutes=1))
    assert stream.process(now=soon()) == 0
    assert StreamCursor.objects.get().last_event_id == OutboxEvent.objects.get().id
    assert not StreamCounter.objects.exists()


def test_each_event_is_counted_once_and_only_after_the_lag(shop, cursor):
    p = new_payment(shop)
    e = event(p, EventType.PAYMENT_DECLINED)
    assert stream.process(now=e.created_at + timedelta(seconds=1)) == 0  # inside the lag
    assert stream.process(now=soon()) == 1
    assert stream.process(now=soon()) == 0  # never again
    counts = {(c.kind, c.metric): c.value for c in StreamCounter.objects.all()}
    assert counts == {("merchant", "failed"): 1, ("ip", "failed"): 1, ("bin", "failed"): 1}
    assert StreamCursor.objects.get().processed == 1


def test_card_testing_from_one_network_opens_a_verify_signal(shop, cursor):
    for _ in range(4):
        event(new_payment(shop), EventType.PAYMENT_DECLINED)
    stream.process(now=soon())
    assert not StreamSignal.objects.exists()  # 4 is below the threshold of 5

    event(new_payment(shop), EventType.PAYMENT_BLOCKED)
    stream.process(now=soon())
    signal = StreamSignal.objects.get(rule="ip_failed_burst")
    assert (signal.kind, signal.action, signal.status, signal.value) == ("ip", "verify",
                                                                         "open", 5)
    assert signal.key == hashing.ip_hash("198.51.100.7")
    assert "198.51" not in signal.display  # analysts never see the address
    assert signal.public_id.startswith("sig_")

    # Firing again extends the same signal; it never opens a second one.
    event(new_payment(shop), EventType.PAYMENT_DECLINED)
    stream.process(now=soon())
    signal.refresh_from_db()
    assert (signal.times_fired, signal.value) == (2, 6)
    assert StreamSignal.objects.count() == 1


def test_a_shop_failing_at_a_high_rate_but_not_a_busy_healthy_one(shop, other_shop, cursor,
                                                                  settings):
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "STREAM_THRESHOLDS": {"ip_failed_burst": 1000,
                                                    "bin_failed_burst": 1000}}
    for i in range(10):  # 10 failures, 2 approvals: 83% failing
        event(new_payment(shop), EventType.PAYMENT_DECLINED, ip=f"203.0.113.{i}")
    for _ in range(2):
        event(new_payment(shop), EventType.PAYMENT_AUTHORISED)
    for i in range(10):  # 10 failures among 20 approvals: 33%, a normal busy day
        event(new_payment(other_shop), EventType.PAYMENT_DECLINED, ip=f"192.0.2.{i}")
    for _ in range(20):
        event(new_payment(other_shop), EventType.PAYMENT_AUTHORISED)
    stream.process(now=soon())
    signals = list(StreamSignal.objects.all())
    assert [(s.rule, s.merchant) for s in signals] == [("merchant_decline_spike",
                                                        shop.merchant)]
    assert "83% of attempts" in signals[0].detail


def test_refund_spike_against_the_shop_usual_rate(shop, cursor):
    p = new_payment(shop)
    # A steady week: about 2 refunds an hour, 7 days ago up to an hour ago.
    old = timezone.now() - timedelta(days=3)
    StreamCounter.objects.create(kind="merchant", key=shop.merchant.public_id,
                                 metric="refunds", bucket=stream.minute(old), value=336)
    for _ in range(5):
        event(p, EventType.REFUND_COMPLETED)
    stream.process(now=soon())
    assert not StreamSignal.objects.exists()  # 5 an hour is not 3x a usual 2

    for _ in range(2):
        event(p, EventType.REFUND_COMPLETED)
    stream.process(now=soon())
    signal = StreamSignal.objects.get()
    assert (signal.rule, signal.action, signal.value) == ("merchant_refund_spike", "alert", 7)
    assert "3.5x the usual rate" in signal.detail


def test_chargeback_burst(shop, cursor):
    p = new_payment(shop)
    for _ in range(3):
        event(p, EventType.DISPUTE_CREATED)
    stream.process(now=soon())
    assert StreamSignal.objects.get().rule == "merchant_dispute_burst"


def test_test_traffic_never_flags_live(shop, cursor):
    for _ in range(5):
        event(new_payment(shop), EventType.PAYMENT_DECLINED)
    stream.process(now=soon())
    signal = StreamSignal.objects.get()
    assert signal.livemode is False
    ip = hashing.ip_hash("198.51.100.7")
    assert stream.active_watches(ip_hash=ip, card_bin="", merchant_id="mer_x", livemode=False)
    assert not stream.active_watches(ip_hash=ip, card_bin="", merchant_id="mer_x",
                                     livemode=True)


def test_signals_expire_and_old_counters_go(shop, cursor):
    for _ in range(5):
        event(new_payment(shop), EventType.PAYMENT_DECLINED)
    stream.process(now=soon())
    later = timezone.now() + timedelta(hours=2)
    ip = hashing.ip_hash("198.51.100.7")
    assert not stream.active_watches(ip_hash=ip, card_bin="", merchant_id="", livemode=False,
                                     now=later)
    assert stream.expire(later) == 1
    assert StreamSignal.objects.get().status == "expired"
    counters = StreamCounter.objects.count()
    assert stream.prune(timezone.now() + timedelta(days=9)) == counters
    assert not StreamCounter.objects.exists()


def test_the_worker_runs_the_job():
    from apps.events.management.commands import run_worker

    assert run_worker.stream_risk in run_worker.JOBS


# --- the feedback into screening ------------------------------------------------------------

def test_an_open_signal_asks_the_next_attempt_from_that_network_for_a_code(shop, fake_sim,
                                                                         mailoutbox, cursor):
    browser = APIClient(REMOTE_ADDR="198.51.100.7")
    card = {"expiry_month": 12, "expiry_year": 2030, "cvc": "123", "privacy_consent": True}

    def pay(number):
        p = new_payment(shop)
        base = f"/checkout/{p.checkout_session_id}"
        browser.post(f"{base}/card", {**card, "number": number}, format="json")
        return p, browser.post(f"{base}/submit", {}, format="json")

    for _ in range(5):  # card testing: five cards the bank declines
        p, r = pay("4000000000000002")
        p.refresh_from_db()
        assert p.status == "declined", r.content
    assert stream.process(now=soon()) >= 5
    assert StreamSignal.objects.filter(rule="ip_failed_burst", status="open").exists()

    p, r = pay("4242424242424242")  # a good card from the same network
    assert r.json()["status"] == "verification_required", r.content
    record = ScreeningEvent.objects.get(payment=p)
    assert record.reasons == ["stream_ip"]
    factor = record.explanation["factors"][0]
    assert factor["source"] == "stream"
    assert factor["text"] == "This network had a burst of failed payments just now"

    other = APIClient(REMOTE_ADDR="192.0.2.50")  # another network is not affected
    q = new_payment(shop)
    other.post(f"/checkout/{q.checkout_session_id}/card",
               {**card, "number": "4242424242424242"}, format="json")
    assert other.post(f"/checkout/{q.checkout_session_id}/submit", {},
                      format="json").json()["status"] != "verification_required"


# --- the dashboard API ----------------------------------------------------------------------

def test_analysts_see_signals_and_clear_one(staff_client, shop, cursor):
    for _ in range(5):
        event(new_payment(shop), EventType.PAYMENT_DECLINED)
    stream.process(now=soon())
    analyst = staff_client("fraud_analyst")
    data = analyst.get("/internal/fraud/stream").json()
    assert data["open"] == 1 and data["processor"]["behind"] == 0
    assert {r["code"] for r in data["rules"]} >= {"ip_failed_burst", "merchant_refund_spike"}
    sig = data["signals"][0]
    assert sig["rule"] == "ip_failed_burst" and sig["status"] == "open"

    r = analyst.post(f"/internal/fraud/stream/signals/{sig['id']}/clear")
    assert r.status_code == 200 and r.json()["status"] == "cleared"
    assert analyst.post(f"/internal/fraud/stream/signals/{sig['id']}/clear").status_code == 409
    assert analyst.post("/internal/fraud/stream/signals/sig_nope/clear").status_code == 404
    assert AuditEvent.objects.filter(action="risk.stream_signal_cleared",
                                     target_id=sig["id"]).exists()
    assert not stream.active_watches(ip_hash=hashing.ip_hash("198.51.100.7"), card_bin="",
                                     merchant_id="", livemode=False)
    assert analyst.get("/internal/fraud/stream?mode=live").json()["signals"] == []

    operator = staff_client("merchant_operator", merchant=shop.merchant)
    assert operator.get("/internal/fraud/stream").status_code == 403
