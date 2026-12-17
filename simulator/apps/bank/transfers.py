"""Money between Kopi Bank account holders (docs/v2/BANK.md): transfers and PayNow.

- By account number: the holder looks the account up first and sees its name, then sends.
- By PayNow: to a personal account's registered mobile number or a business's UEN, typed in
  or read from a PayNow QR code (apps/bank/sgqr.py). The bank app's Scan and Pay reads the
  QR; a SecurePay checkout's QR pays that checkout (paynow.py) instead of an account.

Rules, kept close to a real bank's:
- posted at once on both sides, one debit and one credit;
- only within the sender's available balance (posted balance less card holds);
- at most DAILY_LIMIT a day out of an account, transfers and PayNow together;
- never to the same account, and only to an account someone opened (the merchant accounts
  the bank opened by itself before v2 take no transfers).
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import segno
from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.bank import cards, sgqr
from apps.bank.models import BankAccount, BankTransaction
from apps.common.http import ApiError
from apps.common.validation import is_integer

DAILY_LIMIT = 500_000  # S$5,000.00 out of an account a day (a Singapore day)
SINGAPORE = ZoneInfo("Asia/Singapore")
NOTE = re.compile(r"^[^\x00-\x1f<>]{0,60}$")
ACCOUNT_DIGITS = re.compile(r"^\d{9}$")
OUTGOING = (BankTransaction.Kind.TRANSFER_OUT, BankTransaction.Kind.PAYNOW_OUT)


def collecting_uen() -> str:
    """SecurePay's own UEN: a checkout's PayNow QR pays SecurePay for the shop."""
    return settings.PAYNOW_COLLECTING_UEN


def _opened():
    """Accounts someone opened on the bank's site (not the pre-v2 merchant accounts)."""
    return BankAccount.objects.exclude(email__isnull=True)


def normalise_account_number(value) -> str:
    digits = "".join(c for c in str(value or "") if c.isdigit())
    if not ACCOUNT_DIGITS.match(digits):
        raise ApiError(400, "invalid_field", "A Kopi Bank account number has 9 digits.",
                       "account_number")
    return f"{digits[:3]}-{digits[3:8]}-{digits[8]}"


def find_by_number(value) -> BankAccount | None:
    return _opened().filter(account_number=normalise_account_number(value)).first()


def masked_name(name: str) -> str:
    """How PayNow shows a payee before paying: enough to recognise, not the whole name."""
    words = name.split()
    if len(words) <= 1:
        return name
    return " ".join([words[0], *(w[0] + "*" * (len(w) - 1) for w in words[1:])])


def _amount(body: dict) -> int:
    amount = body.get("amount")
    if not is_integer(amount) or not 1 <= amount <= DAILY_LIMIT:
        raise ApiError(400, "invalid_field", "Enter an amount from S$0.01 to S$5,000.",
                       "amount")
    return amount


def _note(body: dict) -> str:
    note = body.get("note") or ""
    if not isinstance(note, str) or not NOTE.match(note.strip()):
        raise ApiError(400, "invalid_field", "The note can be up to 60 characters.", "note")
    return " ".join(note.split())


def sent_today(account: BankAccount) -> int:
    now = timezone.now().astimezone(SINGAPORE)
    start = datetime(now.year, now.month, now.day, tzinfo=SINGAPORE)
    out = (account.transactions.filter(kind__in=OUTGOING, created_at__gte=start)
           .aggregate(total=Sum("amount"))["total"])
    return -(out or 0)


def left_today(account: BankAccount) -> int:
    return max(0, DAILY_LIMIT - sent_today(account))


def _move(sender: BankAccount, payee: BankAccount, amount: int, kinds: tuple[str, str],
          out_words: str, in_words: str) -> BankTransaction:
    """Debit the sender and credit the payee, at once. Locks both, in a fixed order."""
    if payee.pk == sender.pk:
        raise ApiError(400, "same_account", "You can't send money to the same account.")
    with transaction.atomic():
        locked = {a.pk: a for a in BankAccount.objects.select_for_update()
                  .filter(pk__in=[sender.pk, payee.pk]).order_by("pk")}
        sender, payee = locked[sender.pk], locked[payee.pk]
        if amount > cards.available(sender):
            raise ApiError(400, "insufficient_funds", "There isn't enough money in your "
                           "account for this.", "amount")
        if amount > left_today(sender):
            raise ApiError(400, "daily_limit", "This is over what you can send today "
                           "(S$5,000 a day).", "amount")
        now = timezone.now()
        sender.balance -= amount
        payee.balance += amount
        sender.save(update_fields=["balance"])
        payee.save(update_fields=["balance"])
        debit = BankTransaction.objects.create(
            account=sender, kind=kinds[0], reference=cards.new_reference(), amount=-amount,
            balance_after=sender.balance, posted_at=now, description=out_words[:140])
        BankTransaction.objects.create(
            account=payee, kind=kinds[1], reference=cards.new_reference(), amount=amount,
            balance_after=payee.balance, posted_at=now, description=in_words[:140],
            original=debit)
    return debit


def _words(prefix: str, other: str, note: str) -> str:
    return f"{prefix} {other}" + (f": {note}" if note else "")


# ---- by account number ------------------------------------------------------------

def look_up(account: BankAccount, body: dict) -> dict:
    payee = find_by_number(body.get("account_number"))
    if payee is None:
        raise ApiError(404, "account_not_found", "There is no Kopi Bank account with this "
                       "number.", "account_number")
    if payee.pk == account.pk:
        raise ApiError(400, "same_account", "This is your own account.", "account_number")
    return {"object": "payee", "account_number": payee.account_number, "name": payee.name,
            "kind": payee.kind}


def send(account: BankAccount, body: dict) -> BankTransaction:
    payee = find_by_number(body.get("account_number"))
    if payee is None:
        raise ApiError(404, "account_not_found", "There is no Kopi Bank account with this "
                       "number.", "account_number")
    amount, note = _amount(body), _note(body)
    return _move(account, payee, amount,
                 (BankTransaction.Kind.TRANSFER_OUT, BankTransaction.Kind.TRANSFER_IN),
                 _words("Transfer to", payee.name, note),
                 _words("Transfer from", account.name, note))


# ---- PayNow -----------------------------------------------------------------------------

def paynow_of(account: BankAccount) -> dict | None:
    """How others pay this account by PayNow, and the static QR for it. None until a
    personal account registers a mobile number."""
    if account.kind == BankAccount.Kind.BUSINESS and account.registration_number:
        proxy_type, proxy, label = sgqr.UEN, account.registration_number, "UEN"
    elif account.paynow_mobile:
        proxy_type, proxy, label = sgqr.MOBILE, account.paynow_mobile, "Mobile"
    else:
        return None
    shown = proxy if proxy_type == sgqr.UEN else f"+65 {proxy[:4]} {proxy[4:]}"
    payload = sgqr.build(proxy_type, proxy, account.name)
    return {"proxy_type": label.lower(), "proxy": shown, "qr_payload": payload,
            "qr_svg": segno.make(payload, error="m").svg_data_uri(scale=6, border=2)}


def register_mobile(account: BankAccount, body: dict) -> None:
    """A personal account links a mobile number to PayNow; null unlinks it."""
    if account.kind != BankAccount.Kind.PERSONAL:
        raise ApiError(400, "business_account", "A business account receives PayNow by its "
                       "UEN.", "mobile")
    mobile = body.get("mobile")
    if mobile in (None, ""):
        BankAccount.objects.filter(pk=account.pk).update(paynow_mobile=None)
        return
    digits = "".join(c for c in str(mobile) if c.isdigit())
    if len(digits) == 10 and digits.startswith("65"):
        digits = digits[2:]
    if not sgqr.MOBILE_NUMBER.match(digits):
        raise ApiError(400, "invalid_field", "Enter a Singapore mobile number, 8 digits "
                       "starting with 8 or 9.", "mobile")
    if BankAccount.objects.filter(paynow_mobile=digits).exclude(pk=account.pk).exists():
        raise ApiError(409, "mobile_taken", "This number is already registered for PayNow "
                       "with another account.", "mobile")
    BankAccount.objects.filter(pk=account.pk).update(paynow_mobile=digits)


def _payee_for(code: sgqr.PayNowCode) -> BankAccount | None:
    if code.proxy_type == sgqr.MOBILE:
        return _opened().filter(paynow_mobile=code.proxy).first()
    return _opened().filter(kind=BankAccount.Kind.BUSINESS,
                            registration_number=code.proxy).first()


def _parse(payload) -> sgqr.PayNowCode:
    try:
        return sgqr.parse(payload)
    except sgqr.NotPayNow:
        raise ApiError(400, "not_paynow", "This isn't a PayNow QR code.", "payload") from None


def proxy_payload(body: dict) -> str:
    """A typed PayNow mobile number or UEN, as the payload of a static QR."""
    proxy = "".join(str(body.get("proxy") or "").split()).upper().removeprefix("+")
    if proxy.isdigit():
        digits = proxy[2:] if len(proxy) == 10 and proxy.startswith("65") else proxy
        if sgqr.MOBILE_NUMBER.match(digits):
            return sgqr.build(sgqr.MOBILE, digits, "PayNow")
    elif 9 <= len(proxy) <= 10:
        return sgqr.build(sgqr.UEN, proxy, "PayNow")
    raise ApiError(400, "invalid_field", "Enter a mobile number or a UEN.", "proxy")


def scan(account: BankAccount, body: dict, checkout_lookup) -> dict:
    """What a scanned (or typed) PayNow code pays. `checkout_lookup(reference)` finds a
    SecurePay checkout's request for SecurePay's own UEN."""
    payload = body.get("payload") if body.get("payload") else proxy_payload(body)
    code = _parse(payload)
    if code.expires and code.expires < timezone.now().astimezone(SINGAPORE).date():
        raise ApiError(409, "code_expired", "This PayNow QR code has expired.", "payload")
    if code.proxy_type == sgqr.UEN and code.proxy == collecting_uen():
        found = checkout_lookup(code.reference) if code.reference else None
        if found is None:
            raise ApiError(404, "payee_not_found", "This shop's PayNow code isn't open any "
                           "more. Go back to the checkout and try again.", "payload")
        return {"object": "scan", "type": "checkout", "request_id": found}
    payee = _payee_for(code)
    if payee is None:
        raise ApiError(404, "payee_not_found", "No Kopi Bank account receives PayNow at this "
                       "number or UEN.", "payload")
    if payee.pk == account.pk:
        raise ApiError(400, "same_account", "This is your own PayNow code.", "payload")
    return {"object": "scan", "type": "payee", "payload": payload,
            "name": masked_name(payee.name) if payee.kind == BankAccount.Kind.PERSONAL
            else payee.name,
            "proxy_type": "mobile" if code.proxy_type == sgqr.MOBILE else "uen",
            "amount": code.amount, "amount_editable": code.editable,
            "reference": code.reference}


def pay_code(account: BankAccount, body: dict) -> BankTransaction:
    """Pay a PayNow code (not a checkout's) from the signed-in account."""
    code = _parse(body.get("payload"))
    if code.expires and code.expires < timezone.now().astimezone(SINGAPORE).date():
        raise ApiError(409, "code_expired", "This PayNow QR code has expired.", "payload")
    if code.proxy_type == sgqr.UEN and code.proxy == collecting_uen():
        raise ApiError(400, "checkout_code", "Pay a shop's checkout code from Scan and Pay.",
                       "payload")
    payee = _payee_for(code)
    if payee is None:
        raise ApiError(404, "payee_not_found", "No Kopi Bank account receives PayNow at this "
                       "number or UEN.", "payload")
    if code.amount is not None and not code.editable:
        if body.get("amount") not in (None, code.amount):
            raise ApiError(400, "invalid_field", "This QR code is for a set amount.", "amount")
        amount = code.amount
    else:
        amount = _amount(body)
    note = _note(body) or code.reference
    return _move(account, payee, amount,
                 (BankTransaction.Kind.PAYNOW_OUT, BankTransaction.Kind.PAYNOW_IN),
                 _words("PayNow to", payee.name, note),
                 _words("PayNow from", account.name, note))


def find_payee_account(account_number: str) -> BankAccount | None:
    """For the gateway: an opened account by number (verify, payouts)."""
    try:
        return find_by_number(account_number)
    except ApiError:
        return None

