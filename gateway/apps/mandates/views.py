"""Mandates on the account pages, served under /customer/agents (v2 agentic payments).

Same rules as the rest of /customer/ (apps/customers/views.py): same origin, JSON only, the
SameSite=Strict session cookie. The agent's own endpoint is in apps/checkout/views.py.
"""
from typing import ClassVar

from rest_framework.response import Response

from apps.common.throttling import ScopedRateThrottle
from apps.customers.views import CustomerView
from apps.mandates import service


class MandatesView(CustomerView):
    """GET -> mandates, with the shops and saved cards a new one may use."""

    def get(self, request):
        return Response(service.list_mandates(self.session(request).customer))


class CreateView(CustomerView):
    """POST {agent_name, agent_key, merchant, saved_card, per_payment_limit, total_limit,
    days} -> {mandate (pending), options} for navigator.credentials.get()."""

    throttle_classes: ClassVar = [*CustomerView.throttle_classes, ScopedRateThrottle]
    throttle_scope = "customer_auth"

    def post(self, request):
        return Response(service.create(self.session(request), request.data, request))


class ApproveView(CustomerView):
    """POST {mandate, credential} -> the active mandate."""

    def post(self, request):
        return Response(service.approve(self.session(request), request.data, request))


class RevokeView(CustomerView):
    """POST {} -> the revoked mandate. The agent can pay nothing more with it."""

    def post(self, request, mandate_id):
        return Response(service.revoke(self.session(request), mandate_id, request))
