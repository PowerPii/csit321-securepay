"""SecurePay Bank's account API (/sim/bank), called only by the gateway. Replies are signed."""
import json

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.bank import service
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
            "account_number": service.masked(credit.account.account_number)}
    return json_reply(data, 201 if created else 200, signed=True, replayed=not created)


@require_GET
@gateway_only
def account(request, merchant_id: str):
    return json_reply(service.account_for(merchant_id), signed=True)
