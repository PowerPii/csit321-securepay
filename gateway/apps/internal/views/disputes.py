"""Disputes on the staff dashboard (v2 chargebacks, docs/v2/CHARGEBACKS.md).

Merchant operators see their own merchant's disputes and answer them; administrators see
every merchant's, read-only. Fraud analysts are refused. Every list takes `mode=test|live`.

* GET  disputes?mode=&status=&page=&page_size=
* GET  disputes/{id}
* POST disputes/{id}/accept               operator only; audited
* POST disputes/{id}/challenge {evidence} operator only; audited
"""
from rest_framework import exceptions
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.common.errors import invalid, not_found
from apps.common.views import body_or_empty
from apps.disputes import service
from apps.disputes.models import Dispute
from apps.internal.access import StaffAPIView
from apps.internal.query_params import bounded_int
from apps.merchants.models import parse_mode

OPERATOR_OR_ADMIN = (Role.MERCHANT_OPERATOR, Role.ADMINISTRATOR)


def _row(d: Dispute) -> dict:
    return {**service.to_dict(d), "merchant_id": d.merchant.public_id,
            "merchant_name": d.merchant.name, "payment_card_last4": d.payment.card_last4,
            "payment_card_brand": d.payment.card_brand or None}


class _Base(StaffAPIView):
    roles = OPERATOR_OR_ADMIN

    def disputes(self):
        rows = Dispute.objects.select_related("merchant", "payment")
        if self.staff.is_operator:
            rows = rows.filter(merchant_id=self.staff.merchant_id)
        return rows

    def dispute(self, dispute_id: str) -> Dispute:
        found = self.disputes().filter(public_id=dispute_id[:32]).first()
        if found is None:
            raise not_found()
        return found

    def answer(self, request, dispute_id: str, action: str):
        if not self.staff.is_operator:
            raise exceptions.PermissionDenied("Only the merchant can answer its disputes.",
                                              code="role_not_allowed")
        body = body_or_empty(request)
        dispute = service.respond(self.dispute(dispute_id), action, body.get("evidence"),
                                  actor_type="staff", actor_id=self.staff.public_id,
                                  request_id=getattr(request, "request_id", ""))
        return Response(_row(dispute))


class DisputeListView(_Base):
    def get(self, request):
        params = request.query_params
        rows = self.disputes().filter(livemode=parse_mode(params.get("mode")))
        status = params.get("status")
        if status == "open":
            rows = rows.filter(status__in=Dispute.OPEN)
        elif status:
            if status not in Dispute.Status.values:
                raise invalid("invalid_field", "Unknown status.", param="status")
            rows = rows.filter(status=status)
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 25, 1, 100)
        return Response({"object": "list", "count": rows.count(), "page": page,
                         "page_size": size,
                         "needs_response": self.disputes().filter(
                             livemode=parse_mode(params.get("mode")),
                             status=Dispute.Status.NEEDS_RESPONSE).count(),
                         "data": [_row(d) for d in rows[(page - 1) * size: page * size]]})


class DisputeDetailView(_Base):
    def get(self, request, dispute_id: str):
        return Response(_row(self.dispute(dispute_id)))


class DisputeAcceptView(_Base):
    def post(self, request, dispute_id: str):
        return self.answer(request, dispute_id, "accept")


class DisputeChallengeView(_Base):
    def post(self, request, dispute_id: str):
        return self.answer(request, dispute_id, "challenge")
