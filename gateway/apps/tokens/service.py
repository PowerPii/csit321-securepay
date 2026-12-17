"""Saved cards as network tokens (v2, docs/v2/NETWORK-TOKENS.md).

On the account pages a signed-in shopper saves a card with one of their passkeys:

1. The card is checked like a checkout card (number, expiry, security code). It is never
   stored here: it goes once to Kopi Bank's token service.
2. The passkey answers a SAVE_CARD challenge. Its credential ID, hashed, is the "device" the
   bank binds the token to.
3. The bank checks the card and returns a token reference, the token's last four and its
   expiry. We keep those, the card's brand, last four, BIN and keyed fingerprint (as a
   payment does), and which passkey the card is bound to.

Paying with a saved card (apps/checkout/saved_card.py) needs that passkey to answer again,
and the bank gives a one-time cryptogram for the amount and shop only to that device.
Removing the card, or its passkey, deletes the token at the bank.
"""
import hashlib
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import mail
from apps.common.errors import ApiError, invalid, not_found
from apps.common.timefmt import rfc3339
from apps.customers import service as customers
from apps.customers.models import CustomerAccount, CustomerSession
from apps.passkeys import rp
from apps.passkeys.models import Passkey, WebAuthnChallenge
from apps.tokens import bank
from apps.tokens.models import SavedCard
from apps.vault import service as vault
from apps.vault.fingerprint import card_fingerprint

logger = logging.getLogger(__name__)
Purpose = WebAuthnChallenge.Purpose
SAVE_FIELDS = ("number", "expiry_month", "expiry_year", "cvc", "credential")
# What the shopper is told when the bank will not make a token (never a fraud reason).
DECLINED = {
    "54": ("card_expired", "This card has expired."),
    "62": ("card_not_saved", "Your bank does not allow this card to be saved."),
}


def _limit() -> int:
    return settings.GATEWAY_RULES["SAVED_CARDS_PER_CUSTOMER"]


def device_id(passkey: Passkey) -> str:
    """The device a token is bound to: SHA-256 of the passkey's credential ID. The bank
    never sees the credential or the public key."""
    return hashlib.sha256(bytes(passkey.credential_id)).hexdigest()


def bank_unavailable() -> ApiError:
    return ApiError(503, "issuer_unavailable", "Your bank did not answer. Try again in a "
                    "moment.", retry_after=2)


def to_dict(card: SavedCard) -> dict:
    return {
        "id": card.public_id, "object": "saved_card", "brand": card.brand,
        "last4": card.last4, "expiry_month": card.expiry_month,
        "expiry_year": card.expiry_year,
        "network_token": {"last4": card.token_last4, "expiry_month": card.token_expiry_month,
                          "expiry_year": card.token_expiry_year},
        "device": card.passkey.name if card.passkey_id else None,
        "created_at": rfc3339(card.created_at), "last_used_at": rfc3339(card.last_used_at),
    }


def active_cards(customer: CustomerAccount):
    return (SavedCard.objects.select_related("passkey")
            .filter(customer=customer, status=SavedCard.Status.ACTIVE, passkey__isnull=False))


def list_cards(customer: CustomerAccount) -> dict:
    return {"object": "list", "data": [to_dict(c) for c in active_cards(customer)],
            "limit": _limit(), "has_passkey": customer.passkeys.exists()}


def save_options(session: CustomerSession) -> dict:
    customer = session.customer
    if not customer.passkeys.exists():
        raise ApiError(409, "passkey_required", "Add a passkey first. A saved card works only "
                       "with the passkey on your device.")
    if active_cards(customer).count() >= _limit():
        raise ApiError(409, "saved_card_limit", f"You can save up to {_limit()} cards. "
                       "Remove one first.")
    return {"options": rp.assertion_options(Purpose.SAVE_CARD, owner=customer)}


def save(session: CustomerSession, data, request=None) -> dict:
    data = customers._body_fields(data, SAVE_FIELDS)
    customer = session.customer
    try:
        card = vault.validate(data.get("number"), data.get("expiry_month"),
                              data.get("expiry_year"), data.get("cvc"))
    except vault.CardRejected as exc:
        raise invalid(exc.code, exc.message, param=exc.field) from None
    from apps.vault import accepted

    if not accepted.accepted(card.number, livemode=False):  # v2: Kopi Bank cards only
        raise invalid("card_not_accepted", accepted.MESSAGE, param="number")
    passkey, _ = rp.finish_assertion({"credential": data.get("credential")}, Purpose.SAVE_CARD)
    if passkey.customer_id != customer.pk:
        raise rp.passkey_failed("That passkey isn't registered with this account.")
    if active_cards(customer).count() >= _limit():
        raise ApiError(409, "saved_card_limit", f"You can save up to {_limit()} cards. "
                       "Remove one first.")
    device = device_id(passkey)
    try:
        token = bank.provision(card, device)
    except bank.BankDeclined as exc:
        code, message = DECLINED.get(exc.response_code, (
            "card_not_saved", "Your bank did not allow this card to be saved."))
        customers._audit("customer.card_save_declined", customer, request,
                         response_code=exc.response_code, last4=card.number[-4:])
        raise invalid(code, message, param="number") from None
    except bank.BankUnavailable:
        raise bank_unavailable() from None
    summary = {"brand": vault.brand_for(card.number), "last4": card.number[-4:],
               "card_bin": card.number[:6], "fingerprint": card_fingerprint(card.number),
               "expiry_month": card.expiry_month, "expiry_year": card.expiry_year}
    del card
    with transaction.atomic():
        try:
            with transaction.atomic():
                saved = SavedCard.objects.create(
                    customer=customer, passkey=passkey, device_id=device,
                    token_ref=token["token_ref"], token_last4=token["token_last4"],
                    token_expiry_month=token["token_expiry_month"],
                    token_expiry_year=token["token_expiry_year"], **summary)
        except IntegrityError:  # the same card on the same device: the bank's same token
            saved = SavedCard.objects.select_for_update().get(token_ref=token["token_ref"])
            if saved.customer_id != customer.pk:
                raise ApiError(409, "card_not_saved", "This card is saved to another "
                               "account on this device.") from None
            saved.status, saved.removed_at, saved.passkey = (SavedCard.Status.ACTIVE, None,
                                                             passkey)
            saved.save(update_fields=["status", "removed_at", "passkey"])
        customers._audit("customer.card_saved", customer, request, saved_card=saved.public_id,
                         last4=saved.last4, token_last4=saved.token_last4,
                         passkey_id=passkey.public_id)
        mail.notice(customer.email, "a card was saved to your account",
                    f"Hello {customer.full_name},\n\nYour {saved.brand.title()} card ending "
                    f"{saved.last4} was saved to your SecurePay account. It pays only with "
                    f"your passkey \"{passkey.name}\".\n\nIf this was not you, remove the card "
                    "on your account page and change your password straight away.")
    saved.passkey = passkey
    return to_dict(saved)


def _remove(card: SavedCard, request=None, *, strict: bool) -> None:
    """Delete the token at the bank, then here. `strict`: a bank that does not answer stops
    the removal (the shopper retries); otherwise (the passkey is going anyway, and the bank
    only gives a cryptogram to that passkey's device) it is logged and the card removed."""
    try:
        bank.delete(card.token_ref, card.device_id)
    except (bank.BankUnavailable, bank.BankDeclined) as exc:
        if strict:
            raise bank_unavailable() from None
        logger.warning("Token %s not deleted at the bank: %s", card.token_ref,
                       type(exc).__name__)
    SavedCard.objects.filter(pk=card.pk).update(status=SavedCard.Status.REMOVED,
                                                removed_at=timezone.now())
    from apps.mandates.service import revoke_for_card  # v2 agentic payments

    revoke_for_card(card)
    customers._audit("customer.card_removed", card.customer, request,
                     saved_card=card.public_id, last4=card.last4)


def remove(session: CustomerSession, card_id: str, request=None) -> None:
    card = active_cards(session.customer).filter(public_id=card_id).first()
    if card is None:
        raise not_found()
    _remove(card, request, strict=True)


def remove_for_passkey(passkey: Passkey, request=None) -> int:
    """A passkey is being removed: its device can no longer pay, so its tokens go too."""
    cards = list(SavedCard.objects.select_related("customer")
                 .filter(passkey=passkey, status=SavedCard.Status.ACTIVE))
    for card in cards:
        _remove(card, request, strict=False)
    return len(cards)
