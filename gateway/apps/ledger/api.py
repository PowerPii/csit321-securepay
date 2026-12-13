"""Merchant API: balance and payouts (API-CONTRACT.md section 11, v2 ledger).

* GET  /v1/balance            available, reserve and the next reserve release
* GET  /v1/payouts?limit=   the newest `limit` (default 10, at most 100)
* POST /v1/payouts {"amount": cents}   needs an Idempotency-Key; 201 with the Payout
* GET  /v1/payouts/{payout_id}

Another merchant's payout answers 404, exactly like one that does not exist, and so does a
payout of the other mode: a test key (sp_test_) sees only test money, a live key only live.
"""
from rest_framework import status
from rest_framework.response import Response

from apps.audit.models import AuditEvent
from apps.common.errors import not_found
from apps.internal.query_params import bounded_int
from apps.ledger import balances, payouts
from apps.ledger.models import Payout
from apps.merchants.api import MerchantAPIView
from apps.payments.idempotency import run_idempotent


class BalanceView(MerchantAPIView):
    def get(self, request):
        return Response(balances.balance_to_dict(request.user, livemode=request.auth.livemode))


class PayoutListView(MerchantAPIView):
    def get(self, request):
        params = request.query_params
        limit = bounded_int(params.get("limit"), "limit", 10, 1, 100)
        rows = (Payout.objects.filter(merchant=request.user, livemode=request.auth.livemode)
                .select_related("merchant"))
        page = list(rows.order_by("-created_at", "-id")[:limit + 1])
        return Response({"object": "list", "has_more": len(page) > limit,
                         "data": [payouts.to_dict(p) for p in page[:limit]]})

    def post(self, request):
        merchant, api_key = request.user, request.auth

        def run(body):
            payout = payouts.create(merchant, body.get("amount"),
                                    actor_type=AuditEvent.ActorType.MERCHANT_API,
                                    actor_id=api_key.public_id, request_id=request.request_id,
                                    livemode=api_key.livemode)
            return Response(payouts.to_dict(payout), status=status.HTTP_201_CREATED)

        return run_idempotent(request, run)


class PayoutDetailView(MerchantAPIView):
    def get(self, request, payout_id: str):
        payout = (Payout.objects.select_related("merchant")
                  .filter(public_id=payout_id[:32], merchant=request.user,
                          livemode=request.auth.livemode).first())
        if payout is None:
            raise not_found()
        return Response(payouts.to_dict(payout))


class SettlementFileListView(MerchantAPIView):
    """GET /v1/settlement_files?limit=  the newest days first (v2 settlement files)."""

    def get(self, request):
        from apps.ledger import settlement
        from apps.ledger.models import SettlementFile

        limit = bounded_int(request.query_params.get("limit"), "limit", 10, 1, 100)
        rows = (SettlementFile.objects.filter(merchant=request.user,
                                              livemode=request.auth.livemode)
                .select_related("merchant").order_by("-business_date", "-id"))
        page = list(rows[:limit + 1])
        return Response({"object": "list", "has_more": len(page) > limit,
                         "data": [settlement.to_dict(f) for f in page[:limit]]})


def _own_file(request, file_id: str):
    from apps.ledger.models import SettlementFile

    f = (SettlementFile.objects.select_related("merchant")
         .filter(public_id=file_id[:32], merchant=request.user,
                 livemode=request.auth.livemode).first())
    if f is None:
        raise not_found()
    return f


class SettlementFileDetailView(MerchantAPIView):
    def get(self, request, file_id: str):
        from apps.ledger import settlement

        return Response(settlement.to_dict(_own_file(request, file_id)))


class SettlementFileCsvView(MerchantAPIView):
    """The CSV itself, signed like every reply; `SecurePay-File-SHA256` repeats `sha256`."""

    def get(self, request, file_id: str):
        from apps.ledger import settlement

        return settlement.csv_response(_own_file(request, file_id))
