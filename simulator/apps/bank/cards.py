"""SecurePay Bank debit cards: the cards of personal accounts (docs/v2/BANK.md, slice 2).

Each personal account has one Visa debit card in the bank's range `4571 30`. The bank never
stores its number or security code: both are derived from the account ID with the bank's
key, so the bank can show them to the signed-in account holder, and a keyed hash finds the
account when a payment arrives.

The issuer node decides a 0100 on a debit card here, in this order:

- no account has that number: 14 (invalid card number);
- expiry not the card's own, or in the past: 54;
- amount over the available balance (posted balance less pending holds): 51;
- otherwise 00, and the amount is held: a `pending` card payment on the statement.

Follow-ups find the hold by the STAN and RRN in DE 90:

- capture (0220) posts the captured amount; the rest of the hold is released;
- cancel (0400) releases the hold (`cancelled`);
- refund (0200) credits the amount back as a posted `card_refund`.
"""
import hashlib
import hmac
import secrets

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.bank.models import BankAccount, BankTransaction
from apps.network import iso
from apps.operations.test_cards import luhn_ok

DEBIT_BIN = "457130"  # SecurePay Bank's personal debit cards
VALID_YEARS = 4
_REF = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def is_debit(pan: str) -> bool:
    return len(pan) == 16 and pan.startswith(DEBIT_BIN)


def _key() -> bytes:
    secret = settings.SIMULATOR_SIGNING_SECRET
    if not secret:
        raise RuntimeError("SIMULATOR_SIGNING_SECRET is not set; the bank cannot make cards.")
    return hashlib.sha256(f"bank-cards|{secret}".encode()).digest()


def _mac(message: str) -> bytes:
    return hmac.new(_key(), message.encode(), hashlib.sha256).digest()


def pan_hash(pan: str) -> str:
    return _mac("pan|" + pan).hex()


def card_number(account_id: str, attempt: int = 0) -> str:
    """The account's card number. `attempt` > 0 only if an earlier number was taken."""
    n = int.from_bytes(_mac(f"number|{account_id}|{attempt}")[:8], "big") % 1_000_000_000
    body = f"{DEBIT_BIN}{n:09d}"
    return next(body + d for d in "0123456789" if luhn_ok(body + d))


def security_code(account_id: str) -> str:
    return f"{int.from_bytes(_mac(f'cvc|{account_id}')[:8], 'big') % 1000:03d}"


def number_of(account: BankAccount) -> str:
    """Re-derive the card number of an account (the stored hash says which attempt)."""
    for attempt in range(5):
        number = card_number(account.account_id, attempt)
        if hmac.compare_digest(pan_hash(number), account.card_pan_hash or ""):
            return number
    raise RuntimeError("The card number of this account cannot be derived.")


def new_reference() -> str:
    return "SPB" + "".join(secrets.choice(_REF) for _ in range(9))


def pending_total(account: BankAccount) -> int:
    held = (account.transactions.filter(status=BankTransaction.Status.PENDING)
            .aggregate(total=Sum("amount"))["total"])
    return -(held or 0)  # holds are negative amounts


def available(account: BankAccount) -> int:
    return account.balance - pending_total(account)


def _expiry_ok(account: BankAccount, yymm: str, today: tuple[int, int]) -> bool:
    if yymm != f"{account.card_expiry_year % 100:02d}{account.card_expiry_month:02d}":
        return False
    return (account.card_expiry_year, account.card_expiry_month) >= today


def _amount(fields: dict) -> int | None:
    try:
        amount = int(fields.get("4", ""))
    except ValueError:
        return None
    return amount if amount > 0 else None


def _shop(fields: dict) -> str:
    """The statement line: the shop's name from DE 43, else its acceptor ID (DE 42)."""
    name = str(fields.get("43", "")).strip()
    return (name or f"Merchant {fields.get('42', '')}".strip())[:140]


def authorise(fields: dict, today: tuple[int, int]) -> str:
    amount = _amount(fields)
    if amount is None:
        return iso.SYSTEM_MALFUNCTION
    with transaction.atomic():
        account = (BankAccount.objects.select_for_update()
                   .filter(card_pan_hash=pan_hash(str(fields["2"])),
                           kind=BankAccount.Kind.PERSONAL).first())
        if account is None:
            return iso.INVALID_CARD_NUMBER
        if not _expiry_ok(account, fields.get("14", ""), today):
            return iso.EXPIRED_CARD
        if amount > available(account):
            return iso.INSUFFICIENT_FUNDS
        BankTransaction.objects.create(
            account=account, kind=BankTransaction.Kind.CARD_PAYMENT,
            status=BankTransaction.Status.PENDING, reference=new_reference(),
            amount=-amount, authorised_amount=amount, description=_shop(fields),
            stan=fields.get("11", ""), rrn=fields.get("37", ""),
            three_ds=str(fields.get("48", "")).startswith("3DS2"))
    return iso.APPROVED


def record_stand_in(fields: dict) -> None:
    """v2 self-healing: the switch approved this payment while the bank was down (0120).

    The bank puts the hold on the account as if it had approved it, even past the available
    balance: the payment went through, so the money is owed (an overdraft, as with a real
    stand-in). Once only, by the 0100's STAN and RRN.
    """
    amount = _amount(fields)
    stan, rrn = fields.get("11", ""), fields.get("37", "")
    if amount is None:
        return
    with transaction.atomic():
        account = (BankAccount.objects.select_for_update()
                   .filter(card_pan_hash=pan_hash(str(fields["2"])),
                           kind=BankAccount.Kind.PERSONAL).first())
        if account is None or BankTransaction.objects.filter(
                kind=BankTransaction.Kind.CARD_PAYMENT, stan=stan, rrn=rrn).exists():
            return
        BankTransaction.objects.create(
            account=account, kind=BankTransaction.Kind.CARD_PAYMENT,
            status=BankTransaction.Status.PENDING, reference=new_reference(),
            amount=-amount, authorised_amount=amount, description=_shop(fields),
            stan=stan, rrn=rrn)


def follow_up(mti: str, fields: dict) -> None:
    """Post, release or refund against a debit card hold. Anything else changes nothing."""
    original = fields.get("90", "")
    stan, rrn = original[4:10], original[10:]
    amount = _amount(fields)
    if amount is None:
        return
    with transaction.atomic():
        hold = (BankTransaction.objects.select_for_update()
                .filter(kind=BankTransaction.Kind.CARD_PAYMENT, stan=stan, rrn=rrn).first())
        if hold is None:
            return
        account = BankAccount.objects.select_for_update().get(pk=hold.account_id)
        now = timezone.now()
        if mti == iso.ADVICE and hold.status == BankTransaction.Status.PENDING:
            captured = min(amount, hold.authorised_amount or amount)
            account.balance -= captured
            hold.amount, hold.status = -captured, BankTransaction.Status.POSTED
            hold.balance_after, hold.posted_at = account.balance, now
        elif mti == iso.REVERSAL and hold.status == BankTransaction.Status.PENDING:
            hold.status = BankTransaction.Status.CANCELLED
        elif mti == iso.FINANCIAL_REQUEST and hold.status == BankTransaction.Status.POSTED:
            own = (fields.get("11", ""), fields.get("37", ""))
            if BankTransaction.objects.filter(kind=BankTransaction.Kind.CARD_REFUND,
                                              stan=own[0], rrn=own[1]).exists():
                return  # the same refund message again
            account.balance += amount
            BankTransaction.objects.create(
                account=account, kind=BankTransaction.Kind.CARD_REFUND,
                status=BankTransaction.Status.POSTED, reference=new_reference(),
                amount=amount, balance_after=account.balance, posted_at=now,
                description=f"Refund: {hold.description}"[:140], stan=own[0], rrn=own[1],
                original=hold)
        else:
            return
        hold.save(update_fields=["amount", "status", "balance_after", "posted_at"])
        account.save(update_fields=["balance"])
