"""Payouts: a merchant operator sends (part of) the available balance to the bank.

v2 Kopi Bank (docs/v2/BANK.md): payouts only go to the Kopi Bank account the merchant added
and the bank confirmed; with none, there is no payout. The ledger moves the money at once,
and the payout is `pending` with that account kept on it. Once that commits, the transfer
goes to Kopi Bank, which credits the account; the payout is then `paid` with the bank's
reference. If the bank does not answer, the worker tries again (`send_pending`) with the
same payout ID, which the bank credits once only.

v2 automatic payouts (apps/ledger/auto_payouts.py) come through `create` too, with
`scheduled_for` set and the amount worked out under the lock. A seller tier with a payout
wait (PAYOUT_WAIT_DAYS) holds back the money of its newest captures from every payout,
automatic or not; business sellers have no wait.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.models import record as audit
from apps.common.errors import ApiError, invalid
from apps.common.ids import new_id
from apps.ledger import posting
from apps.ledger.models import JournalEntry, JournalLine, LedgerAccount, Payout

logger = logging.getLogger(__name__)
RETRY_AFTER = timedelta(seconds=30)


def _dollars(cents: int) -> str:
    return f"S${cents / 100:,.2f}"


def seller_tier(merchant) -> str:
    """The merchant's seller tier: "business", or "personal" for a seller without a UEN.

    `Merchant.seller_tier` follows `Merchant.seller_type` (docs/v2/SIGN-UP.md), and
    PAYOUT_WAIT_DAYS gives each tier its wait.
    """
    return getattr(merchant, "seller_tier", "") or "business"


def wait_days(merchant) -> int:
    waits = settings.GATEWAY_RULES.get("PAYOUT_WAIT_DAYS", {})
    return int(waits.get(seller_tier(merchant), waits.get("business", 0)))


def held_for_wait(available: LedgerAccount, merchant, now=None) -> int:
    """Net money from captures newer than the tier's payout wait: not paid out yet."""
    days = wait_days(merchant)
    if days <= 0:
        return 0
    since = (now or timezone.now()) - timedelta(days=days)
    credited = (JournalLine.objects.filter(account=available,
                                           entry__kind=JournalEntry.Kind.CAPTURE,
                                           entry__occurred_at__gt=since)
                .aggregate(total=Sum("amount"))["total"] or 0)
    return max(-credited, 0)  # credits to a liability are negative


def payable(available: LedgerAccount, merchant, now=None) -> int:
    """What can be paid out now: the available balance less money still in its wait."""
    balance = available.balance()
    return max(min(balance, balance - held_for_wait(available, merchant, now)), 0)


def has_payout_account(merchant) -> bool:
    return bool(merchant.payout_account_verified_at
                and merchant.payout_account_number_encrypted)


def no_payout_account() -> ApiError:
    return ApiError(409, "payout_account_missing", "Add your Kopi Bank account to get "
                    "payouts. Kopi Bank confirms it before any money is sent.")


def create(merchant, amount, *, actor_type: str, actor_id: str, request_id: str = "",
           currency: str = "SGD", livemode: bool = False, scheduled_for=None,
           now=None) -> Payout | None:
    """Pay `amount` cents out of the available balance.

    For an automatic payout (`scheduled_for` set), `amount=None` means everything that can be
    paid out, worked out under the lock; below the minimum, nothing is paid (None).
    """
    minimum = settings.GATEWAY_RULES["PAYOUT_MIN_CENTS"]
    everything = scheduled_for is not None and amount is None
    if not has_payout_account(merchant):
        if everything:
            return None  # an automatic payout waits until the account is added
        raise no_payout_account()
    if not everything:
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise invalid("invalid_field", "amount must be a whole number of cents.",
                          param="amount")
        if amount < minimum:
            raise invalid("amount_too_small", f"The smallest payout is {_dollars(minimum)}.",
                          param="amount")
    with transaction.atomic():
        available = posting.account(LedgerAccount.Kind.MERCHANT_AVAILABLE, merchant, currency,
                                    livemode=livemode)
        # The lock makes balance check + posting one step: concurrent payouts queue here.
        LedgerAccount.objects.select_for_update().get(pk=available.pk)
        can_pay = payable(available, merchant, now)
        if everything:
            if can_pay < minimum:
                return None
            amount = can_pay
        elif amount > can_pay:
            balance = available.balance()
            if can_pay < balance:
                days = wait_days(merchant)
                raise ApiError(422, "insufficient_balance",
                               f"Only {_dollars(can_pay)} can be paid out now. Money from "
                               f"payments in the last {days} days waits {days} days before "
                               "it can be paid out.", param="amount")
            raise ApiError(422, "insufficient_balance",
                           f"Only {_dollars(max(balance, 0))} is available to pay out.",
                           param="amount")
        payout = Payout(public_id=new_id("po"), merchant=merchant, livemode=livemode,
                        amount=amount, currency=currency, requested_by=actor_id,
                        status=Payout.Status.PENDING, scheduled_for=scheduled_for,
                        account_last4=merchant.payout_account_last4,
                        account_number_encrypted=merchant.payout_account_number_encrypted)
        payout.save(force_insert=True)
        entry = posting.post_payout(payout)
        details = {"amount": amount, "currency": currency, "livemode": livemode,
                   "journal_entry": entry.public_id}
        if scheduled_for is not None:
            details |= {"automatic": True, "scheduled_for": scheduled_for.isoformat()}
        audit("payout.requested", actor_type=actor_type, actor_id=actor_id,
              merchant_id=merchant.public_id, target_type="payout",
              target_id=payout.public_id, request_id=request_id, details=details)
        transaction.on_commit(lambda: send(payout))  # after the ledger entry is committed
    return payout


def unavailable() -> ApiError:
    return ApiError(503, "bank_unavailable", "Kopi Bank did not answer. Try again.",
                    retry_after=2)


def _account_number(payout: Payout) -> str:
    """The account the payout goes to. A payout made before v2 kept none: it goes to the
    merchant's confirmed account, or waits until there is one."""
    from apps.common import crypto

    encrypted = payout.account_number_encrypted
    if not encrypted and has_payout_account(payout.merchant):
        encrypted = payout.merchant.payout_account_number_encrypted
        Payout.objects.filter(pk=payout.pk, account_number_encrypted="").update(
            account_number_encrypted=encrypted,
            account_last4=payout.merchant.payout_account_last4)
        payout.account_number_encrypted = encrypted
        payout.account_last4 = payout.merchant.payout_account_last4
    return crypto.decrypt(encrypted) if encrypted else ""


def send(payout: Payout) -> bool:
    """Ask Kopi Bank to credit the payout; True once it is paid. Safe to repeat."""
    from apps.ledger import bank

    if payout.status == Payout.Status.PAID:
        return True
    number = _account_number(payout)
    if not number:
        logger.warning("Payout %s waits for a confirmed Kopi Bank account", payout.public_id)
        return False
    Payout.objects.filter(pk=payout.pk).update(transfer_attempts=payout.transfer_attempts + 1)
    payout.transfer_attempts += 1
    try:
        credit = bank.transfer(payout, number)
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
