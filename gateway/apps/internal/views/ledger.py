"""Balances, ledger entries and payouts (v2 ledger, part 2).

Merchant operators see their own merchant's balances, entries and payouts, and can pay out
from the available balance. Administrators see the gateway-wide accounts, every merchant's
balances and entries (and may filter by one), read-only. Fraud analysts are refused.

* GET  balance                 balances (operator: own; administrator: gateway + merchants)
* GET  ledger/entries?kind=&merchant=&page=&page_size=   newest first, with their lines
* GET  payouts?page=&page_size=
* POST payouts {"amount": cents}   operator only; audited

Every endpoint takes `mode=test|live` (query string, or the body for POST; default test).
Test and live keep separate books, so the two are never added together.
"""
from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from rest_framework import exceptions, status
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.common.errors import invalid
from apps.common.throttling import counter_lock
from apps.common.timefmt import rfc3339
from apps.common.views import body_or_empty
from apps.internal.access import StaffAPIView
from apps.internal.query_params import bounded_int
from apps.ledger import balances, checks, payouts, posting
from apps.ledger.models import JournalEntry, LedgerAccount, Payout
from apps.merchants.models import Merchant, parse_mode

OPERATOR_OR_ADMIN = (Role.MERCHANT_OPERATOR, Role.ADMINISTRATOR)
Kind = LedgerAccount.Kind


def _rules() -> dict:
    r = settings.GATEWAY_RULES
    return {"fee_percent_bps": r["FEE_PERCENT_BPS"], "fee_fixed": r["FEE_FIXED_CENTS"],
            "reserve_bps": r["RESERVE_BPS"], "reserve_hold_days": r["RESERVE_HOLD_DAYS"],
            "payout_minimum": r["PAYOUT_MIN_CENTS"]}


def _auto_payout(merchant) -> dict:
    """When the balance goes out on its own (v2 automatic payouts)."""
    from apps.ledger import auto_payouts

    return {"hour_sgt": settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"],
            "next_run_at": rfc3339(auto_payouts.next_run()),
            "wait_days": payouts.wait_days(merchant)}


def _payout_row(payout) -> dict:
    return {**payouts.to_dict(payout), "automatic": payout.automatic,
            "account_last4": payout.account_last4 or None}


def _kind_total(kind: str, currency: str = "SGD", livemode: bool = False) -> int:
    total = (LedgerAccount.objects.filter(kind=kind, currency=currency, livemode=livemode)
             .aggregate(t=Sum("lines__amount"))["t"] or 0)
    return total if kind in LedgerAccount.DEBIT_NORMAL else -total


def _mode(request) -> bool:
    return parse_mode(request.query_params.get("mode"))


def merchant_balance(merchant, livemode: bool = False) -> dict:
    b = posting.merchant_balances(merchant, livemode=livemode)
    return {"merchant_id": merchant.public_id, "merchant_name": merchant.name,
            "available": b["available"], "reserve": b["reserve"]}


def entry_to_dict(entry: JournalEntry) -> dict:
    return {
        "id": entry.public_id,
        "object": "journal_entry",
        "kind": entry.kind,
        "livemode": entry.livemode,
        "description": entry.description,
        "merchant_id": entry.merchant.public_id,
        "merchant_name": entry.merchant.name,
        "payment_id": entry.payment.public_id if entry.payment_id else None,
        "payment_reference": entry.payment.reference if entry.payment_id else None,
        "refund_id": entry.refund.public_id if entry.refund_id else None,
        "payout_id": entry.payout.public_id if entry.payout_id else None,
        "occurred_at": rfc3339(entry.occurred_at),
        "posted_at": rfc3339(entry.posted_at),
        "backfilled": entry.backfilled,
        "lines": [{"account": line.account.kind, "memo": line.memo, "amount": line.amount,
                   "currency": line.currency} for line in entry.lines.all()],
    }


class BalanceView(StaffAPIView):
    roles = OPERATOR_OR_ADMIN

    def get(self, request):
        live = _mode(request)
        if self.staff.is_operator:
            merchant = self.staff.merchant
            return Response({"object": "balance", "scope": "merchant", "livemode": live,
                             "currency": "SGD", **merchant_balance(merchant, live),
                             "next_release": balances.next_release(merchant, live),
                             "auto_payout": _auto_payout(merchant),
                             "rules": _rules()})
        merchants = (Merchant.objects.filter(ledger_accounts__livemode=live).distinct()
                     .order_by("name"))
        problems = checks.problems()
        return Response({
            "object": "balance", "scope": "gateway", "livemode": live, "currency": "SGD",
            "network_clearing": _kind_total(Kind.NETWORK_CLEARING, livemode=live),
            "fee_revenue": _kind_total(Kind.FEE_REVENUE, livemode=live),
            "merchants_available": _kind_total(Kind.MERCHANT_AVAILABLE, livemode=live),
            "merchants_reserve": _kind_total(Kind.MERCHANT_RESERVE, livemode=live),
            "entries": JournalEntry.objects.filter(livemode=live).count(),
            "check": {"ok": not problems, "problems": problems[:20]},
            "merchants": [merchant_balance(m, live) for m in merchants],
            "rules": _rules(),
        })


class EntryListView(StaffAPIView):
    roles = OPERATOR_OR_ADMIN

    def get(self, request):
        params = request.query_params
        entries = (JournalEntry.objects.select_related("merchant", "payment", "refund", "payout")
                   .filter(livemode=_mode(request)))
        if self.staff.is_operator:
            entries = entries.filter(merchant_id=self.staff.merchant_id)
        elif params.get("merchant"):
            entries = entries.filter(merchant__public_id=params["merchant"][:32])
        kind = params.get("kind") or ""
        if kind and kind not in JournalEntry.Kind.values:
            raise invalid("invalid_field", "'kind' is not a known entry kind.", param="kind")
        if kind:
            entries = entries.filter(kind=kind)
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 25, 1, 100)
        count = entries.count()
        rows = (entries.prefetch_related("lines__account")
                .order_by("-posted_at", "-id")[(page - 1) * size: page * size])
        return Response({"object": "list", "count": count, "page": page, "page_size": size,
                         "kinds": JournalEntry.Kind.values,
                         "data": [entry_to_dict(e) for e in rows]})


class PayoutListView(StaffAPIView):
    roles = OPERATOR_OR_ADMIN

    def get(self, request):
        params = request.query_params
        rows = Payout.objects.select_related("merchant").filter(livemode=_mode(request))
        if self.staff.is_operator:
            rows = rows.filter(merchant_id=self.staff.merchant_id)
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 25, 1, 100)
        count = rows.count()
        data = [_payout_row(p) for p in rows[(page - 1) * size: page * size]]
        return Response({"object": "list", "count": count, "page": page, "page_size": size,
                         "data": data})

    def post(self, request):
        if not self.staff.is_operator:
            raise exceptions.PermissionDenied("Only the merchant can pay out.",
                                              code="role_not_allowed")
        body = body_or_empty(request)
        livemode = parse_mode(body.get("mode"))
        # Optional Idempotency-Key (the dashboard sends one): a double tap on Pay out gets the
        # first payout back for a day instead of paying out twice.
        key = (request.headers.get("Idempotency-Key") or "").strip()[:200]
        if not key:
            return Response(_payout_row(self._create(request, body, livemode)),
                            status=status.HTTP_201_CREATED)
        seen = f"payout-key:{self.staff.merchant.public_id}:{int(livemode)}:{key}"
        with counter_lock(seen):
            earlier = cache.get(seen)
            payout = (Payout.objects.filter(public_id=earlier, merchant=self.staff.merchant)
                      .first() if earlier else None)
            if payout is not None:
                return Response(_payout_row(payout), status=status.HTTP_200_OK)
            payout = self._create(request, body, livemode)
            cache.set(seen, payout.public_id, 24 * 3600)
        return Response(_payout_row(payout), status=status.HTTP_201_CREATED)

    def _create(self, request, body, livemode):
        return payouts.create(self.staff.merchant, body.get("amount"),
                              actor_type="staff", actor_id=self.staff.public_id,
                              request_id=getattr(request, "request_id", ""),
                              livemode=livemode)


def _settlement_files(view, request):
    from apps.ledger.models import SettlementFile

    rows = (SettlementFile.objects.select_related("merchant")
            .filter(livemode=_mode(request)))
    if view.staff.is_operator:
        rows = rows.filter(merchant_id=view.staff.merchant_id)
    return rows


class SettlementFileListView(StaffAPIView):
    """v2 settlement files: the merchant's daily CSVs (operator: own; administrator: all,
    `merchant=` to filter). GET settlements?mode=&merchant=&page=&page_size="""

    roles = OPERATOR_OR_ADMIN

    def get(self, request):
        from apps.ledger import settlement

        params = request.query_params
        rows = _settlement_files(self, request)
        if not self.staff.is_operator and params.get("merchant"):
            rows = rows.filter(merchant__public_id=params["merchant"][:32])
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 25, 1, 100)
        count = rows.count()
        data = []
        for f in rows.order_by("-business_date", "merchant__name")[(page - 1) * size:
                                                                    page * size]:
            d = settlement.to_dict(f, base="/internal/settlements")
            d["merchant_name"] = f.merchant.name
            data.append(d)
        return Response({"object": "list", "count": count, "page": page, "page_size": size,
                         "data": data})


class SettlementFileCsvView(StaffAPIView):
    roles = OPERATOR_OR_ADMIN

    def get(self, request, file_id: str):
        from apps.common.errors import not_found
        from apps.ledger import settlement

        f = _settlement_files(self, request).filter(public_id=file_id[:32]).first()
        if f is None:
            raise not_found()
        return settlement.csv_response(f)


class StatementListView(StaffAPIView):
    """v2 monthly statements (docs/v2/STATEMENTS.md): the months the operator can download,
    newest first, this month (to date) included. GET statements?mode="""

    roles = (Role.MERCHANT_OPERATOR,)

    def get(self, request):
        from apps.ledger import statements

        merchant = self.staff.merchant
        months = statements.available_months(merchant, _mode(request))
        return Response({"object": "list", "count": len(months),
                         "data": [statements.to_dict(merchant, y, m) for y, m in months]})


class StatementPdfView(StaffAPIView):
    """One month's statement as a PDF. GET statements/<YYYY-MM>/pdf?mode="""

    roles = (Role.MERCHANT_OPERATOR,)

    def get(self, request, month: str):
        from apps.ledger import statements

        merchant, live = self.staff.merchant, _mode(request)
        year, mon = statements.parse_month(month[:7], merchant, live)
        return statements.pdf_response(merchant, year, mon, livemode=live)
