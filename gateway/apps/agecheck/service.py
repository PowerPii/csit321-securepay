"""v2 privacy tech: "old enough" without a birth date (docs/v2/ZK-AGE.md).

A merchant creates a payment with `minimum_age` (age-restricted goods). Checkout then asks
the shopper for a proof before the card step. The proof is made in the shopper's browser on
SecurePay Bank's own page (bank.<domain>/prove-age), from the birth date the bank holds;
the gateway receives only:

* the bank's credential, the commitment Poseidon(birth, salt), and the bank's signature;
* a Groth16 proof (zk/over18.circom) with three public signals: that commitment, a cutoff
  date (yyyymmdd) and this payment's challenge.

The gateway accepts it when the bank's signature is good and fresh, the commitment is the
signed one, the cutoff is on or before today (Singapore) minus `minimum_age` years, the
challenge is this payment's, and the proof checks. It learns one bit: old enough.
"""
import base64
import json
from datetime import date
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.agecheck import groth16
from apps.audit.models import record as audit
from apps.common.errors import ApiError, invalid
from apps.events import signing
from apps.payments.models import Payment

MIN_AGE, MAX_AGE = 13, 30
ATTEMPTS = 5  # failed proofs per payment before the check is locked
CREDENTIAL_TOLERANCE_SECONDS = 600  # the bank signs a credential just before the proof
ZONE = ZoneInfo("Asia/Singapore")
FIELDS = ("proof", "public_signals", "credential", "signature")


def validate_minimum_age(value) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or \
            not MIN_AGE <= value <= MAX_AGE:
        raise invalid("invalid_field", f"'minimum_age' must be a whole number of years from "
                      f"{MIN_AGE} to {MAX_AGE}.", param="minimum_age")
    return value


def challenge(payment: Payment) -> str:
    """A number below the BN254 field size, fixed per payment and unguessable from outside."""
    digest = salted_hmac("apps.agecheck.challenge", payment.public_id,
                         algorithm="sha256").digest()
    return str(int.from_bytes(digest[:31], "big"))


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February: someone born on 1 March is not old enough yet
        return day.replace(year=day.year - years, day=28)


def cutoff(minimum_age: int, today: date | None = None) -> int:
    day = _years_before(today or timezone.now().astimezone(ZONE).date(), minimum_age)
    return day.year * 10000 + day.month * 100 + day.day


def required(payment: Payment) -> bool:
    return bool(payment.minimum_age) and payment.age_verified_at is None


def to_dict(payment: Payment) -> dict | None:
    """For the checkout page; the bank's page link carries the request in its fragment."""
    if not payment.minimum_age:
        return None
    data = {"minimum_age": payment.minimum_age,
            "verified": payment.age_verified_at is not None, "prove_url": None}
    if payment.age_verified_at is None and settings.BANK_APP_URL:
        request = {"v": 1, "shop": payment.merchant.name, "minimum_age": payment.minimum_age,
                   "cutoff": cutoff(payment.minimum_age), "challenge": challenge(payment),
                   "return": payment.checkout_url}
        packed = base64.urlsafe_b64encode(json.dumps(request, separators=(",", ":"))
                                          .encode()).decode().rstrip("=")
        data["prove_url"] = f"{settings.BANK_APP_URL}/prove-age#{packed}"
    return data


def public_dict(payment: Payment) -> dict | None:
    """The merchant API's view: asked for, and whether it was shown."""
    if not payment.minimum_age:
        return None
    from apps.common.timefmt import rfc3339

    return {"minimum_age": payment.minimum_age,
            "status": "verified" if payment.age_verified_at else "required",
            "verified_at": rfc3339(payment.age_verified_at)}


def _reject(payment: Payment, reason: str, request_id: str) -> ApiError:
    audit("payment.age_proof_rejected", actor_type="customer", actor_id="checkout",
          merchant_id=payment.merchant.public_id, target_type="payment",
          target_id=payment.public_id, request_id=request_id, details={"reason": reason})
    return ApiError(422, "age_proof_invalid",
                    "Your bank's proof could not be checked. Please try again from your bank.")


def _check(payment: Payment, body: dict) -> str | None:
    """None if the proof shows the shopper is old enough; else why not (for the audit)."""
    credential, signature = body.get("credential"), body.get("signature")
    if not isinstance(credential, str) or len(credential) > 1000 or \
            not isinstance(signature, str) or len(signature) > 200:
        return "malformed"
    if not signing.verify(credential.encode(), signature, settings.SIMULATOR_SIGNING_SECRET,
                          CREDENTIAL_TOLERANCE_SECONDS):
        return "bad_bank_signature"
    try:
        signed = json.loads(credential)
    except ValueError:
        return "malformed"
    if not isinstance(signed, dict) or signed.get("object") != "age_credential":
        return "not_an_age_credential"
    signals = body.get("public_signals")
    if not isinstance(signals, list) or len(signals) != 3 or \
            not all(isinstance(s, str) and s.isdigit() and len(s) < 80 for s in signals):
        return "malformed"
    commitment, proved_cutoff, proved_challenge = signals
    if commitment != str(signed.get("commitment")):
        return "commitment_mismatch"
    if proved_challenge != challenge(payment):
        return "wrong_challenge"
    if int(proved_cutoff) > cutoff(payment.minimum_age):
        return "cutoff_too_late"
    try:
        ok = groth16.verify(body.get("proof"), signals)
    except groth16.BadProof:
        return "malformed_proof"
    return None if ok else "proof_failed"


def submit(payment: Payment, body: dict, request_id: str = "") -> Payment:
    if not isinstance(body, dict) or any(k not in FIELDS for k in body):
        raise invalid("invalid_field", "Send proof, public_signals, credential and signature.")
    if not payment.minimum_age:
        raise ApiError(409, "age_check_not_required", "This payment needs no age check.")
    if payment.age_verified_at is not None:
        return payment
    from apps.audit.models import AuditEvent

    tried = AuditEvent.objects.filter(action="payment.age_proof_rejected",
                                      target_id=payment.public_id).count()
    if tried >= ATTEMPTS:
        raise ApiError(429, "too_many_attempts", "Too many tries. Start a new order.")
    reason = _check(payment, body)  # outside the lock: the pairing takes about a second
    if reason:
        raise _reject(payment, reason, request_id)
    with transaction.atomic():
        payment = Payment.objects.select_for_update(of=("self",)).select_related(
            "merchant").get(pk=payment.pk)
        if payment.age_verified_at is None:
            payment.age_verified_at = timezone.now()
            payment.save(update_fields=["age_verified_at"])
            audit("payment.age_verified", actor_type="customer", actor_id="checkout",
                  merchant_id=payment.merchant.public_id, target_type="payment",
                  target_id=payment.public_id, request_id=request_id,
                  details={"minimum_age": payment.minimum_age, "method": "zk_groth16",
                           "issuer": "SecurePay Bank"})
    return payment


def require(payment: Payment) -> None:
    """Called before a payment is submitted: no card step without the age proof."""
    if required(payment):
        raise ApiError(409, "age_check_required",
                       f"This order is for people aged {payment.minimum_age} or over. "
                       "Prove your age with your bank first.")
