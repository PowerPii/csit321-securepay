"""Kopi Bank monthly account statements (docs/v2/STATEMENTS.md).

One PDF per account and Singapore calendar month, built from the account's posted
transactions when it is asked for, so it always agrees with the balance. A transaction belongs
to the month it posted in (or was made in, for an older row without a posting time). Card
payments still on hold are not on it until they post, the same as the balance.

    opening balance + money in - money out = closing balance
"""
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone

from apps.bank.models import BankAccount, BankTransaction
from apps.common import pdf
from apps.common.http import ApiError

SGT = ZoneInfo("Asia/Singapore")
MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
MAX_MONTHS = 24

ROAST, ICE, ICE_SOFT, CREAM, MUTED, RULE, RED = (
    "#2B1E17", "#BFDDEC", "#E6F1F7", "#F7F3EE", "#6B5D55", "#E4DDD4", "#9B1C1C")

Kind = BankTransaction.Kind
LABEL = {
    Kind.PAYOUT: "Transfer in",
    Kind.DEPOSIT: "Money added",
    Kind.CARD_PAYMENT: "Card payment",
    Kind.CARD_REFUND: "Card refund",
    Kind.DISPUTE_CREDIT: "Dispute credit",
    Kind.DISPUTE_REVERSAL: "Dispute closed",
    Kind.PAYNOW_PAYMENT: "PayNow payment",
    Kind.PAYNOW_REFUND: "PayNow refund",
}


def _posted():
    """Posted transactions, each with the moment it counts from."""
    return (BankTransaction.objects.filter(status=BankTransaction.Status.POSTED)
            .annotate(at=Coalesce("posted_at", "created_at")))


# ---- months ---------------------------------------------------------------------------

def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime.combine(date(year, month, 1), time.min, tzinfo=SGT)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return start, datetime.combine(nxt, time.min, tzinfo=SGT)


def _this_month(now=None) -> tuple[int, int]:
    today = (now or timezone.now()).astimezone(SGT).date()
    return today.year, today.month


def available_months(account: BankAccount, now=None) -> list[tuple[int, int]]:
    """This month and every month back to the one the account opened in, newest first."""
    current = _this_month(now)
    opened = account.created_at.astimezone(SGT).date()
    oldest = (opened.year, opened.month)
    months, ym = [], current
    while ym >= oldest and len(months) < MAX_MONTHS:
        months.append(ym)
        ym = (ym[0] - 1, 12) if ym[1] == 1 else (ym[0], ym[1] - 1)
    return months


def parse_month(value: str, account: BankAccount, now=None) -> tuple[int, int]:
    m = MONTH.match(value or "")
    if not m:
        raise ApiError(400, "invalid_field", "Pick a month like 2026-12.", "month")
    ym = (int(m.group(1)), int(m.group(2)))
    if ym not in available_months(account, now):
        raise ApiError(404, "not_found", "There is no statement for that month.", "month")
    return ym


def month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%B %Y")


def filename(account: BankAccount, year: int, month: int) -> str:
    return f"kopi-bank-statement-{account.account_number[-4:]}-{year:04d}-{month:02d}.pdf"


def to_dict(account: BankAccount, year: int, month: int, now=None) -> dict:
    key = f"{year:04d}-{month:02d}"
    return {"object": "statement", "month": key, "label": month_label(year, month),
            "complete": (year, month) != _this_month(now),
            "filename": filename(account, year, month),
            "pdf_url": f"/api/statements/{key}.pdf"}


def listing(account: BankAccount, now=None) -> dict:
    data = [to_dict(account, y, m, now) for y, m in available_months(account, now)]
    return {"object": "list", "count": len(data), "data": data}


# ---- the numbers ----------------------------------------------------------------------

def _details(t: BankTransaction) -> str:
    if t.kind == Kind.DEPOSIT:
        return ""
    if t.kind == Kind.PAYOUT:
        return "From SecurePay"
    if t.kind == Kind.PAYNOW_PAYMENT and t.description.startswith("PayNow to "):
        return "To " + t.description.removeprefix("PayNow to ")
    return t.description


def build(account: BankAccount, year: int, month: int, now=None) -> dict:
    now = now or timezone.now()
    start, end = month_bounds(year, month)
    complete = (year, month) != _this_month(now)
    upto = end if complete else min(end, now)
    rows_qs = _posted().filter(account=account)
    opening = rows_qs.filter(at__lt=start).aggregate(s=Sum("amount"))["s"] or 0
    balance, rows = opening, []
    money_in = money_out = n_in = n_out = 0
    for t in rows_qs.filter(at__gte=start, at__lt=upto).order_by("at", "id"):
        balance += t.amount
        if t.amount >= 0:
            money_in += t.amount
            n_in += 1
        else:
            money_out += t.amount
            n_out += 1
        rows.append({"at": t.at.astimezone(SGT), "what": LABEL.get(t.kind, "Transaction"),
                     "details": _details(t), "reference": t.reference, "amount": t.amount,
                     "balance": balance})
    pending = (BankTransaction.objects.filter(account=account,
                                              status=BankTransaction.Status.PENDING)
               .aggregate(s=Sum("amount"))["s"] or 0)
    return {"account": account, "year": year, "month": month, "start": start, "end": end,
            "complete": complete, "issued": now.astimezone(SGT), "opening": opening,
            "money_in": money_in, "money_out": money_out, "count_in": n_in,
            "count_out": n_out, "closing": balance, "rows": rows,
            "pending": pending if not complete else 0}


# ---- the PDF --------------------------------------------------------------------------

def money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}S${abs(cents) / 100:,.2f}"


def _fit(value: str, width: float, size: float, bold: bool = False) -> str:
    if pdf.text_width(value, size, bold) <= width:
        return value
    while value and pdf.text_width(value + "...", size, bold) > width:
        value = value[:-1]
    return value.rstrip() + "..."


LEFT, RIGHT = 48, pdf.PAGE_W - 48
# (title, x, align): left columns start at x, right columns end at x.
COLS = [("Date", LEFT, "left"), ("Details", LEFT + 56, "left"),
        ("Money out", 405, "right"), ("Money in", 475, "right"), ("Balance", RIGHT, "right")]
DETAILS_W = 405 - 70 - (LEFT + 56)
ROW_H = 26
FOOTER_Y = pdf.PAGE_H - 52


def _wordmark(page: pdf.Page, x: float, y: float, size: float) -> None:
    """"Kopi Bank" in the bank's colours."""
    page.text(x, y, "Kopi", size=size, bold=True, colour=CREAM)
    page.text(x + pdf.text_width("Kopi ", size, bold=True), y, "Bank", size=size, colour=ICE)


def _table_head(page: pdf.Page, y: float) -> float:
    page.rect(LEFT, y - 13, RIGHT - LEFT, 20, fill=ICE_SOFT)
    for title, x, align in COLS:
        page.text(x + (4 if align == "left" else -4), y + 1, title, size=8.5, bold=True,
                  colour=ROAST, align=align)
    return y + 22


def _row(page: pdf.Page, y: float, row: dict) -> None:
    page.text(LEFT + 4, y, f"{row['at']:%d %b}", size=8.5, colour=ROAST)
    page.text(LEFT + 4, y + 10, f"{row['at']:%H:%M}", size=7.5, colour=MUTED)
    x = COLS[1][1] + 4
    title = row["what"] + (f"  ·  {row['details']}" if row["details"] else "")
    page.text(x, y, _fit(title, DETAILS_W, 8.5, bold=True), size=8.5, bold=True, colour=ROAST)
    page.text(x, y + 10, f"Ref {row['reference']}", size=7.5, colour=MUTED)
    amount = row["amount"]
    if amount < 0:
        page.text(COLS[2][1] - 4, y, money(-amount), size=8.5, align="right", colour=RED)
    else:
        page.text(COLS[3][1] - 4, y, money(amount), size=8.5, align="right", colour=ROAST)
    page.text(RIGHT - 4, y, money(row["balance"]), size=8.5, bold=True, align="right",
              colour=ROAST)
    page.line(LEFT, y + 16, RIGHT, colour=RULE)


def _summary(page: pdf.Page, s: dict, y: float) -> float:
    def times(n: int) -> str:
        return f"{n} transaction{'' if n == 1 else 's'}"

    lines = [("Opening balance", "", money(s["opening"]), True),
             ("Money in", times(s["count_in"]), money(s["money_in"]), False),
             ("Money out", times(s["count_out"]), money(s["money_out"]), False)]
    page.text(LEFT, y, "Summary", size=12, bold=True, colour=ROAST)
    y += 10
    page.rect(LEFT, y, RIGHT - LEFT, 20 + 22 * len(lines) + 20, fill=CREAM)
    y += 20
    for label, note, value, strong in lines:
        page.text(LEFT + 14, y, label, size=10, bold=strong, colour=ROAST)
        if note:
            page.text(LEFT + 200, y, note, size=8.5, colour=MUTED)
        page.text(RIGHT - 14, y, value, size=10, bold=strong, align="right",
                  colour=RED if value.startswith("-") else ROAST)
        y += 8
        page.line(LEFT + 14, y, RIGHT - 14, colour=RULE)
        y += 14
    page.rect(LEFT, y - 6, RIGHT - LEFT, 26, fill=ROAST)
    page.text(LEFT + 14, y + 11, "Closing balance" if s["complete"] else "Balance to date",
              size=11, bold=True, colour=CREAM)
    page.text(RIGHT - 14, y + 11, money(s["closing"]), size=11, bold=True, colour=CREAM,
              align="right")
    y += 40
    if s["pending"]:
        page.text(LEFT + 14, y, f"Card payments on hold: {money(-s['pending'])}. They appear "
                  "on your statement once the shop takes the money.", size=8.5, colour=MUTED)
        y += 16
    return y + 14


def render(s: dict) -> bytes:
    account = s["account"]
    label = month_label(s["year"], s["month"])
    last_day = date.fromordinal(s["end"].date().toordinal() - 1)
    period_to = last_day if s["complete"] else s["issued"].date()
    kind = "Business account" if account.kind == BankAccount.Kind.BUSINESS else \
        "Personal account"
    pages: list[pdf.Page] = []

    page = pdf.Page()
    page.rect(0, 0, pdf.PAGE_W, 92, fill=ROAST)
    _wordmark(page, LEFT, 56, 26)
    page.text(RIGHT, 46, "Account statement", size=13, colour=CREAM, align="right")
    page.text(RIGHT, 64, label if s["complete"] else f"{label} (to date)", size=10,
              colour=ICE, align="right")
    page.rect(0, 92, pdf.PAGE_W, 3, fill=ICE)
    y = 132
    page.text(LEFT, y, _fit(account.name, 280, 16, bold=True), size=16, bold=True,
              colour=ROAST)
    page.text(LEFT, y + 18, f"{kind}  ·  {account.account_number}", size=9, colour=MUTED)
    facts = [("Period", f"{s['start']:%d %b %Y} to {period_to:%d %b %Y}"),
             ("Issued", f"{s['issued']:%d %b %Y, %H:%M}"),
             ("Currency", "Singapore dollars (SGD)")]
    fy = y - 4
    for name, value in facts:
        page.text(330, fy, name, size=8.5, colour=MUTED)
        page.text(RIGHT, fy, value, size=9, align="right", colour=ROAST)
        fy += 15
    y = _summary(page, s, y + 62)

    def footer(p: pdf.Page, n: int, total: int) -> None:
        p.line(LEFT, FOOTER_Y - 14, RIGHT, colour=RULE)
        p.text(LEFT, FOOTER_Y, "Times are Singapore time. Please check your statement and "
               "tell us about anything you don't recognise.", size=7.5, colour=MUTED)
        p.text(LEFT, FOOTER_Y + 11, f"Kopi Bank  ·  {kind} {account.account_number}  ·  "
               f"{label}", size=7.5, colour=MUTED)
        p.text(RIGHT, FOOTER_Y + 11, f"Page {n} of {total}", size=7.5, colour=MUTED,
               align="right")

    page.text(LEFT, y, "Transactions", size=12, bold=True, colour=ROAST)
    y = _table_head(page, y + 22)
    if not s["rows"]:
        page.text(LEFT + 4, y + 4, "No transactions this month.", size=9, colour=MUTED)
    bottom = FOOTER_Y - 34
    for row in s["rows"]:
        if y + ROW_H > bottom:
            pages.append(page)
            page = pdf.Page()
            page.rect(0, 0, pdf.PAGE_W, 44, fill=ROAST)
            _wordmark(page, LEFT, 29, 15)
            page.text(RIGHT, 27, f"Account statement  ·  {label}", size=9, colour=CREAM,
                      align="right")
            page.rect(0, 44, pdf.PAGE_W, 2, fill=ICE)
            y = _table_head(page, 76)
        _row(page, y, row)
        y += ROW_H
    if s["rows"]:
        if y + 30 > bottom:
            pages.append(page)
            page = pdf.Page()
            y = 76
        page.line(LEFT, y - 6, RIGHT, colour=ROAST, width=1)
        n = len(s["rows"])
        page.text(LEFT + 4, y + 8, f"{n} transaction{'' if n == 1 else 's'}", size=9,
                  bold=True, colour=ROAST)
        page.text(COLS[2][1] - 4, y + 8, money(-s["money_out"]), size=8.5, bold=True,
                  align="right", colour=ROAST)
        page.text(COLS[3][1] - 4, y + 8, money(s["money_in"]), size=8.5, bold=True,
                  align="right", colour=ROAST)
        page.text(RIGHT - 4, y + 8, money(s["closing"]), size=8.5, bold=True, align="right",
                  colour=ROAST)
    pages.append(page)
    for n, p in enumerate(pages, start=1):
        footer(p, n, len(pages))
    return pdf.render_pages(pages, title=f"Kopi Bank statement {label}")


def pdf_response(account: BankAccount, year: int, month: int) -> HttpResponse:
    response = HttpResponse(render(build(account, year, month)), content_type="application/pdf")
    response["Content-Disposition"] = (f'attachment; filename="{filename(account, year, month)}"')
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
