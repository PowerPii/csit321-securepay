"""Kopi Bank's account API (/sim/bank), called only by the gateway. Replies are signed."""
import json

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.bank import paynow, service
from apps.common.http import ApiError, gateway_only, json_reply


@csrf_exempt
@require_POST
@gateway_only
def transfer(request):
    try:
        body = json.loads(request.body or b"null")
    except ValueError:
        raise ApiError(400, "invalid_request", "Body must be JSON.") from None
    credit, created = service.transfer(service.parse_transfer(body))
    data = {**service.transaction_to_dict(credit), "status": "credited",
            "account_number": service.masked(credit.account.account_number),
            "account_type": credit.account.kind}
    return json_reply(data, 201 if created else 200, signed=True, replayed=not created)


@csrf_exempt
@require_POST
@gateway_only
def verify(request):
    """Does this account exist, of which type, and do the name and UEN match? (v2)"""
    try:
        body = json.loads(request.body or b"null")
    except ValueError:
        raise ApiError(400, "invalid_request", "Body must be JSON.") from None
    return json_reply(service.verify(service.parse_verify(body)), signed=True)


# v2 simulated PayNow (docs/v2/PAYNOW.md): the gateway's QR requests. Replies are signed.

@csrf_exempt
@require_POST
@gateway_only
def paynow_create(request):
    try:
        body = json.loads(request.body or b"null")
    except ValueError:
        raise ApiError(400, "invalid_request", "Body must be JSON.") from None
    found, created = paynow.create(paynow.parse_create(body))
    return json_reply(paynow.to_dict(found), 201 if created else 200, signed=True,
                      replayed=not created)


@require_GET
@gateway_only
def paynow_detail(request, request_id: str):
    return json_reply(paynow.to_dict(paynow.get(request_id)), signed=True)


@csrf_exempt
@require_POST
@gateway_only
def paynow_cancel(request, request_id: str):
    return json_reply(paynow.to_dict(paynow.cancel(request_id)), signed=True)


@csrf_exempt
@require_POST
@gateway_only
def paynow_return(request, request_id: str):
    return json_reply(paynow.to_dict(paynow.return_unused(request_id)), signed=True)
