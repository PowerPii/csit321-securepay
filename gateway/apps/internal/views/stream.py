"""Live risk signals for fraud analysts and administrators (v2 streaming risk,
docs/v2/STREAMING-RISK.md).

* GET  fraud/stream?mode=               the processor's position, the rules, recent signals
* POST fraud/stream/signals/{id}/clear  close an open signal early; audited
"""
from django.db import transaction
from rest_framework.response import Response

from apps.audit.models import AuditEvent
from apps.audit.models import record as audit
from apps.common.errors import ApiError, not_found
from apps.internal.access import ANALYST_OR_ADMIN, StaffAPIView
from apps.merchants.models import parse_mode
from apps.risk import stream
from apps.risk.models import StreamSignal


class StreamView(StaffAPIView):
    roles = ANALYST_OR_ADMIN

    def get(self, request):
        return Response(stream.overview(parse_mode(request.query_params.get("mode"))))


class StreamSignalClearView(StaffAPIView):
    roles = ANALYST_OR_ADMIN

    def post(self, request, signal_id: str):
        with transaction.atomic():
            signal = (StreamSignal.objects.select_for_update(of=("self",)).select_related("merchant")
                      .filter(public_id=signal_id[:32]).first())
            if signal is None:
                raise not_found()
            if signal.status != StreamSignal.Status.OPEN:
                raise ApiError(409, "signal_not_open", "This signal is no longer open.")
            stream.clear(signal, self.staff.public_id)
            audit("risk.stream_signal_cleared", actor_type=AuditEvent.ActorType.STAFF,
                  actor_id=self.staff.public_id,
                  merchant_id=signal.merchant.public_id if signal.merchant_id else "",
                  target_type="stream_signal", target_id=signal.public_id,
                  request_id=getattr(request, "request_id", ""),
                  details={"rule": signal.rule, "detail": signal.detail})
        return Response(stream.signal_to_dict(signal))
