"""Kopi Bank's access control server (ACS) for 3-D Secure (docs/v2/THREE-DS.md).

The gateway asks the bank to authenticate a risky payment before it authorises it:

1. `authenticate`: is the card enrolled? If not, `not_enrolled` and the gateway uses its
   own check (email code or passkey). If so, the bank starts a challenge: it "texts" a
   six-digit code to the cardholder's phone. There is no phone in the simulator, so the
   reply carries the code as `test_code`, and the checkout shows it as a simulated text.
2. `challenge`: the cardholder's code. Right: `authenticated` (transStatus Y) with an ECI
   and a CAVV, the bank's proof. Wrong: the attempts left; the third wrong code is
   `failed` (transStatus N). Ten minutes after the start the challenge has expired.
3. The 0100 then carries the proof in DE 48. The issuer checks it (`check_proof`): the
   right card, the same amount, a CAVV the bank made, and used once. Anything else is 05.

Enrolled: Kopi Bank's issued cards (4571 20), the 3-D Secure test card
4000 0000 0000 3220 and the demo range 4000 3220 (SIMULATOR-CONTRACT.md section 5), and
(v2 bank sandbox) the debit cards of personal accounts (4571 30).

Where the text goes (`delivery`): a debit card's account has the bank app, so the code
arrives in its inbox (bank.<domain>, Messages) and the reply carries no `test_code`. Every
other enrolled card has no phone at all, so the reply still carries the simulated text.
"""
import base64
import hashlib
import hmac
import re
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.bank import cards as bank_cards
from apps.bank.models import BankAccount
from apps.common.http import ApiError, rfc3339
from apps.common.ids import new_id
from apps.common.validation import is_integer
from apps.issuing import service as issuing
from apps.operations.test_cards import THREE_DS_CARD, THREE_DS_PREFIX, digits_only, luhn_ok
from apps.threeds.models import Authentication

THREE_DS_ID = re.compile(r"^3ds_[0-9A-Za-z]{24}$")
MERCHANT_ID = re.compile(r"^mer_[0-9A-Za-z]{24}$")
PAYMENT_ID = re.compile(r"^pay_[0-9A-Za-z]{24}$")
CARD_NUMBER = re.compile(r"^[0-9]{13,19}$")
FIELDS = {"payment_id", "merchant_id", "amount", "card"}
OPTIONAL_FIELDS = {"merchant_name"}  # v2 bank sandbox: named in the bank app's text
CARD_FIELDS = {"number", "expiry_month", "expiry_year"}
MAX_ATTEMPTS = 3
LIFETIME = timedelta(minutes=10)
ECI_AUTHENTICATED = "05"  # Visa: fully authenticated
DE48_PREFIX = "3DS2"  # DE 48 = "3DS2" + ECI (2) + three_ds_id (28) + CAVV (28)
BANK = "Kopi Bank"


def bank_account_for(pan: str) -> str:
    """The account whose debit card this is, or "" (v2 Kopi Bank)."""
    digits = digits_only(pan)
    if not bank_cards.is_debit(digits):
        return ""
    account = (BankAccount.objects.filter(card_pan_hash=bank_cards.pan_hash(digits))
               .values_list("account_id", flat=True).first())
    return account or ""


def enrolled(pan: str) -> bool:
    digits = digits_only(pan)
    if digits == THREE_DS_CARD or issuing.is_issued(digits):
        return True
    if bank_cards.is_debit(digits):
        return bool(bank_account_for(digits))
    return len(digits) == 16 and digits.startswith(THREE_DS_PREFIX) and luhn_ok(digits)


def _key() -> bytes:
    secret = settings.SIMULATOR_SIGNING_SECRET
    if not secret:
        raise RuntimeError("SIMULATOR_SIGNING_SECRET is not set; 3-D Secure cannot run.")
    return hashlib.sha256(f"threeds|{secret}".encode()).digest()


def _mac(message: str) -> bytes:
    return hmac.new(_key(), message.encode(), hashlib.sha256).digest()


def pan_hash(pan: str) -> str:
    return _mac("pan|" + digits_only(pan)).hex()


def one_time_code(three_ds_id: str) -> str:
    return f"{int.from_bytes(_mac('otp|' + three_ds_id)[:8], 'big') % 1_000_000:06d}"


def cavv(auth: Authentication) -> str:
    """The bank's authentication value: 28 base64 characters, bound to card and amount."""
    raw = _mac(f"cavv|{auth.three_ds_id}|{auth.pan_hash}|{auth.amount}")[:20]
    return base64.b64encode(raw).decode()


def phone_hint(auth: Authentication) -> str:
    return "•••• " + str(int(auth.pan_hash[:8], 16) % 100).zfill(2)


def parse(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    for name in sorted(FIELDS):
        if name not in body:
            raise ApiError(400, "missing_field", f"'{name}' is required.", name)
    for name in body:
        if name not in FIELDS | OPTIONAL_FIELDS:
            raise ApiError(400, "invalid_field", f"Unknown field '{name}'.", name)
    if "merchant_name" in body and (not isinstance(body["merchant_name"], str)
                                    or not 1 <= len(body["merchant_name"].strip()) <= 40):
        raise ApiError(400, "invalid_field", "'merchant_name' must be 1 to 40 characters.",
                       "merchant_name")
    if not PAYMENT_ID.match(str(body["payment_id"])):
        raise ApiError(400, "invalid_field", "'payment_id' is not a payment ID.", "payment_id")
    if not MERCHANT_ID.match(str(body["merchant_id"])):
        raise ApiError(400, "invalid_field", "'merchant_id' is not a merchant ID.",
                       "merchant_id")
    if not is_integer(body["amount"]) or not 1 <= body["amount"] <= 1_000_000:
        raise ApiError(400, "invalid_field", "'amount' must be 1 to 1000000 cents.", "amount")
    card = body["card"]
    if not isinstance(card, dict) or set(card) != CARD_FIELDS:
        raise ApiError(400, "invalid_field", "'card' needs number, expiry_month and "
                       "expiry_year.", "card")
    if not isinstance(card["number"], str) or not CARD_NUMBER.match(card["number"]) \
            or not luhn_ok(card["number"]):
        raise ApiError(400, "invalid_field", "'card.number' is not a card number.",
                       "card.number")
    return body


def _expired(auth: Authentication, now=None) -> bool:
    return auth.status == Authentication.Status.PENDING and (now or timezone.now()) >= \
        auth.expires_at


def to_dict(auth: Authentication) -> dict:
    expired = _expired(auth)
    status = "expired" if expired else auth.status
    data = {
        "object": "three_ds", "three_ds_id": auth.three_ds_id, "payment_id": auth.payment_id,
        "status": status, "trans_status": {"authenticated": "Y", "failed": "N"}.get(status),
        "acs": BANK, "phone_hint": phone_hint(auth), "last4": auth.last4,
        "amount": auth.amount,
        "attempts_remaining": max(0, MAX_ATTEMPTS - auth.wrong_attempts),
        "expires_at": rfc3339(auth.expires_at),
        "eci": None, "cavv": None, "test_code": None,
        "delivery": "bank_app" if auth.bank_account_id else "simulated_text",
    }
    if status == Authentication.Status.PENDING and not auth.bank_account_id:
        data["test_code"] = one_time_code(auth.three_ds_id)  # the simulated text message
    elif status == Authentication.Status.AUTHENTICATED:
        data["eci"], data["cavv"] = ECI_AUTHENTICATED, cavv(auth)
    return data


def authenticate(body: dict) -> tuple[dict, bool]:
    """(reply, created). One authentication per payment: a retry gets the same one."""
    card = body["card"]
    if not enrolled(card["number"]):
        return {"object": "three_ds", "payment_id": body["payment_id"],
                "status": "not_enrolled"}, False
    hashed = pan_hash(card["number"])
    existing = Authentication.objects.filter(payment_id=body["payment_id"]).first()
    if existing is None:
        try:
            with transaction.atomic():
                auth = Authentication.objects.create(
                    three_ds_id=new_id("3ds"), merchant_id=body["merchant_id"],
                    payment_id=body["payment_id"], pan_hash=hashed,
                    last4=digits_only(card["number"])[-4:], amount=body["amount"],
                    expires_at=timezone.now() + LIFETIME,
                    bank_account_id=bank_account_for(card["number"]),
                    merchant_name=" ".join(str(body.get("merchant_name", "")).split())[:40])
            return to_dict(auth), True
        except IntegrityError:
            existing = Authentication.objects.get(payment_id=body["payment_id"])
    if (existing.merchant_id, existing.pan_hash, existing.amount) != (
            body["merchant_id"], hashed, body["amount"]):
        raise ApiError(409, "payment_id_conflict",
                       "This payment was already authenticated with other details.",
                       "payment_id")
    return to_dict(existing), False


def get(three_ds_id: str) -> Authentication:
    if not THREE_DS_ID.match(three_ds_id):
        raise ApiError(400, "invalid_field", "Not a 3-D Secure ID.", "three_ds_id")
    auth = Authentication.objects.filter(three_ds_id=three_ds_id).first()
    if auth is None:
        raise ApiError(404, "not_found", "No such authentication.", "three_ds_id")
    return auth


def challenge(three_ds_id: str, body) -> dict:
    """The cardholder's answer. Only a pending, unexpired challenge counts a code."""
    if not isinstance(body, dict) or set(body) != {"code"} or not isinstance(body["code"], str) \
            or not re.fullmatch(r"[0-9]{6}", body["code"]):
        raise ApiError(400, "invalid_field", "Send 'code', six digits.", "code")
    get(three_ds_id)
    with transaction.atomic():
        auth = Authentication.objects.select_for_update().get(three_ds_id=three_ds_id)
        if auth.status != Authentication.Status.PENDING or _expired(auth):
            return to_dict(auth)
        if hmac.compare_digest(body["code"], one_time_code(auth.three_ds_id)):
            auth.status = Authentication.Status.AUTHENTICATED
            auth.authenticated_at = timezone.now()
        else:
            auth.wrong_attempts += 1
            if auth.wrong_attempts >= MAX_ATTEMPTS:
                auth.status = Authentication.Status.FAILED
        auth.save(update_fields=["status", "authenticated_at", "wrong_attempts"])
    return to_dict(auth)


# --- the proof in the authorisation (NETWORK-CONTRACT.md section 10) ----------------------

def check_proof(fields: dict) -> bool:
    """The issuer's check of DE 48 on a 0100. True if there is none, or it is good.

    A good proof is used up, so the same CAVV cannot authorise a second payment.
    """
    value = fields.get("48")
    if value is None:
        return True
    if not isinstance(value, str) or not value.startswith(DE48_PREFIX) or len(value) != 62:
        return False
    eci, three_ds_id, given = value[4:6], value[6:34], value[34:]
    try:
        amount = int(fields.get("4", ""))
    except ValueError:
        return False
    with transaction.atomic():
        auth = (Authentication.objects.select_for_update()
                .filter(three_ds_id=three_ds_id).first())
        if (auth is None or auth.status != Authentication.Status.AUTHENTICATED
                or auth.used_at is not None or eci != ECI_AUTHENTICATED
                or auth.amount != amount or auth.pan_hash != pan_hash(str(fields.get("2", "")))
                or not hmac.compare_digest(given, cavv(auth))):
            return False
        auth.used_at = timezone.now()
        auth.save(update_fields=["used_at"])
    return True


# --- the bank app's inbox (v2 bank sandbox, slice 3) ----------------------------------

def text_message(auth: Authentication) -> dict:
    """The text the bank "sent" for a challenge, as the account's inbox shows it.

    The code is derived again here, never stored. Like a real text it stays in the inbox
    after the challenge has finished; `status` says whether it can still be used.
    """
    amount = f"S${auth.amount / 100:,.2f}"
    shop = auth.merchant_name or "an online shop"
    status = "expired" if _expired(auth) else auth.status
    return {
        "three_ds_id": auth.three_ds_id, "from": BANK, "sent_at": rfc3339(auth.created_at),
        "code": one_time_code(auth.three_ds_id), "status": status,
        # The app can approve or decline the payment itself, like a bank's push approval.
        "can_approve": status == Authentication.Status.PENDING,
        "amount": auth.amount, "merchant_name": auth.merchant_name, "last4": auth.last4,
        "text": (f"{BANK}: {one_time_code(auth.three_ds_id)} is your code to approve "
                 f"{amount} at {shop} with your card ending {auth.last4}. It expires in "
                 f"10 minutes. Never share this code, not even with us."),
    }


def inbox(account_id: str, limit: int = 20) -> list[dict]:
    rows = (Authentication.objects.filter(bank_account_id=account_id)
            .order_by("-created_at", "-id")[:limit])
    return [text_message(a) for a in rows]


def decide_in_app(account_id: str, three_ds_id: str, body) -> dict:
    """The account holder approves or declines a card payment in the bank app.

    Like a bank's push approval: the same as typing the right code (approve) or as three
    wrong ones (decline). Only a pending, unexpired challenge on this account's own card
    can be decided; anything else answers 404 so another account's payments stay unseen.
    """
    if not isinstance(body, dict) or set(body) != {"decision"} \
            or body["decision"] not in ("approve", "decline"):
        raise ApiError(400, "invalid_field", "Send 'decision': approve or decline.",
                       "decision")
    get(three_ds_id)
    with transaction.atomic():
        auth = Authentication.objects.select_for_update().get(three_ds_id=three_ds_id)
        if not auth.bank_account_id or auth.bank_account_id != account_id:
            raise ApiError(404, "not_found", "No such payment to approve.", "three_ds_id")
        if auth.status != Authentication.Status.PENDING or _expired(auth):
            raise ApiError(409, "already_decided",
                           "This payment can't be approved any more.", "three_ds_id")
        if body["decision"] == "approve":
            auth.status = Authentication.Status.AUTHENTICATED
            auth.authenticated_at = timezone.now()
        else:
            auth.status = Authentication.Status.FAILED
        auth.save(update_fields=["status", "authenticated_at"])
    return text_message(auth)
