"""Payouts: a merchant operator sends (part of) the available balance to the bank.

v2 bank sandbox (docs/v2/BANK.md): the ledger moves the money at once, and the payout is
`pending`. Once that commits, the transfer goes to Kopi Bank, which credits the
merchant's business account; the payout is then `paid` with the bank's reference. If the
bank does not answer, the worker tries again (`send_pending`) with the same payout ID, which
the bank credits once only.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record as audit
from apps.common.errors import ApiError, invalid
from apps.common.ids import new_id
from apps.ledger import posting
from apps.ledger.models import LedgerAccount, Payout
from apps.merchants import tiers

logger = logging.getLogger(__name__)
RETRY_AFTER = timedelta(seconds=30)


def _dollars(cents: int) -> str:
    return f"S${cents / 100:,.2f}"


def create(merchant, amount, *, actor_type: str, actor_id: str, request_id: str = "",
           currency: str = "SGD", livemode: bool = False) -> Payout:
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise invalid("invalid_field", "amount must be a whole number of cents.", param="amount")
    minimum = settings.GATEWAY_RULES["PAYOUT_MIN_CENTS"]
    if amount < minimum:
        raise invalid("amount_too_small", f"The smallest payout is {_dollars(minimum)}.",
                      param="amount")
    with transaction.atomic():
        available = posting.account(LedgerAccount.Kind.MERCHANT_AVAILABLE, merchant, currency,
                                    livemode=livemode)
        # The lock makes balance check + posting one step: concurrent payouts queue here.
        LedgerAccount.objects.select_for_update().get(pk=available.pk)
        balance = available.balance()
        # v2 personal sellers: money from recent payments waits before it can be paid out.
        held = tiers.held_for_payout(merchant, currency=currency, livemode=livemode)
        if amount > balance - held:
            raise ApiError(422, "insufficient_balance",
                           f"Only {_dollars(max(balance - held, 0))} is available to pay out."
                           + (f" {_dollars(min(held, max(balance, 0)))} from payments in the "
                              f"last {tiers.payout_wait_days()} days is still waiting."
                              if held > 0 else ""),
                           param="amount")
        payout = Payout(public_id=new_id("po"), merchant=merchant, livemode=livemode,
                        amount=amount, currency=currency, requested_by=actor_id,
                        status=Payout.Status.PENDING)
        payout.save(force_insert=True)
        entry = posting.post_payout(payout)
        audit("payout.requested", actor_type=actor_type, actor_id=actor_id,
              merchant_id=merchant.public_id, target_type="payout",
              target_id=payout.public_id, request_id=request_id,
              details={"amount": amount, "currency": currency, "livemode": livemode,
                       "journal_entry": entry.public_id})
        transaction.on_commit(lambda: send(payout))  # after the ledger entry is committed
    return payout


def unavailable() -> ApiError:
    return ApiError(503, "bank_unavailable", "Kopi Bank did not answer. Try again.",
                    retry_after=2)


def send(payout: Payout) -> bool:
    """Ask Kopi Bank to credit the payout; True once it is paid. Safe to repeat."""
    from apps.ledger import bank

    if payout.status == Payout.Status.PAID:
        return True
    Payout.objects.filter(pk=payout.pk).update(transfer_attempts=payout.transfer_attempts + 1)
    payout.transfer_attempts += 1
    try:
        credit = bank.transfer(payout)
    except bank.BankUnavailable:
        logger.warning("Payout %s not credited yet; the worker will try again",
                       payout.public_id)
        return False
    with transaction.atomic():
        locked = Payout.objects.select_for_update().get(pk=payout.pk)
        if locked.status != Payout.Status.PAID:
            locked.status, locked.paid_at = Payout.Status.PAID, timezone.now()
            locked.bank_reference = credit["reference"]
            locked.save(update_fields=["status", "paid_at", "bank_reference"])
            audit("payout.paid", actor_type="system", actor_id="bank",
                  merchant_id=locked.merchant.public_id, target_type="payout",
                  target_id=locked.public_id,
                  details={"amount": locked.amount, "bank_reference": locked.bank_reference,
                           "account": credit.get("account_number")})
    payout.status, payout.paid_at = locked.status, locked.paid_at
    payout.bank_reference = locked.bank_reference
    return True


def send_pending(now=None) -> int:
    """The worker's job: try again for payouts the bank has not credited. How many paid."""
    now = now or timezone.now()
    due = (Payout.objects.select_related("merchant")
           .filter(status=Payout.Status.PENDING, created_at__lte=now - RETRY_AFTER)
           .order_by("created_at")[:50])
    return sum(1 for payout in due if send(payout))


def to_dict(payout: Payout) -> dict:
    from apps.common.timefmt import rfc3339

    return {"id": payout.public_id, "object": "payout", "livemode": payout.livemode,
            "amount": payout.amount,
            "currency": payout.currency, "status": payout.status,
            "bank_reference": payout.bank_reference or None,
            "arrived_at": rfc3339(payout.paid_at),
            "merchant_id": payout.merchant.public_id, "created_at": rfc3339(payout.created_at)}
