"""The switch and the issuer (contracts/NETWORK-CONTRACT.md section 2).

Each node takes a 0100 and returns `{"message": <0110>, "trace": [hops]}`, its own hop
first. A hop names the node and the response code it saw, never the card number.

- The switch ("SecurePay Switch") routes an authorisation by the card's first digit: 4
  (Visa), 5 or 2 (Mastercard) go to the one issuer, anything else is answered 15 (no such
  issuer). A capture, cancel or refund has no card number; it goes to the issuer of the
  authorisation its DE 90 names (there is one issuer).
- The issuer ("SecurePay Bank") holds the cardholder accounts. Its decisions are the test
  cards of SIMULATOR-CONTRACT.md section 5, so every card behaves as it did in v1. It
  accepts every well-formed follow-up: the acquirer has already checked the amounts and
  the authorisation's state, as in v1.
- v2 issuing: cards in the bank's own range (4571 20) are virtual cards merchants created;
  the bank checks them against their stored limits (apps/issuing, NETWORK-CONTRACT.md 9).
- v2 bank sandbox: cards in the debit range (4571 30) belong to personal accounts at the
  bank; a payment holds money on the account, a capture posts it (apps/bank/cards.py).
- v2 3-D Secure: a 0100 that carries the bank's proof in DE 48 is checked first; a proof
  for another card or amount, or one already used, is 05 (apps/threeds, section 10).
- v2 chargebacks (section 12): the issuer also starts messages. The switch sends a 0422 or
  0622 (MTI ending in 2: issuer-originated) to the acquirer, and the acquirer node records
  the dispute (apps/disputes). The merchant's answer (0620) goes to the issuer like a
  follow-up, and the bank keeps it on the case (apps/bank/disputes.py).
- v2 network tokens (section 13): the bank is also the token service (apps/tokens). A 0300
  makes, uses or deletes a token. A 0100 whose DE 2 is a token is swapped back to the real
  card first, if its DE 48 cryptogram is good, and then decided like any other.
- v2 self-healing (section 14, apps/resilience): the switch watches the issuer. While it is
  down the switch stands in for plain card payments up to a limit (its hop says
  "stand_in") and holds captures, cancels and refunds for it ("stored"), and delivers them,
  with a 0120 advice for each stand-in approval, once it is back. A 0800 echo test asks
  each node in turn whether the next one is there.
"""
import time
from collections.abc import Callable

from django.utils import timezone

from apps.bank import cards as bank_cards
from apps.issuing import service as issuing
from apps.network import iso
from apps.operations.test_cards import Behaviour, behaviour_for
from apps.threeds import service as threeds
from apps.tokens import service as tokens

SWITCH = "switch"
ISSUER = "issuer"
ACQUIRER = "acquirer"
ROUTED_PREFIXES = ("4", "5", "2")

ISSUER_CODES = {
    Behaviour.APPROVE: iso.APPROVED,
    # TIMEOUT and SLOW are approvals whose reply the acquirer loses or delays on the way back.
    Behaviour.TIMEOUT: iso.APPROVED,
    Behaviour.SLOW: iso.APPROVED,
    Behaviour.DROP_REQUEST: iso.APPROVED,  # never sent: the acquirer drops it first
    Behaviour.DECLINE_FUNDS: iso.INSUFFICIENT_FUNDS,
    Behaviour.DECLINE_GENERIC: iso.DO_NOT_HONOUR,
}


def hop(node: str, request: dict, response: dict, started: float) -> dict:
    return {"node": node, "mti_in": request.get("mti"), "mti_out": response.get("mti"),
            "response_code": iso.response_code(response),
            "elapsed_ms": max(0, round((time.monotonic() - started) * 1000))}


def _expired(yymm: str, today: tuple[int, int]) -> bool:
    try:
        year, month = 2000 + int(yymm[:2]), int(yymm[2:])
    except (TypeError, ValueError):
        return True
    return (year, month) < today


def issuer(request: dict, today: tuple[int, int] | None = None) -> dict:
    started = time.monotonic()
    fields = request.get("fields", {})
    if today is None:
        now = timezone.now().date()
        today = (now.year, now.month)
    mti = request.get("mti")
    if mti in (iso.STAND_IN_ADVICE, iso.NETWORK_MANAGEMENT):
        from apps.resilience import service as resilience

        code = (resilience.receive_stand_in(fields) if mti == iso.STAND_IN_ADVICE
                else iso.APPROVED)
        response = iso.response_to(request, code)
        return {"message": response, "trace": [hop(ISSUER, request, response, started)]}
    if mti == iso.TOKEN_REQUEST:
        code, answer = tokens.handle(fields, today)
        response = iso.response_to(request, code)
        if answer:
            response["fields"]["48"] = answer
        return {"message": response, "trace": [hop(ISSUER, request, response, started)]}
    if mti == iso.AUTH_REQUEST and tokens.is_token(str(fields.get("2", ""))):
        token_code, fields = tokens.detokenise(fields, today)  # the real card from here on
    else:
        token_code = None
    if token_code is not None:
        code = token_code
    elif mti == iso.DISPUTE_ANSWER:
        from apps.bank import disputes as bank_disputes

        code = (bank_disputes.receive_answer(fields)
                if iso.valid_original_data(fields.get("90")) else iso.SYSTEM_MALFUNCTION)
    elif mti in iso.FOLLOW_UPS:
        code = iso.APPROVED if iso.valid_original_data(fields.get("90")) else \
            iso.SYSTEM_MALFUNCTION
        if code == iso.APPROVED:
            issuing.follow_up(mti, fields)  # gives back to an issued card's limit
            bank_cards.follow_up(mti, fields)  # posts, releases or refunds a debit card hold
    elif mti != iso.AUTH_REQUEST or "2" not in fields:
        code = iso.SYSTEM_MALFUNCTION
    elif not threeds.check_proof(fields):
        code = iso.DO_NOT_HONOUR  # v2: a 3-D Secure proof the bank did not make, or reused
    elif issuing.is_issued(str(fields["2"])):
        code = issuing.authorise(fields, today)  # SecurePay Bank's own virtual cards
    elif bank_cards.is_debit(str(fields["2"])):
        code = bank_cards.authorise(fields, today)  # a personal account's debit card
    elif _expired(fields.get("14", ""), today):
        code = iso.EXPIRED_CARD
    else:
        code = ISSUER_CODES[behaviour_for(fields["2"])]
    response = iso.response_to(request, code)
    return {"message": response, "trace": [hop(ISSUER, request, response, started)]}


def acquirer(request: dict) -> dict:
    """The acquirer's side of an issuer-originated message: a chargeback or an outcome."""
    from apps.disputes import service as disputes

    started = time.monotonic()
    fields = request.get("fields", {})
    mti = request.get("mti")
    if mti not in iso.FROM_ISSUER or not iso.valid_original_data(fields.get("90")):
        code = iso.SYSTEM_MALFUNCTION
    elif mti == iso.CHARGEBACK:
        code = disputes.receive_chargeback(fields)
    else:
        code = disputes.receive_outcome(fields)
    response = iso.response_to(request, code)
    return {"message": response, "trace": [hop(ACQUIRER, request, response, started)]}


def switch(request: dict, forward: Callable[[dict], dict],
           forward_to_acquirer: Callable[[dict], dict] | None = None) -> dict:
    """Route to the issuer through `forward` (v2 self-healing: over a watched link).

    v2 chargebacks: a message the issuer started (MTI ending in 2) goes to the one acquirer
    through `forward_to_acquirer` instead.
    """
    from apps.resilience import service as resilience

    started = time.monotonic()
    fields = request.get("fields", {})
    mti = request.get("mti")
    flags: dict = {}
    if mti == iso.NETWORK_MANAGEMENT:
        response, downstream = resilience.switch_echo(request, forward)
        return {"message": response,
                "trace": [hop(SWITCH, request, response, started), *downstream]}
    to_issuer = mti not in iso.FROM_ISSUER
    if not to_issuer:
        forward = forward_to_acquirer or acquirer
        routable = iso.valid_original_data(fields.get("90"))
    elif mti == iso.TOKEN_REQUEST:
        routable = isinstance(fields.get("48"), str)  # one token service, at the bank
    elif mti in (*iso.FOLLOW_UPS, iso.DISPUTE_ANSWER):
        routable = iso.valid_original_data(fields.get("90"))
    else:
        routable = str(fields.get("2", "")).startswith(ROUTED_PREFIXES)
    if not routable:
        response, downstream = iso.response_to(request, iso.NO_SUCH_ISSUER), []
    elif to_issuer:
        response, downstream, flags = resilience.switch_to_issuer(request, forward)
    else:
        try:
            reply = forward(request)
            response, downstream = reply["message"], list(reply.get("trace", []))
        except NetworkError:
            response, downstream = iso.response_to(request, iso.ISSUER_UNAVAILABLE), []
    return {"message": response,
            "trace": [{**hop(SWITCH, request, response, started), **flags}, *downstream]}


class NetworkError(Exception):
    """A node did not answer with a signed, well-formed reply."""
