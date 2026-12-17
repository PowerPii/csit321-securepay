"""Kopi Bank online banking (docs/v2/BANK.md).

Anyone opens an account on the bank's own site (bank.<domain>): a personal account, which
opens with a S$1,000 deposit, or a business account for a registered business (its UEN),
which opens empty. Each has a Visa debit card (apps/bank/cards.py). Signing in shows the
balance, what is held for authorised payments, the statement, and the inbox of text
messages the bank sent to the account holder (3-D Secure codes). Transfers and PayNow are
in transfers.py.

Security, kept close to the gateway's own sign-in:
- passwords hashed with Argon2 and checked by Django's validators (12+ characters);
- five wrong passwords lock the account for 15 minutes;
- the browser holds a random session token in an HttpOnly, Secure, SameSite=Strict cookie;
  the bank keeps only its SHA-256 hash, and a session ends after 30 minutes idle;
- showing the full card number asks for the password again;
- at most five new accounts an hour from one IP address (kept only as a keyed hash).
"""
import functools
import hashlib
import hmac
import ipaddress
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.bank import cards, transfers
from apps.bank import disputes as bank_disputes
from apps.bank.models import BankAccount, BankSession, BankTransaction
from apps.bank.service import BANK, _account_number, transaction_to_dict
from apps.common.http import ApiError, rfc3339
from apps.common.ids import new_id
from apps.common.validation import is_integer
from apps.threeds import service as threeds

OPENING_DEPOSIT = 100_000  # S$1,000.00, personal accounts
TOP_UP_MAX = 100_000  # one cash deposit, S$1,000.00
BALANCE_CAP = 1_000_000  # S$10,000.00: cash deposits stop here
MAX_FAILED_LOGINS = 5
LOCK_FOR = timedelta(minutes=15)
SESSION_IDLE = timedelta(minutes=30)
SIGNUPS_PER_HOUR = 5
COOKIE = "spb_session"
NAME = re.compile(r"^[^\x00-\x1f<>]{1,80}$")
# A Singapore UEN: business (8 digits + letter), local company (9 digits + letter) or other
# entity (T/S/R, year, entity type, 4 digits, letter). The same check as the gateway's.
UEN = re.compile(r"^(\d{8}[A-Z]|\d{9}[A-Z]|[TSR]\d{2}[A-Z]{2}\d{4}[A-Z])$")
KINDS = {BankAccount.Kind.PERSONAL.value, BankAccount.Kind.BUSINESS.value}


@functools.cache
def _dummy_hash() -> str:
    """Checked for an unknown email, so it takes as long as a wrong password."""
    return make_password(secrets.token_urlsafe(16))


def client_ip(request) -> str | None:
    hops = settings.TRUSTED_PROXY_HOPS
    candidate = request.META.get("REMOTE_ADDR")
    if hops > 0:
        chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
                 if p.strip()]
        if len(chain) >= hops:
            candidate = chain[-hops]
    try:
        return str(ipaddress.ip_address(candidate)) if candidate else None
    except ValueError:
        return None


def _ip_hash(request) -> str:
    key = hashlib.sha256(f"bank-ip|{settings.SIMULATOR_SIGNING_SECRET}".encode()).digest()
    return hmac.new(key, (client_ip(request) or "unknown").encode(), hashlib.sha256).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _field(body: dict, name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, "missing_field", f"'{name}' is required.", name)
    return value


def _email(body: dict) -> str:
    email = _field(body, "email").strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        raise ApiError(400, "invalid_field", "Enter a valid email address.", "email") from None
    return email


# ---- accounts and sessions ----------------------------------------------------------

def registration_number(value) -> str:
    uen = "".join(str(value or "").split()).upper()
    if not UEN.match(uen):
        raise ApiError(400, "invalid_field", "Enter the business's UEN, for example "
                       "201912345K.", "registration_number")
    return uen


def sign_up(body: dict, request) -> tuple[BankAccount, str]:
    """A new personal or business account with its card, and a session token."""
    kind = body.get("kind", BankAccount.Kind.PERSONAL.value)
    if kind not in KINDS:
        raise ApiError(400, "invalid_field", "Choose a personal or a business account.",
                       "kind")
    business = kind == BankAccount.Kind.BUSINESS
    name = _field(body, "name").strip()
    if not NAME.match(name):
        raise ApiError(400, "invalid_field", "The name must be 1 to 80 characters.", "name")
    uen = registration_number(body.get("registration_number")) if business else None
    email = _email(body)
    password = _field(body, "password")
    try:
        validate_password(password)
    except ValidationError as exc:
        raise ApiError(400, "weak_password", " ".join(exc.messages), "password") from None
    birth_date = None
    if not business and body.get("birth_date") not in (None, ""):  # v2 ZK age proofs (docs/v2/ZK-AGE.md)
        from apps.bank.age import parse_birth_date

        birth_date = parse_birth_date(body["birth_date"])
    ip_hash = _ip_hash(request)
    recent = BankAccount.objects.filter(opened_from=ip_hash,
                                        created_at__gte=timezone.now() - timedelta(hours=1))
    if recent.count() >= SIGNUPS_PER_HOUR:
        raise ApiError(429, "too_many_accounts",
                       "Too many new accounts from here. Try again in an hour.")
    if BankAccount.objects.filter(email=email).exists():
        raise ApiError(409, "email_taken", "An account with this email already exists. "
                       "Sign in instead.", "email")
    if uen and BankAccount.objects.filter(registration_number=uen).exists():
        raise ApiError(409, "registration_taken", "This business already has a Kopi Bank "
                       "account.", "registration_number")
    opening = 0 if business else OPENING_DEPOSIT
    today = timezone.now().date()
    password_hash = make_password(password)
    for _ in range(5):
        account_id = new_id("acct")
        try:
            with transaction.atomic():
                number = next(n for n in (cards.card_number(account_id, a) for a in range(5))
                              if not BankAccount.objects.filter(
                                  card_pan_hash=cards.pan_hash(n)).exists())
                account = BankAccount.objects.create(
                    account_id=account_id, kind=kind, name=name,
                    account_number=_account_number(), email=email,
                    password_hash=password_hash, card_pan_hash=cards.pan_hash(number),
                    card_last4=number[-4:], card_expiry_month=today.month,
                    card_expiry_year=today.year + cards.VALID_YEARS, opened_from=ip_hash,
                    balance=opening, birth_date=birth_date, registration_number=uen)
                if opening:
                    BankTransaction.objects.create(
                        account=account, kind=BankTransaction.Kind.DEPOSIT,
                        reference=cards.new_reference(), amount=opening,
                        balance_after=opening, posted_at=timezone.now(),
                        description="Welcome credit")
            return account, _start_session(account)
        except IntegrityError:
            if BankAccount.objects.filter(email=email).exists():
                raise ApiError(409, "email_taken", "An account with this email already "
                               "exists. Sign in instead.", "email") from None
            if uen and BankAccount.objects.filter(registration_number=uen).exists():
                raise ApiError(409, "registration_taken", "This business already has a "
                               "Kopi Bank account.", "registration_number") from None
    raise ApiError(503, "service_unavailable", "Could not open the account; try again.")


def _start_session(account: BankAccount) -> str:
    token = secrets.token_urlsafe(32)
    BankSession.objects.filter(expires_at__lte=timezone.now()).delete()
    BankSession.objects.create(token_hash=_token_hash(token), account=account,
                               expires_at=timezone.now() + SESSION_IDLE)
    return token


def _check_password(account: BankAccount, password: str) -> None:
    """Raise unless the password is right; count wrong ones and lock after five."""
    now = timezone.now()
    if account.locked_until and account.locked_until > now:
        raise ApiError(423, "account_locked", "Too many wrong passwords. Try again in "
                       "15 minutes.")
    if check_password(password, account.password_hash):
        if account.failed_logins:
            account.failed_logins, account.locked_until = 0, None
            account.save(update_fields=["failed_logins", "locked_until"])
        return
    account.failed_logins += 1
    if account.failed_logins >= MAX_FAILED_LOGINS:
        account.failed_logins, account.locked_until = 0, now + LOCK_FOR
    account.save(update_fields=["failed_logins", "locked_until"])
    raise ApiError(401, "wrong_password", "The email or password is not right.")


def sign_in(body: dict) -> tuple[BankAccount, str]:
    email, password = _email(body), _field(body, "password")
    account = BankAccount.objects.filter(email=email).first()
    if account is None:
        check_password(password, _dummy_hash())
        raise ApiError(401, "wrong_password", "The email or password is not right.")
    _check_password(account, password)
    return account, _start_session(account)


def session_account(request) -> BankAccount:
    """The signed-in account; refreshes the idle timer. 401 without a live session."""
    token = request.COOKIES.get(COOKIE, "")
    now = timezone.now()
    session = (BankSession.objects.select_related("account")
               .filter(token_hash=_token_hash(token), expires_at__gt=now).first()
               if token else None)
    if session is None:
        raise ApiError(401, "not_signed_in", "Please sign in.")
    session.expires_at = now + SESSION_IDLE
    session.save(update_fields=["expires_at"])
    return session.account


def sign_out(request) -> None:
    token = request.COOKIES.get(COOKIE, "")
    if token:
        BankSession.objects.filter(token_hash=_token_hash(token)).delete()


# ---- what the signed-in shopper sees -----------------------------------------------

def card_to_dict(account: BankAccount, reveal: bool = False) -> dict:
    data = {"brand": "visa", "type": "debit", "last4": account.card_last4,
            "expiry_month": account.card_expiry_month, "expiry_year": account.card_expiry_year}
    if reveal:
        data["number"] = cards.number_of(account)
        data["cvc"] = cards.security_code(account.account_id)
    return data


def overview(account: BankAccount) -> dict:
    pending = cards.pending_total(account)
    return {
        "object": "bank_account", "bank": BANK, "kind": account.kind,
        "account_id": account.account_id, "name": account.name, "email": account.email,
        "account_number": account.account_number, "currency": "SGD",
        "registration_number": account.registration_number,
        # PayNow: how others pay this account, and its QR to show them (transfers.py)
        "paynow": transfers.paynow_of(account),
        "transfer_limit": {"daily": transfers.DAILY_LIMIT,
                           "left_today": transfers.left_today(account)},
        "balance": account.balance, "pending": pending, "available": account.balance - pending,
        "card": card_to_dict(account), "created_at": rfc3339(account.created_at),
        # v2 ZK age proofs: whether the bank has a birth date (never the date itself here)
        "birth_date_on_file": account.birth_date is not None,
        # slice 3: the bank's 3-D Secure texts, as the app's phone inbox
        "messages": threeds.inbox(account.account_id),
        # v2 chargebacks: the account's disputes, and which card payments can be disputed
        "disputes": bank_disputes.for_account(account),
        "transactions": [{**transaction_to_dict(t), "status": t.status,
                          "posted_at": rfc3339(t.posted_at),
                          "approved_with_code": t.three_ds,
                          "disputable": bank_disputes.can_dispute(t)}
                         for t in account.transactions.all()[:100]],
    }


def reveal_card(account: BankAccount, body: dict) -> dict:
    _check_password(account, _field(body, "password"))
    return card_to_dict(account, reveal=True)


def top_up(account: BankAccount, body: dict) -> BankTransaction:
    amount = body.get("amount")
    if not is_integer(amount) or not 100 <= amount <= TOP_UP_MAX:
        raise ApiError(400, "invalid_field", "Deposit S$1 to S$1,000 at a time.", "amount")
    with transaction.atomic():
        account = BankAccount.objects.select_for_update().get(pk=account.pk)
        if account.balance + amount > BALANCE_CAP:
            raise ApiError(400, "balance_cap", "Balances stop at S$10,000.", "amount")
        account.balance += amount
        account.save(update_fields=["balance"])
        return BankTransaction.objects.create(
            account=account, kind=BankTransaction.Kind.DEPOSIT,
            reference=cards.new_reference(), amount=amount, balance_after=account.balance,
            posted_at=timezone.now(), description="Money added")
