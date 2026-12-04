"""The acquirer's side of a chargeback (docs/v2/CHARGEBACKS.md, NETWORK-CONTRACT.md 12).

    bank --0422 chargeback--> switch --> here: a Dispute, needs_response; money back to the
                                         cardholder in the simulator's ledger
    gateway --respond accept--> here --0620 "AC"--> bank: lost (the cardholder keeps it)
    gateway --respond challenge--> here --0620 "RP" + evidence--> bank: under_review
    bank --0622 "WN" or "LS"--> here: won (the money comes back) or lost

Each change writes a DisputeEvent; the gateway reads them in order (views.events).
"""
import time

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.common.http import ApiError, rfc3339
from apps.common.ids import new_id
from apps.disputes.models import Dispute, DisputeEvent
from apps.ledger.models import post_chargeback, post_representment
from apps.network import iso, nodes, transport
from apps.operations.models import Authorisation, OperationRecord

REASONS = {code: name for name, code in iso.REASON_CODES.items()}
EVIDENCE_MAX = 1000
ACTIONS = {"accept", "challenge"}


def to_dict(d: Dispute) -> dict:
    return {
        "object": "simulator_dispute", "dispute_id": d.dispute_id, "case_id": d.case_id,
        "merchant_id": d.merchant_id, "payment_id": d.payment_id,
        "authorisation_id": d.authorisation.operation_id, "amount": d.amount,
        "currency": "SGD", "reason": REASONS.get(d.reason_code, "other"),
        "reason_code": d.reason_code, "status": d.status, "evidence": d.evidence or None,
        "created_at": rfc3339(d.created_at), "updated_at": rfc3339(d.updated_at),
        "closed_at": rfc3339(d.closed_at), "network": d.network,
    }


def _event(d: Dispute, kind: str) -> None:
    d.save()
    DisputeEvent.objects.create(dispute=d, type=kind, snapshot=to_dict(d))


def _authorisation_of(original: str) -> OperationRecord | None:
    stan, rrn = original[4:10], original[10:]
    return (OperationRecord.objects.select_related("authorisation")
            .filter(type=OperationRecord.Type.AUTHORISE, status=OperationRecord.Status.APPROVED,
                    network__stan=stan, network__rrn=rrn).first())


def _trace(fields: dict) -> dict:
    return {"stan": fields.get("11"), "rrn": fields.get("37"),
            "received_at": rfc3339(timezone.now())}


def receive_chargeback(fields: dict) -> str:
    """A 0422 from the bank. 00 recorded (or already), 25 no such payment, 05 refused."""
    case = str(fields.get("48", ""))
    reason_code = str(fields.get("25", ""))
    try:
        amount = int(fields.get("4", ""))
    except ValueError:
        return iso.SYSTEM_MALFUNCTION
    if not case.startswith("CB") or len(case) != 12 or reason_code not in REASONS or amount < 1:
        return iso.SYSTEM_MALFUNCTION
    case_id = case[2:]
    if Dispute.objects.filter(case_id=case_id).exists():
        return iso.APPROVED  # the same chargeback again
    record = _authorisation_of(fields["90"])
    if record is None or record.authorisation is None:
        return iso.NO_RECORD
    try:
        with transaction.atomic():
            auth = Authorisation.objects.select_for_update().get(pk=record.authorisation.pk)
            if (auth.state != Authorisation.State.CAPTURED or Dispute.objects.filter(
                    authorisation=auth).exists()
                    or amount > auth.captured_amount - auth.refunded_amount):
                return iso.DO_NOT_HONOUR
            dispute = Dispute(dispute_id=new_id("dp"), case_id=case_id, authorisation=auth,
                              merchant_id=auth.merchant_id, payment_id=auth.payment_id,
                              amount=amount, reason_code=reason_code,
                              network={"chargeback": _trace(fields)})
            _event(dispute, "dispute.created")
            post_chargeback(dispute.dispute_id, auth.operation_id, amount)
    except IntegrityError:
        return iso.APPROVED if Dispute.objects.filter(case_id=case_id).exists() \
            else iso.DO_NOT_HONOUR
    return iso.APPROVED


def receive_outcome(fields: dict) -> str:
    """A 0622 from the bank after a challenge: "WN" the merchant won, "LS" it lost."""
    case = str(fields.get("48", ""))
    outcome, case_id = case[:2], case[2:]
    if outcome not in {"WN", "LS"}:
        return iso.SYSTEM_MALFUNCTION
    status = Dispute.Status.WON if outcome == "WN" else Dispute.Status.LOST
    with transaction.atomic():
        dispute = (Dispute.objects.select_for_update().select_related("authorisation")
                   .filter(case_id=case_id).first())
        if dispute is None:
            return iso.NO_RECORD
        if dispute.status == status:
            return iso.APPROVED  # the same outcome again
        if dispute.status != Dispute.Status.UNDER_REVIEW:
            return iso.DO_NOT_HONOUR
        dispute.status, dispute.closed_at = status, timezone.now()
        dispute.network = {**dispute.network, "outcome": _trace(fields)}
        _event(dispute, "dispute.closed")
        if status == Dispute.Status.WON:
            post_representment(dispute.dispute_id, dispute.authorisation.operation_id,
                               dispute.amount)
    return iso.APPROVED


def parse_response(body) -> tuple[str, str]:
    if not isinstance(body, dict) or set(body) - {"action", "evidence"}:
        raise ApiError(400, "invalid_request", "Send 'action' and, to challenge, 'evidence'.")
    action, evidence = body.get("action"), body.get("evidence") or ""
    if action not in ACTIONS:
        raise ApiError(400, "invalid_field", "'action' must be accept or challenge.", "action")
    if not isinstance(evidence, str) or len(evidence) > EVIDENCE_MAX or (
            action == "challenge" and not evidence.strip()):
        raise ApiError(400, "invalid_field", "A challenge needs 'evidence' of 1 to 1000 "
                       "characters.", "evidence")
    return action, evidence.strip() if action == "challenge" else ""


def _send(message: dict) -> tuple[str, dict]:
    started = time.monotonic()
    try:
        reply = transport.to_switch(message)
        response, downstream = reply["message"], list(reply.get("trace", []))
    except nodes.NetworkError:
        response, downstream = iso.response_to(message, iso.ISSUER_UNAVAILABLE), []
    code = iso.response_code(response)
    fields = message["fields"]
    return code, {"stan": fields["11"], "rrn": fields["37"], "response_code": code,
                  "response_text": iso.RESPONSE_TEXT.get(code, "Unknown"),
                  "trace": [nodes.hop(nodes.ACQUIRER, message, response, started),
                            *downstream]}


class NotOpen(Exception):
    def __init__(self, dispute: Dispute):
        super().__init__(dispute.dispute_id)
        self.dispute = dispute


def respond(dispute_id: str, action: str, evidence: str) -> Dispute:
    """The merchant's answer, sent to the bank (0620). Raises NotOpen once answered."""
    with transaction.atomic():
        dispute = (Dispute.objects.select_for_update().select_related("authorisation")
                   .filter(dispute_id=dispute_id).first())
        if dispute is None:
            raise ApiError(404, "not_found", "No such dispute.", "dispute_id")
        if dispute.status != Dispute.Status.NEEDS_RESPONSE:
            raise NotOpen(dispute)
        original = (OperationRecord.objects.filter(operation_id=dispute.authorisation
                                                   .operation_id)
                    .values_list("network", flat=True).first())
        message = iso.dispute_message(
            mti=iso.DISPUTE_ANSWER, original=iso.original_data(original),
            case=("AC" if action == "accept" else "RP") + dispute.case_id,
            text=evidence or None)
        code, network = _send(message)
        if code != iso.APPROVED:
            raise ApiError(503, "issuer_unavailable", "SecurePay Bank did not take the answer "
                           f"({code} {network['response_text']}). Try again.")
        dispute.network = {**dispute.network, "answer": network}
        if action == "accept":
            dispute.status, dispute.closed_at = Dispute.Status.LOST, timezone.now()
            _event(dispute, "dispute.closed")
        else:
            dispute.status, dispute.evidence = Dispute.Status.UNDER_REVIEW, evidence
            _event(dispute, "dispute.updated")
    return dispute


def events_after(after: int, limit: int) -> tuple[list[dict], bool]:
    rows = list(DisputeEvent.objects.filter(id__gt=after).order_by("id")[:limit + 1])
    return ([{"sequence": e.id, "type": e.type, "created_at": rfc3339(e.created_at),
              "dispute": e.snapshot} for e in rows[:limit]], len(rows) > limit)
