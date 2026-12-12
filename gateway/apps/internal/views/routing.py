"""Acquirer routing for administrators (v2, docs/v2/ROUTING.md)."""
from rest_framework.response import Response

from apps.common.errors import invalid
from apps.common.views import body_or_empty
from apps.internal.access import ADMIN, StaffAPIView
from apps.routing import service
from apps.routing.models import RoutingPolicy


class RoutingView(StaffAPIView):
    """GET: the routing policy and what it did in the last day. PUT {mode}: change it."""

    roles = ADMIN

    def get(self, request):
        return Response(service.overview())

    def put(self, request):
        mode = body_or_empty(request).get("mode")
        if mode not in RoutingPolicy.Mode.values:
            raise invalid("invalid_field", "Choose securepay, failover or stripe.",
                          param="mode")
        service.set_mode(mode, self.staff.public_id, getattr(request, "request_id", ""))
        return Response(service.overview())
