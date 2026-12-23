"""Pay with a saved card at checkout (v2 network tokens, docs/v2/NETWORK-TOKENS.md).

A signed-in shopper picks a saved card and approves with the passkey the card is bound to:

1. The passkey answers a PAY_SAVED_CARD challenge made for this payment, offering only the
   card's own passkey. Another passkey, even the shopper's, is refused.
2. Kopi Bank's token service gives a one-time cryptogram for this amount and shop, to
   that device only, with the token number.
3. Screening runs as for a typed-in card (same fingerprint and range). An Allow goes on; a
   Verify also goes on, because the shopper has just proved it is them with the passkey
   (user verification, on the bound device); a Block stops it, and the cryptogram is never
   used.
4. The authorisation carries the token and the cryptogram. The bank swaps them for the card;
   the gateway never holds the card number, and the vault is not used at all.
"""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.agecheck.service import require as age_require
from apps.checkout import service as checkout
from apps.common.errors import ApiError, invalid
from apps.common.ids import new_id
from apps.customers.service import current_session
from apps.merchants import tiers
from apps.passkeys import rp
from apps.passkeys.models import WebAuthnChallenge
from apps.payments.models import OutcomeReason, Payment
from apps.payments.states import PaymentStatus, check_transition
from apps.risk.alerts import raise_fraud_alert
from apps.risk.models import ScreeningOutcome
from apps.risk.screening import screen_payment
from apps.tokens import bank
from apps.tokens import service as saved_cards
from apps.tokens.models import SavedCard
from apps.vault import service as vault

Purpose = WebAuthnChallenge.Purpose
PAY_FIELDS = {"saved_card", "credential", "privacy_consent", "email", "amount", "currency"}


def _customer(customer_token: str | None):
    session = current_session(customer_token)
    return session.customer if session is not None else None


def _card(customer, card_id) -> SavedCard:
    card = (saved_cards.active_cards(customer).filter(public_id=card_id).first()
            if customer is not None and isinstance(card_id, str) else None)
    if card is None:
        raise invalid("saved_card_not_found", "Choose one of your saved cards.",
                      param="saved_card")
    return card


def cards_for(payment: Payment, customer_token: str | None) -> dict:
    """The signed-in shopper's saved cards, offered on this checkout."""
    customer = _customer(customer_token)
    if customer is None or payment.status != PaymentStatus.CREATED:
        return {"object": "list", "data": [], "signed_in": customer is not None}
    return {"object": "list", "signed_in": True,
            "data": [saved_cards.to_dict(c) for c in saved_cards.active_cards(customer)]}


def pay_options(payment: Payment, body: dict, customer_token: str | None) -> dict:
    if not isinstance(body, dict) or set(body) - {"saved_card"}:
        raise invalid("invalid_field", "Only 'saved_card' may be sent.")
    if payment.status != PaymentStatus.CREATED:
        raise checkout._session_closed(payment)
    customer = _customer(customer_token)
    if customer is None:
        raise ApiError(401, "sign_in_required", "Sign in to pay with a saved card.")
    card = _card(customer, body.get("saved_card"))
    options = rp.assertion_options(Purpose.PAY_SAVED_CARD, owner=customer, payment=payment,
                                   passkeys=[card.passkey])
    return {"options": options}


def pay(payment: Payment, body: dict, request_id: str, ip: str | None,
        customer_token: str | None) -> Payment:
    if not isinstance(body, dict):
        raise invalid("invalid_json", "The request body must be a JSON object.")
    for name in body:
        if name not in PAY_FIELDS:
            raise invalid("invalid_field", f"Unknown field '{name}'.", param=name)
    if payment.status == PaymentStatus.EXPIRED:
        raise checkout._session_closed(payment)
    if payment.status != PaymentStatus.CREATED:
        return payment  # a double click or a reload: the first submission owns it
    checkout.check_amount(payment, body, request_id)
    age_require(payment)  # v2 ZK age proofs (docs/v2/ZK-AGE.md)
    if body.get("privacy_consent") is not True:
        raise invalid("privacy_consent_required", "Agree to the privacy notice to pay.",
                      param="privacy_consent")
    email = None if payment.customer_email else checkout._clean_email(body.get("email"))
    customer = _customer(customer_token)
    if customer is None:
        raise ApiError(401, "sign_in_required", "Sign in to pay with a saved card.")
    card = _card(customer, body.get("saved_card"))
    passkey, _ = rp.finish_assertion({"credential": body.get("credential")},
                                     Purpose.PAY_SAVED_CARD, payment=payment)
    if passkey.pk != card.passkey_id:
        raise rp.passkey_failed("Approve with the passkey on the device this card was saved "
                                "on.")
    try:  # before any state changes: no cryptogram, nothing happened
        token_card = bank.cryptogram(card.token_ref, card.device_id, payment.settlement_amount,
                                     payment.merchant.public_id)
    except bank.BankDeclined:
        raise invalid("saved_card_unusable", "Your bank no longer accepts this saved card. "
                      "Remove it, or enter the card's details.", param="saved_card") from None
    except bank.BankUnavailable:
        raise saved_cards.bank_unavailable() from None

    operation = None
    with transaction.atomic():
        payment = Payment.objects.select_for_update(of=("self",)).select_related("merchant").get(
            pk=payment.pk)
        if payment.status == PaymentStatus.EXPIRED:
            raise checkout._session_closed(payment)
        if payment.status != PaymentStatus.CREATED:
            return payment
        if (busy := checkout.paynow_open(payment)) is not None:
            raise busy  # v2 simulated PayNow: the QR first, or "Pay by card instead"
        previous = payment.card_token
        # Nothing goes into the vault: the token pays. The payment still gets its own opaque
        # card token, as the merchant API promises one once a card is chosen.
        payment.card_token = new_id("tok")
        payment.card_brand, payment.card_last4 = card.brand, card.last4
        payment.card_fingerprint, payment.card_bin = card.fingerprint, card.card_bin
        payment.network_token_last4 = card.token_last4
        payment.customer = customer
        if email:
            payment.customer_email = email
        payment.privacy_notice_version = settings.GATEWAY_RULES["PRIVACY_NOTICE_VERSION"]
        operation = screen_and_act(payment, request_id, ip, card,
                                   {"passkey_id": passkey.public_id}, "passkey_saved_card")
        payment.save()
        if previous:
            transaction.on_commit(lambda: vault.discard(previous))
    SavedCard.objects.filter(pk=card.pk).update(last_used_at=timezone.now())
    if operation is None:
        return payment  # blocked
    return checkout._authorise(operation, payment, token_card, request_id)


def screen_and_act(payment: Payment, request_id: str, ip: str | None, card: SavedCard,
                   approval: dict, method: str):
    """created -> screening -> processing | blocked. Caller holds the payment lock.

    `approval` says who approved this payment and how (the bound passkey just now, or v2
    agentic payments: a mandate the shopper approved with it); `method` names it in the
    audit trail. A Verify outcome goes on: the shopper has already proved it is them."""
    tiers.check_paying(payment)  # a personal seller's monthly cap, under a merchant lock
    check_transition(PaymentStatus.CREATED, PaymentStatus.SCREENING)
    payment.status = PaymentStatus.SCREENING
    payment.submitted_at = timezone.now()
    screening = screen_payment(payment, ip=ip)
    payment.screening_decision = screening.outcome.value
    raise_fraud_alert(screening.event)
    details = {**checkout._screening_details(screening), "saved_card": card.public_id,
               "network_token_last4": card.token_last4, **approval}
    if screening.outcome == ScreeningOutcome.BLOCK:
        reason = (OutcomeReason.SCREENING_UNAVAILABLE if screening.decision is None
                  else OutcomeReason(screening.decision.block_reason))
        checkout._block(payment, reason, request_id, details)
        return None
    if screening.outcome == ScreeningOutcome.VERIFY:
        from apps.audit.models import record as audit

        audit("payment.verified", **checkout._actor(payment), request_id=request_id,
              details={"method": method, **approval})
        details["verified"] = True
    return checkout._start_processing(payment, PaymentStatus.SCREENING, request_id, details)
