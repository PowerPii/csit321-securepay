"""v2 settlement files (docs/v2/SETTLEMENT-FILES.md).

After each Singapore day ends, the worker writes one CSV per merchant and mode that had money
move that day. Every row is one journal entry; every amount comes from the entry's own ledger
lines, so the file always agrees with the books:

    net      = the change in the merchant's available balance
    fees     = our processing, FX and dispute fees (negative)
    reserve  = reserve held (negative) or released (positive)
    payout   = money sent to the merchant's bank (negative)
    gross    = net - fees - reserve - payout   (the shopper's money: + capture, - refund)

So for every row and for the day, gross + fees + reserve + payout = net, and
opening available + net = closing available. The summary records both checks.
"""
import csv
import hashlib
import io
import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.common.ids import new_id
from apps.common.timefmt import rfc3339
from apps.fx.currencies import CURRENCIES, SETTLEMENT
from apps.ledger.models import JournalEntry, JournalLine, LedgerAccount, SettlementFile

logger = logging.getLogger(__name__)

SGT = ZoneInfo("Asia/Singapore")
Kind = LedgerAccount.Kind

COLUMNS = [
    "entry_id", "type", "posted_at", "occurred_at", "payment_id", "payment_reference",
    "order_reference", "refund_id", "payout_id", "dispute_id", "acquirer",
    "presentment_currency", "presentment_amount", "fx_rate", "settlement_currency",
    "gross", "fee", "fx_fee", "dispute_fee", "fees", "reserve", "payout", "net",
    "payout_status", "bank_reference", "description",
]
MONEY = ("gross", "fee", "fx_fee", "dispute_fee", "fees", "reserve", "payout", "net")


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """The Singapore day as [start, end) in UTC-aware datetimes."""
    start = datetime.combine(day, time.min, tzinfo=SGT)
    return start, start + timedelta(days=1)


def sgt_today(now=None) -> date:
    return (now or timezone.now()).astimezone(SGT).date()


def cents(value: int) -> str:
    """SGD cents as a plain decimal string: 4590 -> '45.90', -163 -> '-1.63'."""
    return f"{Decimal(value) / 100:.2f}"


def presentment(amount: int, code: str) -> str:
    minor = CURRENCIES.get(code, {"minor": 2})["minor"]
    return f"{Decimal(amount) / (10 ** minor):.{minor}f}"


def split_entry(entry: JournalEntry) -> dict:
    """The merchant's view of one entry, in SGD cents, from its lines."""
    out = dict.fromkeys(MONEY, 0)
    available = 0
    for line in entry.lines.all():
        kind = line.account.kind
        if kind == Kind.MERCHANT_AVAILABLE:
            available += line.amount
        elif kind == Kind.MERCHANT_RESERVE:
            out["reserve"] += line.amount  # a credit (held) is negative
        elif kind == Kind.FEE_REVENUE:
            key = line.memo if line.memo in ("fx_fee", "dispute_fee") else "fee"
            out[key] += line.amount  # fees are credits to us: negative for the merchant
    out["fees"] = out["fee"] + out["fx_fee"] + out["dispute_fee"]
    out["net"] = -available
    if entry.kind == JournalEntry.Kind.PAYOUT:
        out["payout"] = out["net"]
    out["gross"] = out["net"] - out["fees"] - out["reserve"] - out["payout"]
    return out


def _row(entry: JournalEntry, money: dict) -> dict:
    p, r, po = entry.payment, entry.refund, entry.payout
    dispute_id = entry.source_id if entry.kind in (JournalEntry.Kind.DISPUTE,
                                                   JournalEntry.Kind.DISPUTE_WON) else ""
    pres_cur = pres_amt = fx = ""
    if p is not None and entry.kind in (JournalEntry.Kind.CAPTURE, JournalEntry.Kind.REFUND):
        pres_cur = p.currency
        amount = r.amount if r is not None else (p.captured_amount or p.amount)
        pres_amt = presentment(amount, p.currency)
        fx = "" if p.currency == SETTLEMENT else f"{p.fx_rate.normalize()}"
    return {
        "entry_id": entry.public_id,
        "type": entry.kind,
        "posted_at": entry.posted_at.astimezone(SGT).isoformat(timespec="seconds"),
        "occurred_at": entry.occurred_at.astimezone(SGT).isoformat(timespec="seconds"),
        "payment_id": p.public_id if p else "",
        "payment_reference": p.reference if p else "",
        "order_reference": p.order_reference if p else "",
        "refund_id": r.public_id if r else "",
        "payout_id": po.public_id if po else "",
        "dispute_id": dispute_id,
        "acquirer": p.acquirer if p else "",
        "presentment_currency": pres_cur,
        "presentment_amount": pres_amt,
        "fx_rate": fx,
        "settlement_currency": SETTLEMENT,
        **{k: cents(money[k]) for k in MONEY},
        "payout_status": po.status if po else "",
        "bank_reference": (po.bank_reference if po else "") or "",
        "description": entry.description,
    }


def _balances_before(merchant, livemode: bool, when: datetime) -> dict:
    """Available and reserve from every line posted before `when`."""
    out = {}
    for kind, name in ((Kind.MERCHANT_AVAILABLE, "available"),
                       (Kind.MERCHANT_RESERVE, "reserve")):
        total = (JournalLine.objects.filter(account__kind=kind, account__merchant=merchant,
                                            account__livemode=livemode,
                                            account__currency=SETTLEMENT,
                                            entry__posted_at__lt=when)
                 .aggregate(t=Sum("amount"))["t"] or 0)
        out[name] = -total  # both are credit-normal
    return out


def build(merchant, day: date, *, livemode: bool = False) -> tuple[str, dict, int]:
    """(csv text, summary, data rows) for one merchant's day. Reads only; writes nothing."""
    start, end = day_bounds(day)
    entries = (JournalEntry.objects
               .filter(merchant=merchant, livemode=livemode, posted_at__gte=start,
                       posted_at__lt=end)
               .select_related("payment", "refund", "payout")
               .prefetch_related("lines__account").order_by("posted_at", "id"))
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    totals = dict.fromkeys(MONEY, 0)
    counts: dict[str, int] = {}
    rows = 0
    for entry in entries:
        money = split_entry(entry)
        for k in MONEY:
            totals[k] += money[k]
        counts[entry.kind] = counts.get(entry.kind, 0) + 1
        writer.writerow(_row(entry, money))
        rows += 1
    total_row = dict.fromkeys(COLUMNS, "")
    total_row.update({"type": "total", "settlement_currency": SETTLEMENT,
                      **{k: cents(totals[k]) for k in MONEY},
                      "description": f"{rows} entries"})
    writer.writerow(total_row)

    opening = _balances_before(merchant, livemode, start)
    closing = _balances_before(merchant, livemode, end)
    summary = {
        "opening_available": opening["available"], "opening_reserve": opening["reserve"],
        "gross": totals["gross"], "fees": totals["fees"], "reserve": totals["reserve"],
        "payouts": totals["payout"], "net": totals["net"],
        "closing_available": closing["available"], "closing_reserve": closing["reserve"],
        "counts": counts,
        # Both identities hold by construction; recorded so a reader can see it checked.
        "balanced": (totals["gross"] + totals["fees"] + totals["reserve"] + totals["payout"]
                     == totals["net"]
                     and opening["available"] + totals["net"] == closing["available"]
                     and opening["reserve"] - totals["reserve"] == closing["reserve"]),
    }
    return buf.getvalue(), summary, rows


def generate(merchant, day: date, *, livemode: bool = False) -> SettlementFile | None:
    """Write the file for one merchant's day, once. Returns the file, the existing one if it
    was already written, or None when no money moved that day."""
    existing = SettlementFile.objects.filter(merchant=merchant, livemode=livemode,
                                             business_date=day).first()
    if existing:
        return existing
    content, summary, rows = build(merchant, day, livemode=livemode)
    if rows == 0:
        return None
    try:
        with transaction.atomic():
            f = SettlementFile(public_id=new_id("stl"), merchant=merchant, livemode=livemode,
                               business_date=day, currency=SETTLEMENT, row_count=rows,
                               summary=summary, content=content,
                               sha256=hashlib.sha256(content.encode()).hexdigest())
            f.save(force_insert=True)
            return f
    except IntegrityError:  # another worker wrote it first
        return SettlementFile.objects.get(merchant=merchant, livemode=livemode,
                                          business_date=day)


def _pairs(day: date) -> set[tuple[int, bool]]:
    """(merchant pk, livemode) of every entry posted on `day` (Singapore)."""
    start, end = day_bounds(day)
    return set(JournalEntry.objects.filter(posted_at__gte=start, posted_at__lt=end)
               .values_list("merchant_id", "livemode").distinct())


def generate_day(day: date) -> list[SettlementFile]:
    """Files for every merchant and mode with entries posted on `day` (Singapore)."""
    from apps.merchants.models import Merchant

    made = []
    for merchant_id, livemode in sorted(_pairs(day)):
        f = generate(Merchant.objects.get(pk=merchant_id), day, livemode=livemode)
        if f is not None:
            made.append(f)
    return made


def due_days(now=None) -> list[date]:
    """Days whose files may be written now: ended at least SETTLEMENT_FILE_DELAY_MINUTES ago
    (so an entry still committing at midnight is not missed), within the catch-up window."""
    now = now or timezone.now()
    rules = settings.GATEWAY_RULES
    last = sgt_today(now - timedelta(minutes=rules["SETTLEMENT_FILE_DELAY_MINUTES"])) \
        - timedelta(days=1)
    return [last - timedelta(days=i)
            for i in range(rules["SETTLEMENT_FILE_CATCHUP_DAYS"] - 1, -1, -1)]


_next_check = 0.0


def run_due(now=None) -> int:
    """The worker's job: write any missing file for the due days. Checks every 5 minutes."""
    global _next_check
    import time as _time

    if now is None:
        if _time.monotonic() < _next_check:
            return 0
        _next_check = _time.monotonic() + 300
    from apps.merchants.models import Merchant

    made = 0
    for day in due_days(now):
        done = set(SettlementFile.objects.filter(business_date=day)
                   .values_list("merchant_id", "livemode"))
        for merchant_id, livemode in sorted(_pairs(day) - done):
            if generate(Merchant.objects.get(pk=merchant_id), day, livemode=livemode):
                made += 1
    if made:
        logger.info("Wrote %d settlement file(s)", made)
    return made


def filename(f: SettlementFile) -> str:
    mode = "live" if f.livemode else "test"
    return f"securepay-settlement-{f.merchant.public_id}-{f.business_date.isoformat()}-{mode}.csv"


def to_dict(f: SettlementFile, base: str = "/v1/settlement_files") -> dict:
    return {
        "id": f.public_id, "object": "settlement_file", "livemode": f.livemode,
        "merchant_id": f.merchant.public_id, "date": f.business_date.isoformat(),
        "time_zone": "Asia/Singapore", "currency": f.currency, "rows": f.row_count,
        "sha256": f.sha256, "filename": filename(f), "created_at": rfc3339(f.created_at),
        "summary": f.summary, "csv_url": f"{base}/{f.public_id}/csv",
    }


def csv_response(f: SettlementFile):
    from django.http import HttpResponse

    resp = HttpResponse(f.content.encode(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename(f)}"'
    resp["SecurePay-File-SHA256"] = f.sha256
    resp["Cache-Control"] = "no-store"
    return resp
