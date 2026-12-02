"""The acquirer's dispute API (/sim/disputes), called only by the gateway. Replies are signed.

* GET  /sim/disputes/events?after=<sequence>&limit=   the feed, oldest first
* GET  /sim/disputes/{dispute_id}
* POST /sim/disputes/{dispute_id}/respond {"action": "accept"|"challenge", "evidence"?}
       409 dispute_not_open (signed, with the dispute) once it was answered
"""
import json

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.common.http import ApiError, error_reply, gateway_only, json_reply
from apps.disputes import service
from apps.disputes.models import Dispute


def _int(value, name: str, default: int, low: int, high: int) -> int:
    try:
        number = int(value) if value is not None else default
    except ValueError:
        number = low - 1
    if not low <= number <= high:
        raise ApiError(400, "invalid_field", f"'{name}' must be {low} to {high}.", name)
    return number


@require_GET
@gateway_only
def events(request):
    after = _int(request.GET.get("after"), "after", 0, 0, 2**62)
    limit = _int(request.GET.get("limit"), "limit", 100, 1, 500)
    data, more = service.events_after(after, limit)
    return json_reply({"data": data, "has_more": more}, signed=True)


@require_GET
@gateway_only
def detail(request, dispute_id: str):
    dispute = (Dispute.objects.select_related("authorisation")
               .filter(dispute_id=dispute_id[:32]).first())
    if dispute is None:
        raise ApiError(404, "not_found", "No such dispute.", "dispute_id")
    return json_reply(service.to_dict(dispute), signed=True)


@csrf_exempt
@require_POST
@gateway_only
def respond(request, dispute_id: str):
    try:
        body = json.loads(request.body or b"null")
    except ValueError:
        raise ApiError(400, "invalid_request", "Body must be JSON.") from None
    action, evidence = service.parse_response(body)
    try:
        dispute = service.respond(dispute_id[:32], action, evidence)
    except service.NotOpen as exc:
        return error_reply(request, 409, "dispute_not_open", "This dispute was already "
                           "answered.", "dispute_id", dispute=service.to_dict(exc.dispute))
    return json_reply(service.to_dict(dispute), signed=True)
