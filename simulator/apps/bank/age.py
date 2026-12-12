"""v2 privacy tech: SecurePay Bank's age credential (docs/v2/ZK-AGE.md).

A shop that sells age-restricted goods asks the gateway for proof that the shopper is old
enough. The bank knows the shopper's date of birth; the shop and the gateway never learn it.
When the signed-in shopper asks (on the bank's own page), the bank hands that page:

* the birth date as yyyymmdd and a fresh random salt, which stay in the page;
* a credential: the commitment Poseidon(birth, salt), signed by the bank.

The page then makes a Groth16 proof (zk/over18.circom) that the committed birth date is on or
before a cutoff, bound to the payment's challenge, and sends only the proof, the credential
and its signature to the gateway. A new salt every time means two shops cannot link two
proofs to the same person by their commitments.

The signature is the bank's usual one (HMAC-SHA256 with the simulator's signing secret, the
`Simulator-Signature` format), over the credential's exact JSON text. The credential says
what it is (`"object": "age_credential"`), so no other signed reply can pass for one.
"""
import json
import re
import secrets
from datetime import date

from django.conf import settings
from django.utils import timezone

from apps.bank import poseidon
from apps.bank.models import BankAccount
from apps.common.http import ApiError, rfc3339, sign

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
OLDEST = date(1900, 1, 1)


def parse_birth_date(value) -> date:
    if not isinstance(value, str) or not DATE.match(value):
        raise ApiError(400, "invalid_field", "Enter your date of birth as YYYY-MM-DD.",
                       "birth_date")
    try:
        born = date.fromisoformat(value)
    except ValueError:
        raise ApiError(400, "invalid_field", "That date does not exist.", "birth_date") from None
    if not OLDEST <= born <= timezone.localdate():
        raise ApiError(400, "invalid_field", "Enter a date of birth between 1900 and today.",
                       "birth_date")
    return born


def set_birth_date(account: BankAccount, body: dict) -> None:
    """Sandbox: the shopper tells the bank once (a real bank checks an ID at account opening)."""
    if account.birth_date is not None:
        raise ApiError(409, "birth_date_set", "Your date of birth is already on file. "
                       "Contact the bank to correct it.", "birth_date")
    account.birth_date = parse_birth_date(body.get("birth_date"))
    account.save(update_fields=["birth_date"])


def yyyymmdd(day: date) -> int:
    return day.year * 10000 + day.month * 100 + day.day


def issue(account: BankAccount) -> dict:
    if account.birth_date is None:
        raise ApiError(409, "birth_date_missing", "Add your date of birth first.",
                       "birth_date")
    birth = yyyymmdd(account.birth_date)
    salt = secrets.randbelow(poseidon.FIELD)
    credential = json.dumps({
        "object": "age_credential", "issuer": "SecurePay Bank",
        "commitment": str(poseidon.poseidon2(birth, salt)),
        "issued_at": rfc3339(timezone.now()),
    }, separators=(",", ":"))
    return {"object": "age_witness", "birth": birth, "salt": str(salt),
            "credential": credential,
            "signature": sign(credential.encode(), settings.SIMULATOR_SIGNING_SECRET)}
