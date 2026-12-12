"""The acquirer's token API (/sim/tokens), called only by the gateway (v2 network tokens).

Each call becomes a 0300 to SecurePay Bank's token service, through the switch
(contracts/NETWORK-CONTRACT.md section 13); the acquirer keeps nothing. Every reply is
signed. A bank that does not answer is a 503 `issuer_unavailable`; a refusal is a 200 with
`status: "declined"` and the bank's response code, as for an authorisation.

    POST /sim/tokens                      {number, expiry_month, expiry_year, device_id}
    POST /sim/tokens/{token_ref}/cryptogram  {device_id, amount, merchant_id}
    POST /sim/tokens/{token_ref}/delete      {device_id}
"""
import re

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.common.http import ApiError, gateway_only, json_reply
from apps.common.validation import invalid, is_integer, json_object
from apps.network import acquirer, iso
from apps.operations.test_cards import brand_for, luhn_ok
from apps.tokens.service import DEVICE_ID, TOKEN_REF

CARD_NUMBER = re.compile(r"^[0-9]{13,19}$")
MERCHANT_ID = re.compile(r"^mer_[0-9A-Za-z]{24}$")
UNAVAILABLE = (iso.ISSUER_UNAVAILABLE, iso.SYSTEM_MALFUNCTION)


def _fields(body: dict, allowed: set) -> None:
    for name in allowed:
        if name not in body:
            raise invalid("missing_field", f"'{name}' is required.", name)
    for name in body:
        if name not in allowed:
            raise invalid("invalid_field", f"Unknown field '{name}'.", name)
    if not isinstance(body["device_id"], str) or not DEVICE_ID.match(body["device_id"]):
        raise invalid("invalid_field", "'device_id' must be 64 lower-case hex characters.",
                      "device_id")


def _token_ref(token_ref: str) -> str:
    if not TOKEN_REF.match(token_ref):
        raise ApiError(400, "invalid_field", "Not a token reference.", "token_ref")
    return token_ref


def _answer(answer: acquirer.TokenAnswer, data: dict) -> dict:
    if answer.code in UNAVAILABLE:
        raise ApiError(503, "issuer_unavailable", "The card's bank did not answer.")
    network = {"response_code": answer.code,
               "response_text": iso.RESPONSE_TEXT.get(answer.code, "Unknown"),
               "trace": answer.trace}
    if answer.code != iso.APPROVED:
        return {"object": "network_token", "status": "declined", "network": network}
    return {"object": "network_token", **data, "network": network}


@csrf_exempt
@require_POST
@gateway_only
def provision(request):
    body = json_object(request.body)
    _fields(body, {"number", "expiry_month", "expiry_year", "device_id"})
    number, month, year = body["number"], body["expiry_month"], body["expiry_year"]
    if not isinstance(number, str) or not CARD_NUMBER.match(number) or not luhn_ok(number):
        raise invalid("invalid_field", "'number' must be a card number.", "number")
    if not is_integer(month) or not 1 <= month <= 12 or not is_integer(year) or \
            not 2000 <= year <= 2099:
        raise invalid("invalid_field", "Give the card's expiry month and year.", "expiry_month")
    answer = acquirer.token_request(iso.token_request(
        request="TR" + body["device_id"], pan=number, expiry_month=month, expiry_year=year))
    data = answer.data
    if answer.code == iso.APPROVED and (len(data) != 38 or not TOKEN_REF.match(data[2:30])):
        raise ApiError(503, "issuer_unavailable", "The card's bank did not answer.")
    token = {}
    if answer.code == iso.APPROVED:
        token = {"status": "active", "token_ref": data[2:30], "token_last4": data[30:34],
                 "token_expiry_year": 2000 + int(data[34:36]),
                 "token_expiry_month": int(data[36:38]), "card_last4": number[-4:],
                 "brand": brand_for(number)}
    return json_reply(_answer(answer, token), signed=True)


@csrf_exempt
@require_POST
@gateway_only
def cryptogram(request, token_ref: str):
    _token_ref(token_ref)
    body = json_object(request.body)
    _fields(body, {"device_id", "amount", "merchant_id"})
    if not is_integer(body["amount"]) or not 1 <= body["amount"] <= 1_000_000:
        raise invalid("invalid_field", "'amount' must be 1 to 1000000 cents.", "amount")
    if not isinstance(body["merchant_id"], str) or not MERCHANT_ID.match(body["merchant_id"]):
        raise invalid("invalid_field", "'merchant_id' is not a merchant ID.", "merchant_id")
    answer = acquirer.token_request(iso.token_request(
        request="TC" + body["device_id"] + token_ref, amount=body["amount"],
        merchant_id=body["merchant_id"]))
    data = answer.data
    if answer.code == iso.APPROVED and len(data) != 50:
        raise ApiError(503, "issuer_unavailable", "The card's bank did not answer.")
    issued = {}
    if answer.code == iso.APPROVED:
        issued = {"status": "issued", "token_ref": token_ref, "number": data[2:18],
                  "expiry_year": 2000 + int(data[18:20]), "expiry_month": int(data[20:22]),
                  "cryptogram": data[22:50]}
    return json_reply(_answer(answer, issued), signed=True)


@csrf_exempt
@require_POST
@gateway_only
def delete(request, token_ref: str):
    _token_ref(token_ref)
    body = json_object(request.body)
    _fields(body, {"device_id"})
    answer = acquirer.token_request(iso.token_request(request="TD" + body["device_id"]
                                                      + token_ref))
    return json_reply(_answer(answer, {"status": "deleted", "token_ref": token_ref}),
                      signed=True)
