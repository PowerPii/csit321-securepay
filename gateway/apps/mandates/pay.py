"""An AI agent pays at checkout under a mandate (v2 agentic payments, docs/v2/AGENTIC.md).

POST /checkout/{session}/agent-pay {mandate, amount, currency, signed_at, nonce, signature}

1. The signature must check with the mandate's agent key, be fresh (AGENT_SIGNATURE_MAX_AGE
   seconds) and use a nonce never used with this mandate. Otherwise nothing is recorded:
   whoever sent it is not the agent.
2. The mandate must allow this payment: active, not ended, its card still saved, this shop,
   at most the limit per payment, and within the total (counted under a lock, so two
   payments at once cannot both squeeze in). A refusal is kept as an AgentAttempt the shopper
   sees, and nothing reaches the card network.
3. Then it pays like a saved card (apps/checkout/saved_card.py): a one-time cryptogram from
   Kopi Bank's token service, screening as for any payment, and the authorisation. The
   shopper's passkey is not asked again: it approved the mandate.
"""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.models import record as audit
from apps.checkout import saved_card as saved_card_pay
from apps.checkout import service as checkout
from apps.common.errors import ApiError, invalid
from apps.common.ids import new_id
from apps.mandates import service, signing
from apps.mandates.models import AgentAttempt, Mandate
from apps.payments.models import Payment
from apps.payments.states import PaymentStatus
from apps.tokens import bank
from apps.tokens import service as saved_cards
from apps.tokens.models import SavedCard
from apps.vault import service as vault

FIELDS = ("mandate", "amount", "currency", "signed_at", "nonce", "signature")


def _body(body) -> dict:
    if not isinstance(body, dict):
        raise invalid("invalid_json", "The request body must be a JSON object.")
    for name in body:
        if name not in FIELDS:
            raise invalid("invalid_field", f"Unknown field '{name}'.", param=name)
    for name in FIELDS:
        if name not in body:
            raise invalid("missing_field", f"'{name}' is required.", param=name)
    if (not isinstance(body["mandate"], str) or type(body["amount"]) is not int
            or not isinstance(body["currency"], str) or type(body["signed_at"]) is not int
            or not isinstance(body["nonce"], str) or not signing.NONCE_RE.match(body["nonce"])):
        raise invalid("invalid_agent_request", "The agent request is malformed.")
    return body


def _bad_signature() -> ApiError:
    return ApiError(401, "agent_signature_invalid", "The agent's signature does not check.")


def _refusal(mandate: Mandate, payment: Payment, now) -> str | None:
    """Why this mandate does not allow this payment, or None. Caller holds the lock."""
    if mandate.status == Mandate.Status.REVOKED:
        return "mandate_revoked"
    if mandate.status != Mandate.Status.ACTIVE:
        return "mandate_not_active"
    if now >= mandate.valid_until:
        return "mandate_expired"
    if (mandate.saved_card.status != SavedCard.Status.ACTIVE
            or mandate.saved_card.passkey_id is None):
        return "mandate_card_removed"
    if mandate.merchant_id != payment.merchant_id:
        return "mandate_wrong_shop"
    if payment.minimum_age:
        return "mandate_age_restricted"  # an agent cannot make the shopper's age proof
    if payment.settlement_amount > mandate.per_payment_limit:
        return "mandate_amount_over_limit"
    if service.spent(mandate) + payment.settlement_amount > mandate.total_limit:
        return "mandate_total_reached"
    return None


def pay(payment: Payment, body, request_id: str, ip: str | None) -> Payment:
    body = _body(body)
    if payment.status == PaymentStatus.EXPIRED:
        raise checkout._session_closed(payment)
    mandate = (Mandate.objects.select_related("saved_card", "customer", "merchant")
               .filter(public_id=body["mandate"]).first())
    if mandate is None:
        raise _bad_signature()  # the same answer as a wrong key: IDs cannot be probed
    payload = signing.message(mandate.public_id, payment.checkout_session_id, body["amount"],
                              body["currency"], body["signed_at"], body["nonce"])
    if not signing.verify(mandate.agent_key, body["signature"], payload):
        raise _bad_signature()
    now = timezone.now()
    if abs(now.timestamp() - body["signed_at"]) > settings.GATEWAY_RULES[
            "AGENT_SIGNATURE_MAX_AGE_SECONDS"]:
        raise ApiError(401, "agent_signature_stale", "The agent's signature is too old. Sign "
                       "the request again.")
    if payment.status != PaymentStatus.CREATED:
        raise checkout._session_closed(payment)
    checkout.check_amount(payment, body, request_id)

    operation = token_card = None
    refused = None
    with transaction.atomic():
        mandate = (Mandate.objects.select_for_update(of=("self",))
                   .select_related("saved_card", "customer", "merchant").get(pk=mandate.pk))
        if mandate.attempts.filter(nonce=body["nonce"]).exists():
            raise ApiError(409, "agent_nonce_reused", "This nonce was already used. Sign a "
                           "new request.")
        refused = _refusal(mandate, payment, now)
        if refused is None:
            card = mandate.saved_card
            try:
                token_card = bank.cryptogram(card.token_ref, card.device_id,
                                             payment.settlement_amount,
                                             payment.merchant.public_id)
            except bank.BankDeclined:
                raise invalid("saved_card_unusable", "The shopper's bank no longer accepts "
                              "the mandate's saved card.") from None
            except bank.BankUnavailable:
                raise saved_cards.bank_unavailable() from None
            payment = Payment.objects.select_for_update(of=("self",)).select_related(
                "merchant").get(pk=payment.pk)
            if payment.status != PaymentStatus.CREATED:
                raise checkout._session_closed(payment)
            if (busy := checkout.paynow_open(payment)) is not None:
                raise busy  # v2 simulated PayNow: the shopper chose to pay by QR
            operation = _start(payment, mandate, card, request_id, ip)
        AgentAttempt.objects.create(
            mandate=mandate, payment=payment if refused is None else None,
            checkout_session_id=payment.checkout_session_id,
            amount=payment.settlement_amount, nonce=body["nonce"],
            outcome=AgentAttempt.Outcome.REFUSED if refused else AgentAttempt.Outcome.PAID,
            reason=refused or "")
        audit("payment.agent_refused" if refused else "payment.agent_paid",
              **checkout._actor(payment), request_id=request_id,
              details={"mandate": mandate.public_id, "agent": mandate.agent_name,
                       "amount": payment.settlement_amount, "reason": refused or None})
    if refused:
        raise ApiError(403, refused, service.REASONS[refused])
    SavedCard.objects.filter(pk=mandate.saved_card_id).update(last_used_at=timezone.now())
    if operation is None:
        return payment  # blocked by screening
    return checkout._authorise(operation, payment, token_card, request_id)


def _start(payment: Payment, mandate: Mandate, card: SavedCard, request_id: str, ip):
    """Fill in the card summaries and screen. Caller holds the payment lock."""
    previous = payment.card_token
    payment.card_token = new_id("tok")
    payment.card_brand, payment.card_last4 = card.brand, card.last4
    payment.card_fingerprint, payment.card_bin = card.fingerprint, card.card_bin
    payment.network_token_last4 = card.token_last4
    payment.customer = mandate.customer
    if not payment.customer_email:
        payment.customer_email = mandate.customer.email
    # The shopper agreed to the privacy notice when they approved the mandate.
    payment.privacy_notice_version = settings.GATEWAY_RULES["PRIVACY_NOTICE_VERSION"]
    operation = saved_card_pay.screen_and_act(
        payment, request_id, ip, card,
        {"mandate": mandate.public_id, "agent": mandate.agent_name}, "agent_mandate")
    payment.save()
    if previous:
        transaction.on_commit(lambda: vault.discard(previous))
    return operation
