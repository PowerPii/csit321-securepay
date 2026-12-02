"""Disputes at SecurePay Bank: the cardholder's side of a chargeback (docs/v2/CHARGEBACKS.md).

    holder --"Dispute" on a posted card payment--> bank: money back now (dispute credit)
        bank --0422 chargeback--> switch --> acquirer: the shop's dispute (needs_response)
    shop accepts:    acquirer --0620 "AC"--> bank: resolved for the holder
    shop challenges: acquirer --0620 "RP" + evidence--> bank: the holder reads the answer
        holder "The shop is right" --0622 "WN"--> acquirer: the credit is taken back
        holder "Keep my dispute"   --0622 "LS"--> acquirer: the holder keeps the money

Rules, as a real issuer would apply them (scaled for the sandbox):
- only a posted card payment, once, within DISPUTE_WINDOW_DAYS of being posted;
- the amount is what was paid less what the shop already refunded;
- liability shift: a payment approved with the bank's own 3-D Secure code cannot be disputed
  as fraud, because the holder proved it was them. Other reasons still can.
"""
import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.bank import cards
from apps.bank.models import BankAccount, BankDispute, BankTransaction
from apps.common.http import ApiError, rfc3339
from apps.network import iso, nodes, transport

DISPUTE_WINDOW_DAYS = 120
DETAILS_MAX = 500
DECISIONS = {"shop_is_right", "keep_dispute"}
_CASE = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def to_dict(d: BankDispute) -> dict:
    return {"object": "bank_dispute", "case_id": d.case_id, "reference": d.payment.reference,
            "shop": d.payment.description, "reason": d.reason, "details": d.details,
            "amount": d.amount, "currency": "SGD", "status": d.status,
            "shop_answer": d.shop_answer or None, "created_at": rfc3339(d.created_at),
            "closed_at": rfc3339(d.closed_at)}


def refunded(payment: BankTransaction) -> int:
    return (payment.followers.filter(kind=BankTransaction.Kind.CARD_REFUND)
            .aggregate(t=Sum("amount"))["t"] or 0)


def can_dispute(payment: BankTransaction, now=None) -> bool:
    now = now or timezone.now()
    return (payment.kind == BankTransaction.Kind.CARD_PAYMENT
            and payment.status == BankTransaction.Status.POSTED
            and not BankDispute.objects.filter(payment=payment).exists()
            and payment.posted_at is not None
            and payment.posted_at >= now - timedelta(days=DISPUTE_WINDOW_DAYS)
            and -payment.amount - refunded(payment) > 0)


def _send(message: dict) -> str:
    try:
        return iso.response_code(transport.to_switch(message)["message"])
    except nodes.NetworkError:
        return iso.ISSUER_UNAVAILABLE


def _original(payment: BankTransaction) -> str:
    return iso.original_data({"stan": payment.stan, "rrn": payment.rrn})


def open_dispute(account: BankAccount, body: dict) -> BankDispute:
    reference, reason = body.get("reference"), body.get("reason")
    details = body.get("details") or ""
    if reason not in BankDispute.Reason.values:
        raise ApiError(400, "invalid_field", "Choose why you are disputing the payment.",
                       "reason")
    if not isinstance(details, str) or len(details) > DETAILS_MAX:
        raise ApiError(400, "invalid_field", "Tell us in at most 500 characters.", "details")
    payment = (account.transactions.filter(kind=BankTransaction.Kind.CARD_PAYMENT,
                                           reference=str(reference)[:16]).first()
               if isinstance(reference, str) else None)
    if payment is None:
        raise ApiError(404, "not_found", "There is no card payment with that reference.",
                       "reference")
    if payment.status != BankTransaction.Status.POSTED:
        raise ApiError(400, "not_posted", "Only a posted payment can be disputed. A payment "
                       "on hold is not taken yet: the shop can still cancel it.", "reference")
    if BankDispute.objects.filter(payment=payment).exists():
        raise ApiError(409, "already_disputed", "You already disputed this payment.",
                       "reference")
    if payment.posted_at < timezone.now() - timedelta(days=DISPUTE_WINDOW_DAYS):
        raise ApiError(400, "too_late", f"Payments can be disputed for {DISPUTE_WINDOW_DAYS} "
                       "days after they are posted.", "reference")
    if reason == BankDispute.Reason.FRAUDULENT and payment.three_ds:
        raise ApiError(400, "approved_with_code", "This payment was approved with the code "
                       "we sent to your SecurePay Bank app, so we can't dispute it as fraud. "
                       "If something else went wrong, choose another reason.", "reason")
    amount = -payment.amount - refunded(payment)
    if amount <= 0:
        raise ApiError(400, "already_refunded", "The shop already refunded this payment.",
                       "reference")
    case_id = "".join(secrets.choice(_CASE) for _ in range(10))
    with transaction.atomic():
        account = BankAccount.objects.select_for_update().get(pk=account.pk)
        dispute = BankDispute.objects.create(case_id=case_id, account=account, payment=payment,
                                             reason=reason, details=details.strip(),
                                             amount=amount)
        account.balance += amount
        account.save(update_fields=["balance"])
        BankTransaction.objects.create(
            account=account, kind=BankTransaction.Kind.DISPUTE_CREDIT, original=payment,
            reference=cards.new_reference(), amount=amount, balance_after=account.balance,
            posted_at=timezone.now(), description=f"Dispute credit: {payment.description}"[:140])
        code = _send(iso.dispute_message(
            mti=iso.CHARGEBACK, original=_original(payment), case="CB" + case_id,
            amount=amount, reason_code=iso.REASON_CODES[reason]))
        if code == iso.NO_RECORD:
            raise ApiError(400, "cannot_dispute", "The shop's bank has no record of this "
                           "payment, so it can't be disputed here.", "reference")
        if code != iso.APPROVED:
            raise ApiError(503, "try_again", "We couldn't reach the shop's bank. Try again in "
                           "a minute.")
    return dispute


def receive_answer(fields: dict) -> str:
    """The issuer's side of a 0620: the shop accepted ("AC") or challenged ("RP")."""
    case = str(fields.get("48", ""))
    kind, case_id = case[:2], case[2:]
    if kind not in {"AC", "RP"}:
        return iso.SYSTEM_MALFUNCTION
    with transaction.atomic():
        dispute = BankDispute.objects.select_for_update().filter(case_id=case_id).first()
        if dispute is None:
            return iso.NO_RECORD
        wanted = (BankDispute.Status.RESOLVED_FOR_YOU if kind == "AC"
                  else BankDispute.Status.SHOP_ANSWERED)
        if dispute.status == wanted:
            return iso.APPROVED  # the same answer again
        if dispute.status != BankDispute.Status.OPEN:
            return iso.DO_NOT_HONOUR
        dispute.status = wanted
        if kind == "AC":
            dispute.closed_at = timezone.now()
        else:
            dispute.shop_answer = str(fields.get("72", ""))[:1000]
        dispute.save(update_fields=["status", "closed_at", "shop_answer"])
    return iso.APPROVED


def decide(account: BankAccount, case_id: str, body: dict) -> BankDispute:
    """The holder read the shop's answer: "shop_is_right" gives the money back to the shop."""
    decision = body.get("decision")
    if decision not in DECISIONS:
        raise ApiError(400, "invalid_field", "Choose shop_is_right or keep_dispute.",
                       "decision")
    with transaction.atomic():
        account = BankAccount.objects.select_for_update().get(pk=account.pk)
        dispute = (BankDispute.objects.select_for_update().select_related("payment")
                   .filter(account=account, case_id=str(case_id)[:10]).first())
        if dispute is None:
            raise ApiError(404, "not_found", "No such dispute.", "case_id")
        if dispute.status != BankDispute.Status.SHOP_ANSWERED:
            raise ApiError(409, "not_waiting", "This dispute is not waiting for you.",
                           "case_id")
        shop_wins = decision == "shop_is_right"
        code = _send(iso.dispute_message(
            mti=iso.DISPUTE_OUTCOME, original=_original(dispute.payment),
            case=("WN" if shop_wins else "LS") + dispute.case_id))
        if code != iso.APPROVED:
            raise ApiError(503, "try_again", "We couldn't reach the shop's bank. Try again in "
                           "a minute.")
        now = timezone.now()
        if shop_wins:
            account.balance -= dispute.amount
            account.save(update_fields=["balance"])
            BankTransaction.objects.create(
                account=account, kind=BankTransaction.Kind.DISPUTE_REVERSAL,
                original=dispute.payment, reference=cards.new_reference(),
                amount=-dispute.amount, balance_after=account.balance, posted_at=now,
                description=f"Dispute closed for the shop: {dispute.payment.description}"[:140])
        dispute.status = (BankDispute.Status.RESOLVED_FOR_SHOP if shop_wins
                          else BankDispute.Status.RESOLVED_FOR_YOU)
        dispute.closed_at = now
        dispute.save(update_fields=["status", "closed_at"])
    return dispute


def for_account(account: BankAccount) -> list[dict]:
    return [to_dict(d) for d in account.disputes.select_related("payment")[:20]]
