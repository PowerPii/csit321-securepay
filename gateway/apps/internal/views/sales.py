"""Seller insights (v2 seller upgrade, 24 Dec 2026): Sales, Customers and the payments CSV.

What a shop owner asks after "did I get paid?": how much did I sell, what sells, when do
people buy, how do they pay, who comes back. Fraud numbers stay on the analysts' pages.

Read-only, over the payments the caller may see (visible_payments): a merchant operator gets
their own shop, an administrator every merchant (Sales only). Money is SGD cents
(settlement_amount, so payments in other currencies add up, v2 FX). Days and hours are
Singapore time (DASHBOARD_TIME_ZONE).

Privacy (PDPA, as on every dashboard page): shoppers are shown by masked email only
("j•••@example.com"). A customer is addressed by an opaque key, a hash of the merchant and
the email, so a link to one customer never carries their address and the same shopper has a
different key at another merchant.
"""
import csv
import io
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import CharField, Count, F, Func, Max, Min, Q, Sum, Value
from django.db.models.functions import (
    Concat,
    ExtractHour,
    ExtractIsoWeekDay,
    Lower,
    Substr,
    TruncDate,
)
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.response import Response

from apps.audit.models import AuditEvent
from apps.audit.models import record as audit
from apps.common.errors import invalid, not_found
from apps.disputes.models import Dispute
from apps.internal.access import ADMIN, OPERATOR, StaffAPIView, visible_payments
from apps.internal.query_params import bounded_int, local_zone
from apps.internal.serializers import mask_email, payment_row
from apps.internal.views.payments import _completed_refunds, filter_payments, mode_filter
from apps.payments.states import PaymentStatus as S
from apps.refunds.models import Refund

RANGES = {"7d": 7, "30d": 30, "90d": 90}
PAID = [S.AUTHORISED, S.CAPTURED]
# Item totals read at most this many paid payments (the newest), so a busy shop's 90 days
# cannot make one request slow. The reply says when the limit was reached.
ITEM_SCAN_LIMIT = 20_000
EXPORT_LIMIT = 10_000
CUSTOMER_KEY_LENGTH = 20


def _range(params) -> tuple[str, int]:
    name = params.get("range") or "30d"
    if name not in RANGES:
        raise invalid("invalid_field", "'range' must be 7d, 30d or 90d.", param="range")
    return name, RANGES[name]


def _window(days: int):
    zone = local_zone()
    today = datetime.combine(timezone.now().astimezone(zone).date(), time.min, zone)
    start = today - timedelta(days=days - 1)
    return zone, start, start - timedelta(days=days)


def _refunds(staff, livemode):
    qs = Refund.objects.filter(status=Refund.Status.COMPLETED)
    if staff.is_operator:
        qs = qs.filter(payment__merchant_id=staff.merchant_id)
    if livemode is not None:
        qs = qs.filter(payment__livemode=livemode)
    return qs


def _totals(paid, refunds) -> dict:
    t = paid.aggregate(orders=Count("id"), revenue=Sum("settlement_amount"),
                       customers=Count(Lower("customer_email"), distinct=True,
                                       filter=~Q(customer_email="")))
    refunded = refunds.aggregate(total=Sum("settlement_amount"), n=Count("id"))
    revenue = t["revenue"] or 0
    return {
        "orders": t["orders"],
        "revenue": revenue,
        "refunded": refunded["total"] or 0,
        "refunds": refunded["n"],
        "net": revenue - (refunded["total"] or 0),
        "average_order": round(revenue / t["orders"]) if t["orders"] else None,
        "customers": t["customers"],
    }


def _change(now: int | None, before: int | None) -> float | None:
    """Fractional change from the previous period; None when there is nothing to compare."""
    if now is None or not before:
        return None
    return round((now - before) / before, 4)


def _method(payment_method: str, network_token_last4: str) -> str:
    if payment_method == "paynow":
        return "paynow"
    return "saved_card" if network_token_last4 else "card"


def build_sales(staff, params) -> dict:
    name, days = _range(params)
    livemode = mode_filter(params)
    zone, start, previous_start = _window(days)
    payments = visible_payments(staff)
    if livemode is not None:
        payments = payments.filter(livemode=livemode)
    in_range = payments.filter(created_at__gte=start)
    paid = in_range.filter(status__in=PAID)
    refunds = _refunds(staff, livemode)
    totals = _totals(paid, refunds.filter(completed_at__gte=start))
    before = _totals(payments.filter(created_at__gte=previous_start, created_at__lt=start,
                                     status__in=PAID),
                     refunds.filter(completed_at__gte=previous_start, completed_at__lt=start))

    # Repeat customers: shoppers in this period who had paid at least twice by its end.
    emails = (payments.filter(status__in=PAID, created_at__lt=start + timedelta(days=days))
              .exclude(customer_email="").annotate(e=Lower("customer_email")).values("e")
              .annotate(n=Count("id"), last=Max("created_at")))
    active = [r for r in emails if r["last"] >= start]
    repeat = sum(1 for r in active if r["n"] >= 2)

    rows = (paid.annotate(day=TruncDate("created_at", tzinfo=zone)).values("day")
            .annotate(orders=Count("id"), revenue=Sum("settlement_amount")))
    by_day = {r["day"]: r for r in rows}
    daily = []
    for i in range(days):
        day = (start + timedelta(days=i)).date()
        r = by_day.get(day, {})
        daily.append({"date": day.isoformat(), "orders": r.get("orders", 0),
                      "revenue": r.get("revenue") or 0})

    methods: dict[str, dict] = {m: {"method": m, "orders": 0, "revenue": 0}
                                for m in ("card", "saved_card", "paynow")}
    for r in (paid.values("payment_method", "network_token_last4")
              .annotate(orders=Count("id"), revenue=Sum("settlement_amount"))):
        m = methods[_method(r["payment_method"], r["network_token_last4"])]
        m["orders"] += r["orders"]
        m["revenue"] += r["revenue"] or 0

    heat = [[0] * 24 for _ in range(7)]  # Monday first
    for r in (paid.annotate(dow=ExtractIsoWeekDay("created_at", tzinfo=zone),
                            hour=ExtractHour("created_at", tzinfo=zone))
              .values("dow", "hour").annotate(n=Count("id"))):
        heat[r["dow"] - 1][r["hour"]] = r["n"]

    items: dict[str, dict] = defaultdict(lambda: {"quantity": 0, "revenue": 0, "orders": 0})
    scanned = 0
    for line_items, link_name, amount, settled in (
            paid.order_by("-created_at", "-id")
            .values_list("line_items", "link_use__link__name", "amount", "settlement_amount")
            [:ITEM_SCAN_LIMIT]):
        scanned += 1
        rate = settled / amount if amount else 1
        if line_items:
            for item in line_items:
                it = items[item["name"]]
                it["quantity"] += item["quantity"]
                it["revenue"] += round(item["quantity"] * item["unit_amount"] * rate)
                it["orders"] += 1
        elif link_name:
            it = items[link_name]
            it["quantity"] += 1
            it["revenue"] += settled
            it["orders"] += 1
    top_items = sorted(({"name": k, **v} for k, v in items.items()),
                       key=lambda it: (-it["revenue"], it["name"]))[:8]

    # Checkout funnel: of the checkouts opened in the period, how many were paid.
    funnel = in_range.aggregate(
        started=Count("id"),
        submitted=Count("id", filter=Q(submitted_at__isnull=False)),
        paid=Count("id", filter=Q(status__in=PAID)),
        abandoned=Count("id", filter=Q(status=S.EXPIRED)),
        declined=Count("id", filter=Q(status__in=[S.DECLINED, S.BLOCKED])),
    )
    best_day = max(daily, key=lambda d: (d["revenue"], d["date"])) if totals["orders"] else None

    return {
        "object": "sales",
        "range": name,
        "days": days,
        "time_zone": str(zone),
        "from": start.date().isoformat(),
        "totals": {**totals,
                   "repeat_customers": repeat,
                   "repeat_rate": round(repeat / len(active), 4) if active else None,
                   "refund_rate": (round(totals["refunded"] / totals["revenue"], 4)
                                   if totals["revenue"] else None)},
        "previous": before,
        "change": {k: _change(totals[k], before[k])
                   for k in ("revenue", "orders", "average_order", "customers", "net")},
        "daily": daily,
        "best_day": best_day,
        "methods": list(methods.values()),
        "hours": heat,
        "top_items": top_items,
        "items_scanned": scanned,
        "items_limited": scanned >= ITEM_SCAN_LIMIT,
        "funnel": {**funnel,
                   "conversion": (round(funnel["paid"] / funnel["started"], 4)
                                  if funnel["started"] else None)},
    }


class SalesView(StaffAPIView):
    """GET /internal/sales?range=7d|30d|90d&mode=test|live"""

    roles = (*OPERATOR, *ADMIN)

    def get(self, request):
        return Response(build_sales(self.staff, request.query_params))


# --- Customers -------------------------------------------------------------------------------

class _Sha256Hex(Func):
    """Postgres' built-in sha256() as hex text (Django's SHA256 needs the pgcrypto
    extension, which the gateway database does not install)."""

    template = "encode(sha256(convert_to(%(expressions)s, 'UTF8')), 'hex')"
    output_field = CharField()


def _keyed(payments, merchant_public_id: str):
    """Annotate each payment with its customer key (see the module docstring)."""
    return payments.exclude(customer_email="").annotate(
        ckey=Substr(_Sha256Hex(Concat(Value(f"{merchant_public_id}:"), Lower("customer_email"))),
                    1, CUSTOMER_KEY_LENGTH))


def _customer(row: dict, refunded: dict, disputed: dict) -> dict:
    return {
        "id": f"cus_{row['ckey']}",
        "email": mask_email(row["email"]),
        "orders": row["orders"],
        "spent": row["spent"] or 0,
        "refunded": refunded.get(row["ckey"], 0),
        "disputes": disputed.get(row["ckey"], 0),
        "first_paid_at": timezone.localtime(row["first"], local_zone()).isoformat()
        if row["first"] else None,
        "last_paid_at": timezone.localtime(row["last"], local_zone()).isoformat()
        if row["last"] else None,
        "average_order": round((row["spent"] or 0) / row["orders"]) if row["orders"] else None,
    }


SORTS = {"spent": ("-spent", "-last"), "orders": ("-orders", "-last"),
         "recent": ("-last", "-spent")}


class CustomerListView(StaffAPIView):
    """GET /internal/customers?mode=&sort=spent|orders|recent&q=<full email>&page=&page_size=

    Shoppers who paid this merchant at least once, by email."""

    roles = OPERATOR

    def get(self, request):
        params = request.query_params
        livemode = mode_filter(params)
        sort = params.get("sort") or "spent"
        if sort not in SORTS:
            raise invalid("invalid_field", "'sort' must be spent, orders or recent.",
                          param="sort")
        payments = visible_payments(self.staff).filter(status__in=PAID)
        if livemode is not None:
            payments = payments.filter(livemode=livemode)
        q = (params.get("q") or "").strip()[:254]
        if q:
            # Exact address only, as on the payments search: typing part of an address must
            # not reveal which shoppers' addresses start with it.
            payments = payments.filter(customer_email__iexact=q)
        keyed = _keyed(payments, self.staff.merchant.public_id)
        grouped = (keyed.values("ckey")
                   .annotate(email=Min(Lower("customer_email")), orders=Count("id"),
                             spent=Sum("settlement_amount"), first=Min("created_at"),
                             last=Max("created_at"))
                   .order_by(*SORTS[sort], "ckey"))
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 25, 1, 100)
        count = grouped.count()
        rows = list(grouped[(page - 1) * size: page * size])
        keys = [r["ckey"] for r in rows]
        refunded = dict(
            _keyed(Refund.objects.filter(status=Refund.Status.COMPLETED,
                                         payment__in=payments)
                   .annotate(customer_email=F("payment__customer_email")),
                   self.staff.merchant.public_id)
            .filter(ckey__in=keys).values("ckey").annotate(t=Sum("settlement_amount"))
            .values_list("ckey", "t"))
        disputed = dict(
            _keyed(Dispute.objects.filter(payment__in=payments)
                   .annotate(customer_email=F("payment__customer_email")),
                   self.staff.merchant.public_id)
            .filter(ckey__in=keys).values("ckey").annotate(n=Count("id"))
            .values_list("ckey", "n"))
        everyone = keyed.aggregate(n=Count("ckey", distinct=True))["n"]
        returning = (keyed.values("ckey").annotate(n=Count("id")).filter(n__gte=2).count())
        return Response({
            "object": "list",
            "count": count,
            "page": page,
            "page_size": size,
            "data": [_customer(r, refunded, disputed) for r in rows],
            "summary": {"customers": everyone, "returning": returning},
        })


class CustomerDetailView(StaffAPIView):
    """GET /internal/customers/cus_<key>?mode= : one shopper's totals and payments (newest
    first, up to 50; every status, so a declined try shows too)."""

    roles = OPERATOR

    def get(self, request, customer_id: str):
        key = customer_id.removeprefix("cus_")
        if len(key) != CUSTOMER_KEY_LENGTH or not key.isalnum():
            raise not_found()
        livemode = mode_filter(request.query_params)
        payments = visible_payments(self.staff)
        if livemode is not None:
            payments = payments.filter(livemode=livemode)
        mine = _keyed(payments, self.staff.merchant.public_id).filter(ckey=key)
        if not mine.exists():
            raise not_found()
        paid = mine.filter(status__in=PAID)
        g = paid.aggregate(orders=Count("id"), spent=Sum("settlement_amount"),
                           first=Min("created_at"), last=Max("created_at"))
        email = mine.values_list("customer_email", flat=True).first()
        refunded = Refund.objects.filter(status=Refund.Status.COMPLETED,
                                         payment__in=paid).aggregate(t=Sum("settlement_amount"))
        disputes = Dispute.objects.filter(payment__in=mine).count()
        row = {"ckey": key, "email": email, **g}
        recent = (mine.annotate(refunded=_completed_refunds())
                  .order_by("-created_at", "-id")[:50])
        return Response({
            **_customer(row, {key: refunded["t"] or 0}, {key: disputes}),
            "object": "customer",
            "payments": [payment_row(p, p.refunded) for p in recent],
        })


# --- Payments CSV ----------------------------------------------------------------------------

EXPORT_COLUMNS = [
    "reference", "order_reference", "created_at", "status", "amount", "currency",
    "amount_sgd", "refunded_sgd", "payment_method", "card", "customer", "risk_decision",
    "merchant", "mode", "payment_id",
]


def _cell(value):
    """Keep spreadsheet programs from running a cell as a formula (CSV injection)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _dollars(cents: int) -> str:
    return f"{cents / 100:.2f}"


class PaymentExportView(StaffAPIView):
    """GET /internal/payments/export.csv with the payments list's filters (mode, status,
    decision, from, to, q, merchant): the same rows as the list, newest first, up to 10,000.
    For a shop's accountant. Audited, like the fraud report CSV."""

    def get(self, request):
        params = request.query_params
        payments = filter_payments(visible_payments(self.staff), params, self.staff)
        rows = list(payments.annotate(refunded=_completed_refunds())
                    .order_by("-created_at", "-id")[:EXPORT_LIMIT + 1])
        truncated = len(rows) > EXPORT_LIMIT
        zone = local_zone()
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\r\n")
        w.writerow(EXPORT_COLUMNS)
        written = 0
        for p in rows[:EXPORT_LIMIT]:
            rate = p.settlement_amount / p.amount if p.amount else 1
            card = (f"{p.card_brand or 'card'} {p.card_last4}" if p.card_last4 else "")
            w.writerow([_cell(v) for v in (
                p.reference, p.order_reference,
                timezone.localtime(p.created_at, zone).strftime("%Y-%m-%d %H:%M:%S"),
                p.status, _dollars(p.amount), p.currency, _dollars(p.settlement_amount),
                _dollars(round(p.refunded * rate)),
                _method(p.payment_method, p.network_token_last4), card,
                mask_email(p.customer_email) or "", p.screening_decision or "",
                p.merchant.name, "live" if p.livemode else "test", p.public_id)])
            written += 1
        audit("payments.exported", actor_type=AuditEvent.ActorType.STAFF,
              actor_id=self.staff.public_id,
              merchant_id=self.staff.merchant.public_id if self.staff.merchant else "",
              target_type="payments", target_id="csv", request_id=request.request_id,
              details={"rows": written, "truncated": truncated,
                       "filters": {k: params.get(k) for k in
                                   ("mode", "status", "decision", "from", "to", "merchant")
                                   if params.get(k)}})
        today = timezone.now().astimezone(zone).date().isoformat()
        # A byte-order mark so Excel opens the file as UTF-8 (the masked emails use "•").
        response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="securepay-payments-{today}.csv"'
        response["Cache-Control"] = "no-store"
        if truncated:
            response["SecurePay-Export-Truncated"] = "true"
        return response
