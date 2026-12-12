"""The acquirer's side: turn an authorise request into a 0100 and read the 0110.

The simulator's /sim API is the acquirer. It no longer decides; it asks the issuer through
the switch and records what came back, with the trace (contracts/NETWORK-CONTRACT.md 5).

v2 self-healing (section 14, apps/resilience): the acquirer watches its link to the switch.
A dead switch answers 91 at once instead of after a timeout, and a capture, cancel or refund
that cannot reach it is held and delivered in order later (the hop says "stored").
`health()` is the echo test the gateway runs every few seconds.
"""
import time
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from apps.network import iso, nodes, transport
from apps.operations.models import OperationRecord
from apps.resilience import service as resilience

ACQUIRER = "acquirer"
FOLLOW_UP_MTI = {OperationRecord.Type.CAPTURE: iso.ADVICE,
                 OperationRecord.Type.CANCEL: iso.REVERSAL,
                 OperationRecord.Type.REFUND: iso.FINANCIAL_REQUEST}


@dataclass(frozen=True)
class Decision:
    approved: bool
    decline_reason: str
    network: dict


def _send(request: dict) -> dict | None:
    """To the switch over the watched link; afterwards deliver anything held for it."""
    reply = resilience.call(resilience.ACQUIRER_SWITCH, request, transport.to_switch)
    if reply is not None:
        resilience.drain(resilience.ACQUIRER_SWITCH, transport.to_switch)
    return reply


def _exchange(request: dict, started: float, three_ds: dict | None = None,
              network_token: dict | None = None, reply: dict | None = None,
              stored: bool = False) -> Decision:
    """Send to the switch (unless `reply` or `stored`) and turn the answer into a decision.

    Unreachable = 91. `stored`: a follow-up the acquirer held for later (approved, 00).
    """
    acquirer_flags = {}
    if stored:
        response, downstream = iso.response_to(request, iso.APPROVED), []
        acquirer_flags = {"stored": True}
    else:
        reply = reply if reply is not None else _send(request)
        if reply is None:
            response, downstream = iso.response_to(request, iso.ISSUER_UNAVAILABLE), []
        else:
            response, downstream = reply["message"], list(reply.get("trace", []))
    code = iso.response_code(response)
    fields = response.get("fields", {})
    trace = [{**nodes.hop(ACQUIRER, request, response, started), **acquirer_flags},
             *downstream]
    network = {
        "stan": request["fields"]["11"],
        "rrn": request["fields"]["37"],
        "auth_code": fields.get("38") if code == iso.APPROVED else None,
        "response_code": code,
        "response_text": iso.RESPONSE_TEXT.get(code, "Unknown"),
        "trace": trace,
    }
    if any(h.get("stand_in") for h in trace):  # v2: approved by the switch for the issuer
        network["stand_in"] = True
    if any(h.get("stored") for h in trace):  # v2: held for the issuer, delivered later
        network["stored"] = True
    if three_ds is not None:  # v2: the 0100 carried the bank's 3-D Secure proof
        network["three_ds"] = three_ds
    if network_token is not None:  # v2: DE 2 was a network token, swapped at the bank
        network["network_token"] = network_token
    if code == iso.APPROVED:
        return Decision(True, "", network)
    return Decision(False, iso.DECLINE_REASON.get(code, "card_declined"), network)


def authorise(body: dict) -> Decision:
    started = time.monotonic()
    card = body["card"]
    request = iso.authorisation_request(
        pan=card["number"], expiry_month=card["expiry_month"], expiry_year=card["expiry_year"],
        amount=body["amount"], merchant_id=body["merchant_id"],
        authentication=body.get("authentication"), merchant_name=body.get("merchant_name"),
        cryptogram=card.get("cryptogram"))
    authentication = body.get("authentication")
    three_ds = ({"three_ds_id": authentication["three_ds_id"], "eci": authentication["eci"]}
                if authentication else None)
    network_token = ({"token_last4": card["number"][-4:]} if card.get("cryptogram") else None)
    return _exchange(request, started, three_ds, network_token)


@dataclass(frozen=True)
class TokenAnswer:
    """The token service's 0310: its response code, DE 48 and the hops it took."""

    code: str
    data: str
    trace: list


def token_request(request: dict) -> TokenAnswer:
    """A 0300 to the bank's token service through the switch. Unreachable = 91."""
    started = time.monotonic()
    reply = _send(request)
    if reply is None:
        response, downstream = iso.response_to(request, iso.ISSUER_UNAVAILABLE), []
    else:
        response, downstream = reply["message"], list(reply.get("trace", []))
    code = iso.response_code(response)
    data = response.get("fields", {}).get("48") if code == iso.APPROVED else ""
    return TokenAnswer(code, data if isinstance(data, str) else "",
                       [nodes.hop(ACQUIRER, request, response, started), *downstream])


def follow_up(op_type: str, *, authorisation_id: str, amount: int, merchant_id: str
              ) -> Decision | None:
    """Capture, cancel or refund over the network, once the acquirer's own checks passed.

    None for an authorisation made before v2 (it has no STAN or RRN to point at): the
    acquirer then decides alone, as in v1.
    """
    started = time.monotonic()
    original = (OperationRecord.objects.filter(operation_id=authorisation_id)
                .values_list("network", flat=True).first())
    if not original:
        return None
    request = iso.follow_up(mti=FOLLOW_UP_MTI[op_type], amount=amount,
                            merchant_id=merchant_id, original=original)
    link = resilience.ACQUIRER_SWITCH
    if resilience.held(link):  # keep the order: behind what is already held
        resilience.store(link, request, resilience.StoredMessage.Kind.FOLLOW_UP)
        resilience.drain(link, transport.to_switch)
        return _exchange(request, started, stored=True)
    reply = resilience.call(link, request, transport.to_switch)
    if reply is None:
        resilience.store(link, request, resilience.StoredMessage.Kind.FOLLOW_UP)
        return _exchange(request, started, stored=True)
    return _exchange(request, started, reply=reply)


def health() -> dict:
    """The echo test (0800) through the network, for the gateway's watchdog.

    Probes the switch even if it is marked down (it is what the probe is for), lets the
    switch probe the issuer, and delivers what is held on the way. Never card data.
    """
    started = time.monotonic()
    request = iso.echo_test()
    link = resilience.ACQUIRER_SWITCH
    reply = resilience.probe(link, request, transport.to_switch)
    if reply is not None:
        resilience.drain(link, transport.to_switch)
    response = (reply or {}).get("message") or iso.response_to(request,
                                                                 iso.ISSUER_UNAVAILABLE)
    downstream = list((reply or {}).get("trace", []))
    queue = resilience.parse_queue(response.get("fields", {}).get("48"))
    switch_up = reply is not None
    issuer_up = switch_up and iso.response_code(response) == iso.APPROVED
    since = timezone.now() - timedelta(hours=1)
    stand_ins = OperationRecord.objects.filter(recorded_at__gte=since,
                                               network__stand_in=True).count()
    return {
        "object": "network_health",
        "checked_at": timezone.now().isoformat().replace("+00:00", "Z"),
        "nodes": {
            "acquirer": {"status": "up",
                         "held": resilience.held(link),
                         "oldest_held_seconds": resilience.oldest_held_seconds(link)},
            "switch": {"status": "up" if switch_up else "down",
                       "held": queue[0] if queue else None,
                       "oldest_held_seconds": queue[1] if queue else None},
            "issuer": {"status": "up" if issuer_up else ("down" if switch_up else "unknown")},
        },
        "stand_in_approvals_last_hour": stand_ins,
        "trace": [nodes.hop(ACQUIRER, request, response, started), *downstream],
    }

