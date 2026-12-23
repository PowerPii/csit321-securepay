"""v2 simulated PayNow at the hosted checkout (docs/v2/PAYNOW.md). Nothing here is real PayNow.

    start():    the shopper picks PayNow. Kopi Bank makes a request for the payment's amount
                and gives its PayNow QR (an SGQR code: pay SecurePay's UEN this exact amount,
                with the payment's reference). The page shows it; the shopper scans it with
                Scan and Pay in the Kopi Bank app. On a phone, a link opens the request in
                the bank app directly (bank.<domain>/paynow#pnr_...).
    check():    the page asks every few seconds. Once the bank says `paid`, complete() takes
                the payment like a card payment: screening, then an authorisation that points
                at the paid request instead of a card. From there the shop captures, cancels
                and refunds it as any other payment; a cancel or refund pays the shopper back
                at the bank.
    stop():     "Pay by card instead": the bank cancels the open request. If the shopper paid
                it meanwhile, the payment is completed instead.

The money leaves the shopper's account when they pay at the bank, before screening. So a
payment that then does not go ahead (blocked, declined, or the session ended while the bank
could not be asked) gets the money back: return_unpaid_due() asks the bank to return it, once.
"""
import json
import logging
import re

import httpx
import segno
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.audit.models import record as audit
from apps.checkout import service as checkout
from apps.common.errors import ApiError, invalid
from apps.common.timefmt import rfc3339
from apps.customers.service import link_payment
from apps.events import signing
from apps.merchants import tiers
from apps.payments import processor
from apps.payments.models import OutcomeReason, Payment
from apps.payments.processing import apply_authorise_answer
from apps.payments.states import PaymentStatus, check_transition
from apps.risk.alerts import raise_fraud_alert
from apps.risk.models import ScreeningOutcome
from apps.risk.screening import screen_payment
from apps.vault import service as vault

logger = logging.getLogger(__name__)

REQUEST_ID = re.compile(r"^pnr_[0-9A-Za-z]{24}$")
FIELDS = {"email", "privacy_consent", "amount", "currency"}
TIMEOUT_SECONDS = 5.0
# A payment that ended without going ahead, whose PayNow money may need to go back.
NOT_GONE_AHEAD = (PaymentStatus.BLOCKED, PaymentStatus.DECLINED, PaymentStatus.EXPIRED)


class BankUnavailable(Exception):
    pass


def _call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """(status, data) for a signed 200, 201 or 409 from the bank; else BankUnavailable."""
    try:
        response = processor._client().request(method, path, json=body,
                                                timeout=TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        logger.warning("PayNow bank call failed: %s", type(exc).__name__)
        raise BankUnavailable from None
    signature = response.headers.get(processor.SIGNATURE_HEADER, "")
    tolerance = settings.GATEWAY_RULES["SIMULATOR_SIGNATURE_TOLERANCE_SECONDS"]
    if response.status_code not in (200, 201, 409) or not signature or not signing.verify(
            response.content, signature, settings.SIMULATOR_SIGNING_SECRET, tolerance):
        logger.warning("PayNow bank gave no usable answer: http_%s", response.status_code)
        raise BankUnavailable
    try:
        data = json.loads(response.content)
    except ValueError:
        raise BankUnavailable from None
    if not isinstance(data, dict):
        raise BankUnavailable
    return response.status_code, data


def _request(method: str, payment: Payment, suffix: str = "") -> dict:
    """The bank's PayNow request for this payment, after GET, cancel or return."""
    status, data = _call(method, f"/sim/bank/paynow/{payment.paynow_request_id}{suffix}")
    if status == 409:
        return {"error": (data.get("error") or {}).get("code")}
    if data.get("request_id") != payment.paynow_request_id or \
            data.get("payment_id") != payment.public_id:
        raise BankUnavailable
    return data


def bank_unavailable() -> ApiError:
    return ApiError(503, "bank_unavailable", "Kopi Bank did not answer. Try PayNow again, or "
                    "pay by card.", retry_after=5)


# --- what the page shows -----------------------------------------------------------------

QR_PAYLOAD = re.compile(r"^000201[\x20-\x7e]{10,500}$")


def pay_url(payment: Payment) -> str:
    """The bank page the QR opens on the shopper's phone (the bank app's /paynow page)."""
    return f"{settings.BANK_APP_URL}/paynow#{payment.paynow_request_id}"


def to_dict(payment: Payment) -> dict | None:
    """The `paynow` block of the checkout page: the QR while the shopper can pay it."""
    if payment.payment_method != "paynow" or not payment.paynow_request_id:
        return None
    waiting = payment.status == PaymentStatus.CREATED
    return {
        "status": "waiting" if waiting else "paid",
        "qr_svg": (segno.make(payment.paynow_qr or pay_url(payment), error="m")
                   .svg_data_uri(scale=6, border=2) if waiting else None),
        "bank_url": pay_url(payment) if waiting else None,
        "bank": "Kopi Bank",
        "reference": payment.reference,
        "expires_at": rfc3339(payment.checkout_expires_at),
    }


# --- the shopper picks PayNow ----------------------------------------------------------------

def start(payment: Payment, body: dict, request_id: str) -> Payment:
    """POST {privacy_consent, email?}: a QR for this payment (or the one already made)."""
    if payment.status != PaymentStatus.CREATED:
        raise checkout._session_closed(payment)
    for name in body:
        if name not in FIELDS:
            raise invalid("invalid_field", f"Unknown field '{name}'.", param=name)
    checkout.check_amount(payment, body, request_id)
    checkout.age_require(payment)
    if payment.currency != "SGD":
        raise invalid("paynow_sgd_only", "PayNow is for payments in Singapore dollars. Pay "
                      "by card instead.")
    if not settings.BANK_APP_URL:  # no Kopi Bank app to scan the QR into
        raise ApiError(409, "paynow_unavailable", "PayNow isn't available on this checkout. "
                       "Pay by card instead.")
    if body.get("privacy_consent") is not True:
        raise invalid("privacy_consent_required", "Agree to the privacy notice to pay.",
                      param="privacy_consent")
    email = None if payment.customer_email else checkout._clean_email(body.get("email"))
    if not payment.paynow_request_id:
        # A personal seller's monthly cap. An open QR counts toward it from here on
        # (tiers.month_total), so the next shopper's check sees this one.
        with transaction.atomic():
            tiers.check_paying(payment)

    if payment.paynow_request_id:  # a reload, or a second tab: the same QR if still usable
        try:
            current = _request("GET", payment)
        except BankUnavailable:
            raise bank_unavailable() from None
        if current.get("status") == "paid":
            return complete(payment, request_id)
        if current.get("status") == "open":
            return _remember(payment, payment.paynow_request_id, email, request_id,
                             current.get("qr_payload"))
    try:
        status, data = _call("POST", "/sim/bank/paynow", {
            "payment_id": payment.public_id, "merchant_id": payment.merchant.public_id,
            "merchant_name": " ".join(payment.merchant.name.split())[:120] or "SecurePay shop",
            "reference": payment.reference, "amount": payment.settlement_amount,
            "currency": "SGD", "livemode": payment.livemode,
            "expires_at": rfc3339(payment.checkout_expires_at)})
    except BankUnavailable:
        raise bank_unavailable() from None
    request_id_at_bank = data.get("request_id")
    if status == 409 or not isinstance(request_id_at_bank, str) or \
            not REQUEST_ID.match(request_id_at_bank) or data.get("payment_id") != payment.public_id:
        raise bank_unavailable()
    if data.get("status") == "paid":  # the bank kept a request this payment already paid
        Payment.objects.filter(pk=payment.pk).update(paynow_request_id=request_id_at_bank,
                                                     payment_method="paynow")
        payment.refresh_from_db()
        return complete(payment, request_id)
    return _remember(payment, request_id_at_bank, email, request_id, data.get("qr_payload"))


def _remember(payment: Payment, request_id_at_bank: str, email: str | None,
              request_id: str, qr_payload=None) -> Payment:
    with transaction.atomic():
        locked = Payment.objects.select_for_update(of=("self",)).select_related("merchant").get(
            pk=payment.pk)
        if locked.status != PaymentStatus.CREATED:
            raise checkout._session_closed(locked)
        new = locked.paynow_request_id != request_id_at_bank
        locked.payment_method = "paynow"
        locked.paynow_request_id = request_id_at_bank
        if isinstance(qr_payload, str) and QR_PAYLOAD.match(qr_payload):
            locked.paynow_qr = qr_payload
        elif new:
            locked.paynow_qr = ""
        if email:
            locked.customer_email = email
        locked.privacy_notice_version = settings.GATEWAY_RULES["PRIVACY_NOTICE_VERSION"]
        locked.save()
        if new:
            audit("checkout.paynow_started", **checkout._actor(locked), request_id=request_id,
                  details={"paynow_request_id": request_id_at_bank})
    return locked


# --- waiting for the shopper -----------------------------------------------------------------

def check(payment: Payment, request_id: str, ip: str | None = None,
          customer_token: str | None = None) -> Payment:
    """POST {}: has the shopper paid at the bank? If so, take the payment. A bank that does
    not answer leaves the page waiting; it asks again."""
    if payment.status != PaymentStatus.CREATED or payment.payment_method != "paynow" \
            or not payment.paynow_request_id:
        return payment
    try:
        current = _request("GET", payment)
    except BankUnavailable:
        return payment
    if current.get("status") == "paid":
        return complete(payment, request_id, ip, customer_token)
    if current.get("status") in ("cancelled", "expired"):
        _forget(payment, request_id, current.get("status"))
        payment.refresh_from_db()
    return payment


def stop(payment: Payment, request_id: str, ip: str | None = None,
         customer_token: str | None = None) -> Payment:
    """POST {}: "Pay by card instead". The bank cancels the QR unless it was already paid,
    in which case the payment goes ahead with PayNow."""
    if payment.status != PaymentStatus.CREATED or not payment.paynow_request_id:
        return payment
    try:
        current = _request("POST", payment, "/cancel")
    except BankUnavailable:
        raise bank_unavailable() from None
    if current.get("status") == "paid":
        return complete(payment, request_id, ip, customer_token)
    _forget(payment, request_id, current.get("status") or "cancelled")
    payment.refresh_from_db()
    return payment


def _forget(payment: Payment, request_id: str, why: str) -> None:
    with transaction.atomic():
        locked = Payment.objects.select_for_update(of=("self",)).select_related("merchant").get(
            pk=payment.pk)
        if locked.status != PaymentStatus.CREATED or \
                locked.paynow_request_id != payment.paynow_request_id:
            return
        locked.payment_method = "card"
        locked.paynow_request_id = ""
        locked.save()
        audit("checkout.paynow_stopped", **checkout._actor(locked), request_id=request_id,
              details={"paynow_request_id": payment.paynow_request_id, "bank_status": why})


# --- the shopper paid: take the payment --------------------------------------------------

def complete(payment: Payment, request_id: str, ip: str | None = None,
             customer_token: str | None = None) -> Payment:
    """created -> screening -> processing -> authorised, for a request the bank says is paid.

    Screening runs as for a card. Verify goes ahead: the shopper signed in to their bank and
    approved the payment there. Block stops it, and the bank gives the money back."""
    operation = None
    with transaction.atomic():
        payment = Payment.objects.select_for_update(of=("self",)).select_related("merchant").get(
            pk=payment.pk)
        if payment.status != PaymentStatus.CREATED or payment.payment_method != "paynow" \
                or not payment.paynow_request_id:
            return payment  # a second poll or tab got here first
        check_transition(PaymentStatus.CREATED, PaymentStatus.SCREENING)
        token = payment.card_token
        if token:  # a card typed before switching to PayNow is not used
            transaction.on_commit(lambda: vault.discard(token))
        payment.card_token = payment.card_brand = payment.card_last4 = ""  # nosec B105
        payment.card_fingerprint = payment.card_bin = ""
        payment.network_token_last4 = ""  # nosec B105 - clears a field, no password
        payment.route_reason = "paynow"
        if customer_token:
            link_payment(payment, customer_token)
        payment.status = PaymentStatus.SCREENING
        payment.submitted_at = timezone.now()
        screening = screen_payment(payment, ip=ip)
        payment.screening_decision = screening.outcome.value
        raise_fraud_alert(screening.event)
        details = {**checkout._screening_details(screening), "payment_method": "paynow",
                   "paynow_request_id": payment.paynow_request_id}
        if screening.outcome in (ScreeningOutcome.BLOCK, ScreeningOutcome.NOT_SCREENED):
            reason = (OutcomeReason.SCREENING_UNAVAILABLE if screening.decision is None
                      else OutcomeReason(screening.decision.block_reason))
            checkout._block(payment, reason, request_id, details)
        else:
            if screening.outcome == ScreeningOutcome.VERIFY:
                audit("payment.verified", **checkout._actor(payment), request_id=request_id,
                      details={"method": "paynow",
                               "paynow_request_id": payment.paynow_request_id})
                details["verified"] = True
            operation = checkout._start_processing(payment, PaymentStatus.SCREENING,
                                                   request_id, details)
    if operation is None:
        give_back(payment)  # blocked: the shopper gets the money back now (or the worker)
        payment.refresh_from_db()
        return payment
    answer = processor.authorise_paynow(operation, payment)
    payment = apply_authorise_answer(operation.pk, answer, request_id)
    if payment.status == PaymentStatus.DECLINED:
        give_back(payment)
        payment.refresh_from_db()
    return payment


# --- money back for a payment that did not go ahead --------------------------------------------

def give_back(payment: Payment) -> bool:
    """Ask the bank to return a paid PayNow request the payment did not use. True once the
    bank has nothing more to return (returned now or before, never paid, or the payment
    used it, which a refund then handles). False if the bank did not answer: try later."""
    if payment.payment_method != "paynow" or not payment.paynow_request_id or \
            payment.paynow_returned_at is not None:
        return True
    try:
        answer = _request("POST", payment, "/return")
    except BankUnavailable:
        return False
    returned = answer.get("refunded_amount") or 0
    Payment.objects.filter(pk=payment.pk, paynow_returned_at__isnull=True).update(
        paynow_returned_at=timezone.now())
    if returned:
        audit("payment.paynow_returned", actor_type=AuditEvent.ActorType.SYSTEM,
              actor_id="paynow", merchant_id=payment.merchant.public_id,
              target_type="payment", target_id=payment.public_id,
              details={"paynow_request_id": payment.paynow_request_id, "amount": returned})
    return True


def finish_due(limit: int | None = None) -> int:
    """Worker: payments whose shopper paid at the bank and closed the page before it saw it,
    and money to give back for PayNow payments that ended without going ahead."""
    batch = limit or settings.WORKER_BATCH_SIZE
    waiting = (Payment.objects.filter(status=PaymentStatus.CREATED, payment_method="paynow")
               .exclude(paynow_request_id="").select_related("merchant")
               .order_by("created_at")[:batch])
    done = 0
    for payment in waiting:
        before = payment.status
        payment = check(payment, "")
        done += payment.status != before
    ended = (Payment.objects.filter(status__in=NOT_GONE_AHEAD, payment_method="paynow",
                                    paynow_returned_at__isnull=True)
             .exclude(paynow_request_id="").select_related("merchant")
             .order_by("updated_at")[:batch])
    for payment in ended:
        done += give_back(payment)
    return done
