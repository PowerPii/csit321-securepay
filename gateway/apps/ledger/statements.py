"""v2 monthly statements for sellers (docs/v2/STATEMENTS.md).

One PDF per merchant, mode and Singapore calendar month, built from the ledger when it is
asked for, so it always agrees with the books and with the settlement files: the same entries
(chosen by `posted_at`), split the same way (settlement.split_entry). A month that has not
ended yet gives a statement "to date".

For every line and for the month:

    amount  = the shopper's money (+ payment, - refund or chargeback) or a payout (-)
    fees    = our processing, FX and dispute fees (negative)
    reserve = reserve held (negative) or released (positive)
    net     = amount + fees + reserve = the change in the available balance

and opening balance + net = closing balance.
"""
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.common import pdf
from apps.common.errors import invalid
from apps.fx.currencies import SETTLEMENT, format_amount
from apps.ledger.models import JournalEntry
from apps.ledger.settlement import _balances_before, split_entry

SGT = ZoneInfo("Asia/Singapore")
MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
MAX_MONTHS = 24  # how far back the list goes
Kind = JournalEntry.Kind

NAVY, INK, BRASS, BRASS_LIGHT, MUTED, MIST, RED = (
    "#13243F", "#0E1B30", "#B08A3E", "#D2AE63", "#4A5568", "#ECEFF4", "#9B1C1C")

# What each kind of entry is called on the statement.
LABEL = {
    Kind.CAPTURE: "Payment received",
    Kind.REFUND: "Refund to customer",
    Kind.RESERVE_RELEASE: "Reserve released",
    Kind.PAYOUT: "Payout to your bank",
    Kind.DISPUTE: "Chargeback",
    Kind.DISPUTE_WON: "Chargeback reversed",
}


# ---- months ---------------------------------------------------------------------------

def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """The Singapore calendar month as [start, end) in aware datetimes."""
    start = datetime.combine(date(year, month, 1), time.min, tzinfo=SGT)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return start, datetime.combine(nxt, time.min, tzinfo=SGT)


def _this_month(now=None) -> tuple[int, int]:
    today = (now or timezone.now()).astimezone(SGT).date()
    return today.year, today.month


def _step_back(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def available_months(merchant, livemode: bool, now=None) -> list[tuple[int, int]]:
    """This month and every earlier month back to the merchant's first ledger entry in
    this mode (at most MAX_MONTHS), newest first."""
    current = _this_month(now)
    first = (JournalEntry.objects.filter(merchant=merchant, livemode=livemode)
             .order_by("posted_at").values_list("posted_at", flat=True).first())
    oldest = current
    if first is not None:
        d = first.astimezone(SGT).date()
        oldest = (d.year, d.month)
    months, ym = [], current
    while ym >= oldest and len(months) < MAX_MONTHS:
        months.append(ym)
        ym = _step_back(*ym)
    return months


def parse_month(value: str, merchant, livemode: bool, now=None) -> tuple[int, int]:
    m = MONTH.match(value or "")
    if not m:
        raise invalid("invalid_field", "'month' must look like 2026-12.", param="month")
    ym = (int(m.group(1)), int(m.group(2)))
    if ym not in available_months(merchant, livemode, now):
        raise invalid("invalid_field", "There is no statement for that month.", param="month")
    return ym


def month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%B %Y")


def filename(merchant, year: int, month: int) -> str:
    return f"securepay-statement-{merchant.public_id}-{year:04d}-{month:02d}.pdf"


def to_dict(merchant, year: int, month: int, now=None) -> dict:
    complete = (year, month) != _this_month(now)
    key = f"{year:04d}-{month:02d}"
    return {"object": "statement", "month": key, "label": month_label(year, month),
            "complete": complete, "filename": filename(merchant, year, month),
            "pdf_url": f"/internal/statements/{key}/pdf"}


# ---- the numbers ----------------------------------------------------------------------

def _describe(entry: JournalEntry) -> tuple[str, str]:
    """(what it is, its references) for one line of the statement."""
    p, r, po = entry.payment, entry.refund, entry.payout
    refs = []
    if entry.kind == Kind.PAYOUT and po is not None:
        if po.bank_reference:
            refs.append(f"Bank ref {po.bank_reference}")
        elif po.status == po.Status.PENDING:
            refs.append("On its way to your bank")
        refs.append(po.public_id)
    else:
        if r is not None:
            refs.append(r.reference)
        if p is not None:
            refs.append(p.reference)
            if p.order_reference and entry.kind == Kind.CAPTURE:
                refs.append(f"order {p.order_reference}")
    return LABEL.get(entry.kind, entry.kind), "  ·  ".join(refs)


def build(merchant, year: int, month: int, *, livemode: bool = False, now=None) -> dict:
    """Everything the statement shows, in SGD cents. Reads only."""
    now = now or timezone.now()
    start, end = month_bounds(year, month)
    complete = end <= now
    cutoff = end if complete else now
    entries = (JournalEntry.objects
               .filter(merchant=merchant, livemode=livemode, posted_at__gte=start,
                       posted_at__lt=cutoff)
               .select_related("payment", "refund", "payout")
               .prefetch_related("lines__account").order_by("posted_at", "id"))
    opening = _balances_before(merchant, livemode, start)
    closing = _balances_before(merchant, livemode, cutoff)
    totals = {"payments": 0, "refunds": 0, "chargebacks": 0, "fees": 0, "reserve_held": 0,
              "reserve_released": 0, "payouts": 0, "net": 0}
    counts = {"payments": 0, "refunds": 0, "chargebacks": 0, "payouts": 0}
    rows, balance = [], opening["available"]
    for entry in entries:
        m = split_entry(entry)
        amount = m["gross"] + m["payout"]
        if entry.kind == Kind.CAPTURE:
            totals["payments"] += m["gross"]
            counts["payments"] += 1
        elif entry.kind == Kind.REFUND:
            totals["refunds"] += m["gross"]
            counts["refunds"] += 1
        elif entry.kind in (Kind.DISPUTE, Kind.DISPUTE_WON):
            totals["chargebacks"] += m["gross"]
            counts["chargebacks"] += entry.kind == Kind.DISPUTE
        elif entry.kind == Kind.PAYOUT:
            totals["payouts"] += m["payout"]
            counts["payouts"] += 1
        totals["fees"] += m["fees"]
        if m["reserve"] < 0:
            totals["reserve_held"] += m["reserve"]
        else:
            totals["reserve_released"] += m["reserve"]
        totals["net"] += m["net"]
        balance += m["net"]
        what, refs = _describe(entry)
        rows.append({"at": entry.posted_at.astimezone(SGT), "what": what, "refs": refs,
                     "amount": amount, "fees": m["fees"], "reserve": m["reserve"],
                     "net": m["net"], "balance": balance})
    return {
        "merchant": merchant, "year": year, "month": month, "livemode": livemode,
        "start": start, "end": end, "complete": complete, "issued": now.astimezone(SGT),
        "opening": opening["available"], "closing": closing["available"],
        "opening_reserve": opening["reserve"], "closing_reserve": closing["reserve"],
        "totals": totals, "counts": counts, "rows": rows,
        "balanced": (opening["available"] + totals["net"] == closing["available"]
                     and balance == closing["available"]),
    }


# ---- the PDF --------------------------------------------------------------------------

def money(cents: int) -> str:
    return format_amount(cents, SETTLEMENT)


def _cell(cents: int) -> str:
    """A table amount: blank for nothing, a sign for money out."""
    return "" if cents == 0 else money(cents)


def _fit(value: str, width: float, size: float, bold: bool = False) -> str:
    """Cut text to fit a column, with an ellipsis."""
    if pdf.text_width(value, size, bold) <= width:
        return value
    while value and pdf.text_width(value + "...", size, bold) > width:
        value = value[:-1]
    return value.rstrip() + "..."


LEFT, RIGHT = 48, pdf.PAGE_W - 48
# Table columns: (title, right edge or left x, align)
COLS = [("Date", LEFT, "left"), ("Details", LEFT + 52, "left"),
        ("Amount", 330, "right"), ("Fees", 385, "right"), ("Reserve", 440, "right"),
        ("Net", 495, "right"), ("Balance", RIGHT, "right")]
DETAILS_W = 330 - 62 - (LEFT + 52)
ROW_H = 26
FOOTER_Y = pdf.PAGE_H - 52


def _wordmark(page: pdf.Page, x: float, y: float, size: float) -> None:
    page.text(x, y, "securepay", size=size, bold=True, colour="#FFFFFF")
    page.text(x + pdf.text_width("securepay", size, bold=True), y, ".", size=size, bold=True,
              colour=BRASS_LIGHT)


def _table_head(page: pdf.Page, y: float) -> float:
    page.rect(LEFT, y - 13, RIGHT - LEFT, 20, fill=MIST)
    for title, x, align in COLS:
        page.text(x + (4 if align == "left" else -4), y + 1, title, size=8.5, bold=True,
                  colour=INK, align=align)
    return y + 22


def _row(page: pdf.Page, y: float, row: dict) -> None:
    page.text(LEFT + 4, y, f"{row['at']:%d %b}", size=8.5)
    page.text(LEFT + 4, y + 10, f"{row['at']:%H:%M}", size=7.5, colour=MUTED)
    x = COLS[1][1] + 4
    page.text(x, y, _fit(row["what"], DETAILS_W, 8.5, bold=True), size=8.5, bold=True)
    if row["refs"]:
        page.text(x, y + 10, _fit(row["refs"], DETAILS_W, 7.5), size=7.5, colour=MUTED)
    for key, (_, rx, _) in zip(("amount", "fees", "reserve", "net"), COLS[2:6], strict=True):
        value = row[key]
        page.text(rx - 4, y, _cell(value), size=8.5, align="right",
                  colour=RED if value < 0 and key in ("amount", "net") else INK)
    page.text(RIGHT - 4, y, money(row["balance"]), size=8.5, bold=True, align="right")
    page.line(LEFT, y + 16, RIGHT)


def _summary(page: pdf.Page, s: dict, y: float) -> float:
    t, c = s["totals"], s["counts"]

    def times(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"

    lines = [
        ("Opening balance", "", s["opening"], True),
        ("Payments received", times(c["payments"], "payment"), t["payments"], False),
        ("Refunds to customers", times(c["refunds"], "refund"), t["refunds"], False),
        ("Chargebacks", times(c["chargebacks"], "chargeback"), t["chargebacks"], False),
        ("SecurePay fees", "", t["fees"], False),
        ("Held in reserve", "", t["reserve_held"], False),
        ("Released from reserve", "", t["reserve_released"], False),
        ("Payouts to your bank", times(c["payouts"], "payout"), t["payouts"], False),
    ]
    page.text(LEFT, y, "Summary", size=12, bold=True)
    y += 10
    box_h = 20 + 22 * len(lines) + 20
    page.rect(LEFT, y, RIGHT - LEFT, box_h, fill="#F7F8FA")
    y += 20
    for label, note, value, strong in lines:
        page.text(LEFT + 14, y, label, size=10, bold=strong)
        if note:
            page.text(LEFT + 200, y, note, size=8.5, colour=MUTED)
        page.text(RIGHT - 14, y, money(value), size=10, bold=strong, align="right",
                  colour=RED if value < 0 and not strong else INK)
        y += 8
        page.line(LEFT + 14, y, RIGHT - 14)
        y += 14
    closing = "Closing balance" if s["complete"] else "Balance to date"
    page.rect(LEFT, y - 6, RIGHT - LEFT, 26, fill=NAVY)
    page.text(LEFT + 14, y + 11, closing, size=11, bold=True, colour="#FFFFFF")
    page.text(RIGHT - 14, y + 11, money(s["closing"]), size=11, bold=True, colour="#FFFFFF",
              align="right")
    y += 40
    page.text(LEFT + 14, y, f"Also held in reserve: {money(s['closing_reserve'])} "
              f"(was {money(s['opening_reserve'])} at the start of the month). It moves to "
              "your balance when each hold ends.", size=8.5, colour=MUTED)
    return y + 30


def render(s: dict) -> bytes:
    merchant = s["merchant"]
    label = month_label(s["year"], s["month"])
    last_day = s["end"].date().fromordinal(s["end"].date().toordinal() - 1)
    period_to = last_day if s["complete"] else s["issued"].date()
    pages: list[pdf.Page] = []

    # First page: who, when, and the summary.
    page = pdf.Page()
    page.rect(0, 0, pdf.PAGE_W, 92, fill=NAVY)
    _wordmark(page, LEFT, 54, 24)
    page.text(RIGHT, 46, "Monthly statement", size=13, colour="#FFFFFF", align="right")
    page.text(RIGHT, 64, label if s["complete"] else f"{label} (to date)", size=10,
              colour=BRASS_LIGHT, align="right")
    page.rect(0, 92, pdf.PAGE_W, 2, fill=BRASS)
    y = 132
    page.text(LEFT, y, _fit(merchant.name, 280, 16, bold=True), size=16, bold=True)
    page.text(LEFT, y + 18, f"Merchant ID {merchant.public_id}", size=9, colour=MUTED)
    if merchant.registration_number:
        page.text(LEFT, y + 31, f"UEN {merchant.registration_number}", size=9, colour=MUTED)
    facts = [("Period", f"{s['start']:%d %b %Y} to {period_to:%d %b %Y}"),
             ("Issued", f"{s['issued']:%d %b %Y, %H:%M}"),
             ("Currency", "Singapore dollars (SGD)")]
    fy = y - 4
    for name, value in facts:
        page.text(330, fy, name, size=8.5, colour=MUTED)
        page.text(RIGHT, fy, value, size=9, align="right")
        fy += 15
    y = _summary(page, s, y + 62)

    def footer(p: pdf.Page, n: int, total: int) -> None:
        p.line(LEFT, FOOTER_Y - 14, RIGHT)
        p.text(LEFT, FOOTER_Y, "Times are Singapore time. On every line, amount + fees + "
               "reserve = net, and net moves your balance.", size=7.5, colour=MUTED)
        p.text(LEFT, FOOTER_Y + 11, f"{merchant.name}  ·  {label}", size=7.5, colour=MUTED)
        p.text(RIGHT, FOOTER_Y + 11, f"Page {n} of {total}", size=7.5, colour=MUTED,
               align="right")

    y += 4
    page.text(LEFT, y, "Transactions", size=12, bold=True)
    y = _table_head(page, y + 22)
    if not s["rows"]:
        page.text(LEFT + 4, y + 4, "No money moved this month.", size=9, colour=MUTED)
    bottom = FOOTER_Y - 34
    for row in s["rows"]:
        if y + ROW_H > bottom:
            pages.append(page)
            page = pdf.Page()
            page.rect(0, 0, pdf.PAGE_W, 44, fill=NAVY)
            _wordmark(page, LEFT, 28, 14)
            page.text(RIGHT, 27, f"Monthly statement  ·  {label}", size=9, colour="#FFFFFF",
                      align="right")
            page.rect(0, 44, pdf.PAGE_W, 1.5, fill=BRASS)
            y = _table_head(page, 76)
        _row(page, y, row)
        y += ROW_H
    if s["rows"]:
        if y + 30 > bottom:
            pages.append(page)
            page = pdf.Page()
            y = 76
        page.line(LEFT, y - 6, RIGHT, colour=INK, width=1)
        page.text(LEFT + 4, y + 8, f"{len(s['rows'])} transactions", size=9, bold=True)
        t = s["totals"]
        amount = t["payments"] + t["refunds"] + t["chargebacks"] + t["payouts"]
        for value, (_, rx, _) in zip((amount, t["fees"],
                                      t["reserve_held"] + t["reserve_released"], t["net"]),
                                     COLS[2:6], strict=True):
            page.text(rx - 4, y + 8, money(value), size=8.5, bold=True, align="right")
        page.text(RIGHT - 4, y + 8, money(s["closing"]), size=8.5, bold=True, align="right")
    pages.append(page)
    for n, p in enumerate(pages, start=1):
        footer(p, n, len(pages))
    return pdf.render_pages(pages, title=f"SecurePay statement {label} {merchant.name}")


def pdf_response(merchant, year: int, month: int, *, livemode: bool = False):
    from django.http import HttpResponse

    response = HttpResponse(render(build(merchant, year, month, livemode=livemode)),
                            content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename(merchant, year, month)}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
