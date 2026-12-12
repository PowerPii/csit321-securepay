"""Network health for administrators (v2 self-healing, docs/v2/SELF-HEALING.md)."""
from rest_framework.response import Response

from apps.internal.access import ADMIN, StaffAPIView
from apps.resilience import service


class NetworkView(StaffAPIView):
    """GET: each node's state from the last echo test, and the latest incidents."""

    roles = ADMIN

    def get(self, request):
        return Response(service.overview())
