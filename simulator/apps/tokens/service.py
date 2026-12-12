"""SecurePay Token Service (v2 network tokens, docs/v2/NETWORK-TOKENS.md).

The bank's side of three 0300 requests (contracts/NETWORK-CONTRACT.md section 13), and the
swap at authorisation:

- provision: a token for a card, bound to one device. The bank first checks the card as it
  would for a payment (known, in date, not cancelled). One active token per card and device:
  asking again returns the same token.
- cryptogram: a one-time proof for one payment (amount and shop), valid for
  CRYPTOGRAM_SECONDS, given only to the device the token was made for.
- delete: the token stops working at once.
- detokenise: a 0100 whose DE 2 is a token must carry a cryptogram for that token, amount
  and shop in DE 48. A good one is used up, and the issuer then decides on the real card,
  exactly as if the card had been typed in.

Codes: 14 no such token or card, 54 expired, 62 deleted token or cancelled card, 05 a wrong,
used or expired cryptogram, a device that is not the token's, or a card the bank refuses.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.common.ids import new_id
from apps.network import iso
from apps.operations.test_cards import Behaviour, behaviour_for, luhn_ok
from apps.tokens.models import Cryptogram, NetworkToken

# Token ranges: a Visa card gets a Visa token, a Mastercard a Mastercard token, so the
# switch routes a token like the card it stands for.
TOKEN_BINS = {"4": "489537", "5": "522993", "2": "522993"}
TOKEN_REF = re.compile(r"^ntk_[0-9A-Za-z]{24}$")
DEVICE_ID = re.compile(r"^[0-9a-f]{64}$")
CRYPTOGRAM = re.compile(r"^[A-Za-z0-9+/]{28}$")
CRYPTOGRAM_SECONDS = 600
NONCE_BYTES = 12


def is_token(pan: str) -> bool:
    return len(pan) == 16 and pan[:6] in set(TOKEN_BINS.values())


def _secret() -> str:
    secret = settings.SIMULATOR_SIGNING_SECRET
    if not secret:
        raise RuntimeError("SIMULATOR_SIGNING_SECRET is not set; the token service has no key.")
    return secret


def _hash_key() -> bytes:
    return hashlib.sha256(f"token-hash|{_secret()}".encode()).digest()


def _data_key() -> bytes:
    return hashlib.sha256(f"token-vault|{_secret()}".encode()).digest()


def keyed_hash(value: str) -> str:
    return hmac.new(_hash_key(), value.encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Numbers:
    pan: str
    token: str

    def __repr__(self):  # never print card data, even by accident
        return f"Numbers(****{self.pan[-4:]}, token ****{self.token[-4:]})"


def _seal(numbers: Numbers, token_ref: str) -> str:
    nonce = os.urandom(NONCE_BYTES)
    plain = json.dumps({"pan": numbers.pan, "token": numbers.token}).encode()
    sealed = AESGCM(_data_key()).encrypt(nonce, plain, token_ref.encode())
    return base64.b64encode(nonce + sealed).decode()


def _open(token: NetworkToken) -> Numbers:
    raw = base64.b64decode(token.ciphertext)
    data = json.loads(AESGCM(_data_key()).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:],
                                                  token.token_ref.encode()))
    return Numbers(pan=data["pan"], token=data["token"])


def _new_token_number(pan: str) -> str:
    body = TOKEN_BINS[pan[0]] + "".join(str(secrets.randbelow(10)) for _ in range(9))
    return next(body + d for d in "0123456789" if luhn_ok(body + d))


def _yymm(year: int, month: int) -> str:
    return f"{year % 100:02d}{month:02d}"


def _expired(year: int, month: int, today: tuple[int, int]) -> bool:
    return (year, month) < today


def _parse_yymm(value) -> tuple[int, int] | None:
    if not isinstance(value, str) or len(value) != 4 or not value.isdigit():
        return None
    month = int(value[2:])
    return (2000 + int(value[:2]), month) if 1 <= month <= 12 else None


def card_status(pan: str, yymm: str, today: tuple[int, int]) -> str:
    """Would the bank accept this card? The checks of an authorisation, without an amount."""
    from apps.bank import cards as bank_cards
    from apps.bank.models import BankAccount
    from apps.issuing import service as issuing
    from apps.issuing.models import IssuedCard

    expiry = _parse_yymm(yymm)
    if not luhn_ok(pan) or is_token(pan) or pan[:1] not in TOKEN_BINS:
        return iso.INVALID_CARD_NUMBER
    if expiry is None or _expired(*expiry, today):
        return iso.EXPIRED_CARD
    if issuing.is_issued(pan):
        card = IssuedCard.objects.filter(pan_hash=issuing.pan_hash(pan)).first()
        if card is None:
            return iso.INVALID_CARD_NUMBER
        if yymm != _yymm(card.expiry_year, card.expiry_month):
            return iso.EXPIRED_CARD
        return iso.APPROVED if card.status == IssuedCard.Status.ACTIVE else iso.RESTRICTED_CARD
    if bank_cards.is_debit(pan):
        account = BankAccount.objects.filter(card_pan_hash=bank_cards.pan_hash(pan),
                                             kind=BankAccount.Kind.PERSONAL).first()
        if account is None:
            return iso.INVALID_CARD_NUMBER
        if yymm != _yymm(account.card_expiry_year, account.card_expiry_month):
            return iso.EXPIRED_CARD
        return iso.APPROVED
    if behaviour_for(pan) is Behaviour.DECLINE_GENERIC:
        return iso.DO_NOT_HONOUR
    return iso.APPROVED


# --- 0300 requests ---------------------------------------------------------------------------

def handle(fields: dict, today: tuple[int, int]) -> tuple[str, str | None]:
    """(response code, DE 48 of the 0310) for a 0300."""
    request = fields.get("48")
    if not isinstance(request, str) or len(request) < 66:
        return iso.SYSTEM_MALFUNCTION, None
    kind, device_id, rest = request[:2], request[2:66], request[66:]
    if not DEVICE_ID.match(device_id):
        return iso.SYSTEM_MALFUNCTION, None
    if kind == "TR" and not rest:
        return provision(str(fields.get("2", "")), str(fields.get("14", "")), device_id, today)
    if not TOKEN_REF.match(rest):
        return iso.SYSTEM_MALFUNCTION, None
    if kind == "TC":
        try:
            amount = int(fields.get("4", ""))
        except ValueError:
            return iso.SYSTEM_MALFUNCTION, None
        acceptor = str(fields.get("42", ""))
        if amount <= 0 or not acceptor:
            return iso.SYSTEM_MALFUNCTION, None
        return cryptogram(rest, device_id, amount, acceptor, today)
    if kind == "TD":
        return delete(rest, device_id)
    return iso.SYSTEM_MALFUNCTION, None


def provision(pan: str, yymm: str, device_id: str, today: tuple[int, int]
              ) -> tuple[str, str | None]:
    if not pan.isdigit() or not 13 <= len(pan) <= 19:
        return iso.INVALID_CARD_NUMBER, None
    code = card_status(pan, yymm, today)
    if code != iso.APPROVED:
        return code, None
    year, month = _parse_yymm(yymm)
    card_hash = keyed_hash("pan|" + pan)
    with transaction.atomic():
        token = (NetworkToken.objects.select_for_update()
                 .filter(pan_hash=card_hash, device_id=device_id,
                         status=NetworkToken.Status.ACTIVE).first())
        if token is None:
            token = _create(pan, card_hash, year, month, device_id)
    return iso.APPROVED, ("TR" + token.token_ref + token.token_last4
                          + _yymm(token.token_expiry_year, token.token_expiry_month))


def _create(pan: str, card_hash: str, year: int, month: int, device_id: str) -> NetworkToken:
    for _ in range(5):  # a clash in 10^9 numbers is unlikely; pick again if it happens
        number = _new_token_number(pan)
        token_ref = new_id("ntk")
        try:
            with transaction.atomic():
                return NetworkToken.objects.create(
                    token_ref=token_ref, token_hash=keyed_hash("token|" + number),
                    token_last4=number[-4:], token_expiry_month=month, token_expiry_year=year,
                    ciphertext=_seal(Numbers(pan, number), token_ref), pan_hash=card_hash,
                    card_last4=pan[-4:], card_expiry_month=month, card_expiry_year=year,
                    device_id=device_id)
        except IntegrityError:
            continue
    raise RuntimeError("Could not make a token number.")


def cryptogram(token_ref: str, device_id: str, amount: int, acceptor_id: str,
               today: tuple[int, int]) -> tuple[str, str | None]:
    token = NetworkToken.objects.filter(token_ref=token_ref).first()
    if token is None:
        return iso.INVALID_CARD_NUMBER, None
    if token.status != NetworkToken.Status.ACTIVE:
        return iso.RESTRICTED_CARD, None
    if not hmac.compare_digest(token.device_id, device_id):
        return iso.DO_NOT_HONOUR, None  # only the device the token was made for
    if _expired(token.token_expiry_year, token.token_expiry_month, today):
        return iso.EXPIRED_CARD, None
    value = base64.b64encode(secrets.token_bytes(21)).decode()
    Cryptogram.objects.create(
        token=token, cryptogram_hash=hashlib.sha256(value.encode()).hexdigest(), amount=amount,
        acceptor_id=acceptor_id[-15:],
        expires_at=timezone.now() + timedelta(seconds=CRYPTOGRAM_SECONDS))
    number = _open(token).token
    return iso.APPROVED, ("TC" + number
                          + _yymm(token.token_expiry_year, token.token_expiry_month) + value)


def delete(token_ref: str, device_id: str) -> tuple[str, str | None]:
    with transaction.atomic():
        token = NetworkToken.objects.select_for_update().filter(token_ref=token_ref).first()
        if token is None:
            return iso.INVALID_CARD_NUMBER, None
        if not hmac.compare_digest(token.device_id, device_id):
            return iso.DO_NOT_HONOUR, None
        if token.status != NetworkToken.Status.DELETED:
            token.status = NetworkToken.Status.DELETED
            token.deleted_at = timezone.now()
            token.save(update_fields=["status", "deleted_at"])
    return iso.APPROVED, "TD" + token_ref


# --- the swap at authorisation ----------------------------------------------------------------

def detokenise(fields: dict, today: tuple[int, int]) -> tuple[str | None, dict]:
    """(code, fields) for a 0100 whose DE 2 is a token.

    A refusal returns its code. A good cryptogram is used up and the fields come back with
    the real card number and expiry in DE 2 and DE 14, and without DE 48, so the issuer
    decides on the card itself."""
    proof = fields.get("48")
    tag = iso.TOKEN_CRYPTOGRAM_TAG
    if not isinstance(proof, str) or not proof.startswith(tag) or \
            not CRYPTOGRAM.match(proof[len(tag):]):
        return iso.DO_NOT_HONOUR, fields
    try:
        amount = int(fields.get("4", ""))
    except ValueError:
        return iso.SYSTEM_MALFUNCTION, fields
    given = hashlib.sha256(proof[len(tag):].encode()).hexdigest()
    now = timezone.now()
    with transaction.atomic():
        token = (NetworkToken.objects.select_for_update()
                 .filter(token_hash=keyed_hash("token|" + str(fields.get("2", "")))).first())
        if token is None:
            return iso.INVALID_CARD_NUMBER, fields
        if token.status != NetworkToken.Status.ACTIVE:
            return iso.RESTRICTED_CARD, fields
        expiry = _yymm(token.token_expiry_year, token.token_expiry_month)
        if fields.get("14") != expiry or _expired(token.token_expiry_year,
                                                  token.token_expiry_month, today):
            return iso.EXPIRED_CARD, fields
        row = (Cryptogram.objects.select_for_update()
               .filter(cryptogram_hash=given, token=token).first())
        if (row is None or row.used_at is not None or now >= row.expires_at
                or row.amount != amount or row.acceptor_id != str(fields.get("42", ""))):
            return iso.DO_NOT_HONOUR, fields
        row.used_at = now
        row.save(update_fields=["used_at"])
        token.last_used_at = now
        token.save(update_fields=["last_used_at"])
        numbers = _open(token)
    swapped = {k: v for k, v in fields.items() if k != "48"}
    swapped["2"] = numbers.pan
    swapped["14"] = _yymm(token.card_expiry_year, token.card_expiry_month)
    return None, swapped

