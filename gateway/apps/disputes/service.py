"""Chargebacks, the gateway's side (docs/v2/CHARGEBACKS.md).

    acquirer feed --dispute.created--> apply(): Dispute needs_response, ledger: the amount
                                       and the fee leave the merchant's available balance;
                                       webhook dispute.created
    merchant accepts / challenges --> respond(): the acquirer tells the bank (0620)
    acquirer feed --dispute.closed--> apply(): won (the amount comes back) or lost;
                                       webhook dispute.closed

`apply` is the only place a dispute changes, and it only moves forward
(needs_response -> under_review -> won | lost), so the feed and a respond reply can arrive
in any order, or twice, and the books still move once.
"""
import logging
import time
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record as audit
from apps.common.errors import ApiError, invalid
from apps.common.timefmt import rfc3339
from apps.disputes import acquirer
from apps.disputes.models import Dispute, DisputeFeed
from apps.events.models import EventType
from apps.events.outbox import record_payment_event
from apps.ledger import posting
from apps.payments.models import Payment

logger = logging.getLogger(__name__)
Status = Dispute.Status
RANK = {Status.NEEDS_RESPONSE: 0, Status.UNDER_REVIEW: 1, Status.WON: 2, Status.LOST: 2}
EVIDENCE_MIN, EVIDENCE_MAX = 20, 1000
_last_sync = 0.0


def to_dict(d: Dispute) -> dict:
    return {
        "id": d.public_id, "object": "dispute", "livemode": d.livemode,
        "payment_id": d.payment.public_id, "payment_reference": d.payment.reference,
        "amount": d.amount, "currency": d.currency, "fee": d.fee, "reason": d.reason,
        "status": d.status, "evidence": d.evidence or None,
        "respond_by": rfc3339(d.respond_by), "created_at": rfc3339(d.created_at),
        "updated_at": rfc3339(d.updated_at), "closed_at": rfc3339(d.closed_at),
    }


def _time(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _event(d: Dispute, payment: Payment, event_type: EventType) -> None:
    record_payment_event(payment, event_type, snapshot=to_dict(d))


def apply(snapshot: dict) -> Dispute | None:
    """Bring our dispute up to the acquirer's snapshot. None if the payment is not ours."""
    status = snapshot.get("status")
    if status not in RANK or not isinstance(snapshot.get("amount"), int):
        logger.warning("Dispute snapshot not understood: %s", snapshot.get("dispute_id"))
        return None
    with transaction.atomic():
        payment = (Payment.objects.select_for_update(of=("self",)).select_related("merchant")
                   .filter(public_id=snapshot.get("payment_id")).first())
        if payment is None or payment.merchant.public_id != snapshot.get("merchant_id"):
            logger.warning("Dispute %s is for a payment we do not have",
                           snapshot.get("dispute_id"))
            return None
        dispute = (Dispute.objects.select_for_update()
                   .filter(public_id=snapshot["dispute_id"]).first())
        created = dispute is None
        if created:
            now = timezone.now()
            reason = snapshot.get("reason")
            dispute = Dispute(
                public_id=snapshot["dispute_id"], payment=payment, merchant=payment.merchant,
                livemode=payment.livemode, amount=snapshot["amount"],
                fee=settings.GATEWAY_RULES["DISPUTE_FEE_CENTS"],
                reason=reason if reason in Dispute.Reason.values else Dispute.Reason.OTHER,
                reason_code=str(snapshot.get("reason_code", ""))[:4],
                bank_case_id=str(snapshot.get("case_id", ""))[:16],
                created_at=_time(snapshot.get("created_at")) or now,
                respond_by=now + timedelta(
                    days=settings.GATEWAY_RULES["DISPUTE_RESPONSE_DAYS"]))
            dispute.save(force_insert=True)
            entry = posting.post_dispute(dispute)
            _event(dispute, payment, EventType.DISPUTE_CREATED)
            audit("dispute.created", actor_type="system", actor_id="acquirer",
                  merchant_id=payment.merchant.public_id, target_type="dispute",
                  target_id=dispute.public_id,
                  details={"payment_id": payment.public_id, "amount": dispute.amount,
                           "fee": dispute.fee, "reason": dispute.reason,
                           "journal_entry": entry.public_id})
        if RANK[status] <= RANK[dispute.status]:
            return dispute  # nothing new (or an older snapshot)
        dispute.status = status
        if status == Status.UNDER_REVIEW:
            dispute.evidence = str(snapshot.get("evidence") or dispute.evidence)[:EVIDENCE_MAX]
            dispute.save()
            _event(dispute, payment, EventType.DISPUTE_UPDATED)
            return dispute
        dispute.closed_at = _time(snapshot.get("closed_at")) or timezone.now()
        if snapshot.get("evidence") and not dispute.evidence:
            dispute.evidence = str(snapshot["evidence"])[:EVIDENCE_MAX]
        dispute.save()
        if status == Status.WON:
            posting.post_dispute_won(dispute)
        _event(dispute, payment, EventType.DISPUTE_CLOSED)
        audit(f"dispute.{status}", actor_type="system", actor_id="acquirer",
              merchant_id=payment.merchant.public_id, target_type="dispute",
              target_id=dispute.public_id, details={"amount": dispute.amount})
    return dispute


def validate(action, evidence) -> str:
    if action not in {"accept", "challenge"}:
        raise invalid("invalid_field", "'action' must be accept or challenge.", param="action")
    if action == "accept":
        return ""
    if (not isinstance(evidence, str)
            or not EVIDENCE_MIN <= len(evidence.strip()) <= EVIDENCE_MAX
            or any(ord(c) < 32 and c not in "\n\t" for c in evidence)):
        raise invalid("invalid_field", f"Explain why the payment was right in "
                      f"{EVIDENCE_MIN} to {EVIDENCE_MAX} characters (for example, the "
                      "delivery date and who signed for it).", param="evidence")
    return evidence.strip()


def respond(dispute: Dispute, action: str, evidence: str = "", *, actor_type: str,
            actor_id: str, request_id: str = "") -> Dispute:
    """Accept or challenge, through the acquirer to the cardholder's bank."""
    evidence = validate(action, evidence)
    if dispute.status != Status.NEEDS_RESPONSE:
        raise ApiError(409, "dispute_not_open", "This dispute was already answered.")
    try:
        snapshot = acquirer.respond(dispute.public_id, action, evidence)
    except acquirer.AcquirerUnavailable:
        raise ApiError(503, "acquirer_unavailable", "The card network did not take the "
                       "answer. Try again in a minute.", retry_after=30) from None
    updated = apply(snapshot) or dispute
    Dispute.objects.filter(pk=updated.pk, responded_by="").update(responded_by=actor_id)
    updated.refresh_from_db()
    audit(f"dispute.{'accepted' if action == 'accept' else 'challenged'}",
          actor_type=actor_type, actor_id=actor_id, merchant_id=dispute.merchant.public_id,
          target_type="dispute", target_id=dispute.public_id, request_id=request_id,
          details={"status": updated.status, "evidence_chars": len(evidence)})
    return updated


def sync(pages: int = 5) -> int:
    """Read the acquirer's feed from where we got to and apply it. How many events."""
    feed, _ = DisputeFeed.objects.get_or_create(name="acquirer")
    done = 0
    for _ in range(pages):
        try:
            page = acquirer.events(feed.last_sequence)
        except acquirer.AcquirerUnavailable:
            break
        for event in page["data"]:
            sequence = event.get("sequence")
            if not isinstance(sequence, int) or sequence <= feed.last_sequence:
                continue
            if isinstance(event.get("dispute"), dict):
                apply(event["dispute"])
            feed.last_sequence = sequence
            done += 1
        feed.synced_at = timezone.now()
        feed.save(update_fields=["last_sequence", "synced_at"])
        if not page.get("has_more"):
            break
    return done


def accept_overdue(now=None) -> int:
    """Disputes nobody answered by respond_by are accepted for the merchant (as networks do)."""
    now = now or timezone.now()
    done = 0
    for dispute in (Dispute.objects.select_related("merchant", "payment")
                    .filter(status=Status.NEEDS_RESPONSE, respond_by__lte=now)[:20]):
        try:
            respond(dispute, "accept", actor_type="system", actor_id="system")
            done += 1
        except ApiError as exc:
            logger.warning("Overdue dispute %s not accepted yet: %s", dispute.public_id,
                           exc.code)
    return done


def run_due() -> None:
    """The worker's job, at most every DISPUTE_SYNC_SECONDS."""
    global _last_sync
    now = time.monotonic()
    if now - _last_sync < settings.GATEWAY_RULES["DISPUTE_SYNC_SECONDS"]:
        return
    _last_sync = now
    sync()
    accept_overdue()
