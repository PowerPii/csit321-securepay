"""Kopi Bank's public online-banking API (/bank/api), used by the bank's own site.

Served by the issuer (SIM_ROLE issuer or all), the only node that holds the accounts. Caddy
forwards https://bank.<domain>/api/* here; nothing else of the simulator is public. These
replies are for a browser: not signed, never cached, JSON only. A state-changing request
must be JSON and come from the bank's own page (Origin check), on top of the SameSite=Strict
session cookie.
"""
import json
from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.bank import age, disputes, paynow, personal, statements, transfers
from apps.common.http import ApiError
from apps.common.ids import new_id
from apps.threeds import service as threeds


def _reply(data: dict | None, status: int = 200) -> HttpResponse:
    body = b"" if data is None else json.dumps(data, separators=(",", ":")).encode()
    response = HttpResponse(body, status=status, content_type="application/json")
    response["Cache-Control"] = "no-store"
    return response


def _with_cookie(response: HttpResponse, token: str) -> HttpResponse:
    response.set_cookie(personal.COOKIE, token, max_age=int(personal.SESSION_IDLE
                                                            .total_seconds()),
                        httponly=True, secure=not settings.DEBUG, samesite="Strict", path="/")
    return response


def _same_origin(request) -> bool:
    origin = request.headers.get("Origin")
    if not origin:
        return False
    return urlsplit(origin).netloc == request.get_host()


def public(view):
    """Error replies as JSON; POSTs must be JSON from the bank's own page."""

    def wrapper(request, *args, **kwargs):
        try:
            if request.method == "POST":
                if not _same_origin(request):
                    raise ApiError(403, "cross_origin", "Requests must come from the bank's "
                                   "own site.")
                if request.content_type != "application/json":
                    raise ApiError(415, "json_only", "Send JSON.")
                try:
                    request.json = json.loads(request.body or b"{}")
                except ValueError:
                    raise ApiError(400, "invalid_request", "Body must be JSON.") from None
                if not isinstance(request.json, dict):
                    raise ApiError(400, "invalid_request", "Body must be a JSON object.")
            return view(request, *args, **kwargs)
        except ApiError as exc:
            return _reply({"error": {"code": exc.code, "message": exc.message,
                                     "param": exc.param, "request_id": new_id("req")}},
                          exc.status)

    wrapper.__name__ = view.__name__
    wrapper.__doc__ = view.__doc__
    return csrf_exempt(wrapper)


@require_POST
@public
def sign_up(request):
    account, token = personal.sign_up(request.json, request)
    return _with_cookie(_reply(personal.overview(account), 201), token)


@require_POST
@public
def sign_in(request):
    account, token = personal.sign_in(request.json)
    return _with_cookie(_reply(personal.overview(account)), token)


@require_POST
@public
def sign_out(request):
    personal.sign_out(request)
    response = _reply(None, 204)
    response.delete_cookie(personal.COOKIE, path="/", samesite="Strict")
    return response


@require_GET
@public
def account(request):
    return _reply(personal.overview(personal.session_account(request)))


@require_POST
@public
def reveal_card(request):
    return _reply(personal.reveal_card(personal.session_account(request), request.json))


@require_POST
@public
def top_up(request):
    account = personal.session_account(request)
    personal.top_up(account, request.json)
    account.refresh_from_db()
    return _reply(personal.overview(account))


@require_POST
@public
def open_dispute(request):
    """v2 chargebacks: dispute a posted card payment (docs/v2/CHARGEBACKS.md)."""
    account = personal.session_account(request)
    disputes.open_dispute(account, request.json)
    account.refresh_from_db()
    return _reply(personal.overview(account), 201)


@require_POST
@public
def decide_dispute(request, case_id: str):
    """v2 chargebacks: after the shop's answer, the holder says who is right."""
    account = personal.session_account(request)
    disputes.decide(account, case_id, request.json)
    account.refresh_from_db()
    return _reply(personal.overview(account))


@require_POST
@public
def birth_date(request):
    """v2 ZK age proofs (docs/v2/ZK-AGE.md): tell the bank your date of birth, once."""
    account = personal.session_account(request)
    age.set_birth_date(account, request.json)
    return _reply(personal.overview(account))


@require_POST
@public
def age_credential(request):
    """v2 ZK age proofs: the birth date, a fresh salt and the signed commitment, for the
    bank's own page to prove "old enough" with. Never cached, never shown to a shop."""
    return _reply(age.issue(personal.session_account(request)))


def _signed_in_or_none(request):
    try:
        return personal.session_account(request)
    except ApiError:
        return None


@require_GET
@public
def paynow_request(request, request_id: str):
    """v2 simulated PayNow (docs/v2/PAYNOW.md): what a scanned QR asks for. Shown before
    signing in, as a real PayNow QR shows the shop and amount to anyone who scans it."""
    return _reply(paynow.public_dict(paynow.get(request_id), _signed_in_or_none(request)))


@require_POST
@public
def paynow_pay(request, request_id: str):
    """v2 simulated PayNow: pay the QR from the signed-in account, at once."""
    account = personal.session_account(request)
    paid = paynow.pay(account, request_id)
    account.refresh_from_db()
    return _reply({"paynow": paynow.public_dict(paid, account),
                   "account": personal.overview(account)})


# ---- transfers and PayNow between account holders (transfers.py) -------------------------

@require_POST
@public
def payee_lookup(request):
    """The name on an account number, to confirm before sending."""
    return _reply(transfers.look_up(personal.session_account(request), request.json))


@require_POST
@public
def transfer(request):
    account = personal.session_account(request)
    debit = transfers.send(account, request.json)
    account.refresh_from_db()
    return _reply({"transaction": debit.reference, "account": personal.overview(account)}, 201)


@require_POST
@public
def paynow_mobile(request):
    """A personal account links (or unlinks, with null) its mobile number to PayNow."""
    account = personal.session_account(request)
    transfers.register_mobile(account, request.json)
    account.refresh_from_db()
    return _reply(personal.overview(account))


@require_POST
@public
def scan(request):
    """Scan and Pay: what a scanned PayNow QR (or a typed mobile number or UEN) pays."""
    account = personal.session_account(request)
    found = transfers.scan(account, request.json, paynow.open_by_reference)
    if found["type"] == "checkout":
        found = {**found, "paynow": paynow.public_dict(paynow.get(found["request_id"]),
                                                       account)}
    return _reply(found)


@require_POST
@public
def paynow_send(request):
    """Pay a person's or a business's PayNow code from the signed-in account."""
    account = personal.session_account(request)
    debit = transfers.pay_code(account, request.json)
    account.refresh_from_db()
    return _reply({"transaction": debit.reference, "account": personal.overview(account)}, 201)


@require_POST
@public
def approve_card_payment(request, three_ds_id: str):
    """Approve or decline a card payment in the app (Messages), instead of typing the code."""
    account = personal.session_account(request)
    threeds.decide_in_app(account.account_id, three_ds_id, request.json)
    account.refresh_from_db()
    return _reply(personal.overview(account))


# v2 monthly statements (docs/v2/STATEMENTS.md): the signed-in account's months, and one
# month as a PDF.
@require_GET
@public
def statement_list(request):
    return _reply(statements.listing(personal.session_account(request)))


@require_GET
@public
def statement_pdf(request, month: str):
    account = personal.session_account(request)
    year, mon = statements.parse_month(month, account)
    return statements.pdf_response(account, year, mon)
