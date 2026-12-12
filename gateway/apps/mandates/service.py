"""Mandates on the shopper's account pages (v2 agentic payments, docs/v2/AGENTIC.md).

1. The shopper sets the terms: which agent (a name and its Ed25519 public key), which shop
   (one they have already paid), which saved card, the most per payment, the total, and how
   many days. The mandate is saved as pending, and a passkey challenge is made for exactly
   those terms, offering only the passkey the card is bound to.
2. The passkey answers. The mandate becomes active. Terms never change after that; to change
   them, revoke the mandate and make a new one.
3. The shopper can revoke it at any time. Removing the card revokes it too.

Paying under a mandate is in apps/mandates/pay.py.
"""
import base64
import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts import mail
from apps.common.errors import ApiError, invalid, not_found
from apps.common.timefmt import rfc3339
from apps.customers import service as customers
from apps.customers.models import CustomerSession
from apps.mandates import signing
from apps.mandates.models import AgentAttempt, Mandate
from apps.merchants.models import Merchant
from apps.passkeys import rp
from apps.passkeys.models import WebAuthnChallenge
from apps.payments.models import Payment
from apps.payments.states import PaymentStatus
from apps.tokens import service as saved_cards

Purpose = WebAuthnChallenge.Purpose
CREATE_FIELDS = ("agent_name", "agent_key", "merchant", "saved_card", "per_payment_limit",
                 "total_limit", "days")
# A payment in one of these states holds part of the mandate's total. A decline, a block or
# an expiry gives it back; a refund does not (as with a card's spending limit).
SPENDING = (PaymentStatus.SCREENING, PaymentStatus.VERIFICATION_REQUIRED,
            PaymentStatus.PROCESSING, PaymentStatus.UNRESOLVED, PaymentStatus.AUTHORISED,
            PaymentStatus.CAPTURED)
REASONS = {
    "mandate_not_active": "The mandate is not active.",
    "mandate_revoked": "The shopper revoked this mandate.",
    "mandate_expired": "The mandate has ended.",
    "mandate_card_removed": "The saved card this mandate pays with was removed.",
    "mandate_wrong_shop": "This mandate is for another shop.",
    "mandate_amount_over_limit": "The amount is over the mandate's limit per payment.",
    "mandate_total_reached": "The payment would go over the mandate's total.",
    "mandate_age_restricted": "Age-restricted goods need the shopper to prove their age "
                              "themselves.",
}


def _rules():
    return settings.GATEWAY_RULES


def spent(mandate: Mandate) -> int:
    return (AgentAttempt.objects.filter(mandate=mandate, outcome=AgentAttempt.Outcome.PAID,
                                        payment__status__in=SPENDING)
            .aggregate(total=Sum("amount"))["total"] or 0)


def state(mandate: Mandate, now=None) -> str:
    """active | pending | revoked | expired (an active mandate past its end date)."""
    if mandate.status == Mandate.Status.ACTIVE and (now or timezone.now()) >= mandate.valid_until:
        return "expired"
    return mandate.status


def attempt_to_dict(attempt: AgentAttempt) -> dict:
    payment = attempt.payment
    return {
        "amount": attempt.amount, "currency": "SGD", "outcome": attempt.outcome,
        "reason": attempt.reason or None, "message": REASONS.get(attempt.reason),
        "payment": ({"reference": payment.reference, "status": payment.status}
                    if payment is not None else None),
        "created_at": rfc3339(attempt.created_at),
    }


def to_dict(mandate: Mandate) -> dict:
    used = spent(mandate)
    card = mandate.saved_card
    return {
        "id": mandate.public_id, "object": "mandate", "status": state(mandate),
        "agent": {"name": mandate.agent_name, "key_hint": mandate.agent_key[:8]},
        "shop": {"id": mandate.merchant.public_id, "name": mandate.merchant.name},
        "card": {"id": card.public_id, "brand": card.brand, "last4": card.last4},
        "currency": "SGD", "per_payment_limit": mandate.per_payment_limit,
        "total_limit": mandate.total_limit, "spent": used,
        "remaining": max(mandate.total_limit - used, 0),
        "valid_until": rfc3339(mandate.valid_until),
        "created_at": rfc3339(mandate.created_at), "approved_at": rfc3339(mandate.approved_at),
        "revoked_at": rfc3339(mandate.revoked_at),
        "attempts": [attempt_to_dict(a) for a in
                     mandate.attempts.select_related("payment")[:10]],
    }


def shops(customer) -> list[Merchant]:
    """Shops this shopper has paid while signed in: the only ones an agent may pay."""
    ids = (Payment.objects.filter(customer=customer, status__in=(PaymentStatus.AUTHORISED,
                                                                 PaymentStatus.CAPTURED))
           .values_list("merchant_id", flat=True).distinct())
    return list(Merchant.objects.filter(pk__in=ids, status=Merchant.Status.ACTIVE)
                .order_by("name"))


def _visible(customer):
    return (Mandate.objects.select_related("merchant", "saved_card")
            .filter(customer=customer).exclude(status=Mandate.Status.PENDING))


def list_mandates(customer) -> dict:
    return {
        "object": "list", "data": [to_dict(m) for m in _visible(customer)],
        "shops": [{"id": m.public_id, "name": m.name} for m in shops(customer)],
        "cards": [saved_cards.to_dict(c) for c in saved_cards.active_cards(customer)],
        "limits": {"total": _rules()["MANDATE_MAX_TOTAL_CENTS"],
                   "days": _rules()["MANDATE_MAX_DAYS"],
                   "count": _rules()["MANDATES_PER_CUSTOMER"]},
    }


def _amount(value, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise invalid("invalid_amount", f"Enter an amount from S${low / 100:.2f} to "
                      f"S${high / 100:.2f}.", param=name)
    return value


def _live(customer):
    """Active mandates that have not ended: what counts against MANDATES_PER_CUSTOMER."""
    return Mandate.objects.filter(customer=customer, status=Mandate.Status.ACTIVE,
                                  valid_until__gt=timezone.now())


def create(session: CustomerSession, data, request=None) -> dict:
    """POST /customer/agents/options: save the terms as pending, and the passkey challenge."""
    data = customers._body_fields(data, CREATE_FIELDS)
    customer = session.customer
    name = data.get("agent_name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise invalid("invalid_agent_name", "Give the agent a name (up to 60 characters).",
                      param="agent_name")
    if not signing.valid_public_key(data.get("agent_key")):
        raise invalid("invalid_agent_key", "Paste the agent's public key: 43 characters, as "
                      "the agent printed it.", param="agent_key")
    merchant = next((m for m in shops(customer) if m.public_id == data.get("merchant")), None)
    if merchant is None:
        raise invalid("invalid_shop", "Choose a shop you have paid before.", param="merchant")
    card = (saved_cards.active_cards(customer).filter(public_id=data.get("saved_card")).first()
            if isinstance(data.get("saved_card"), str) else None)
    if card is None:
        raise invalid("saved_card_not_found", "Choose one of your saved cards.",
                      param="saved_card")
    total = _amount(data.get("total_limit"), "total_limit", _rules()["MIN_AMOUNT_CENTS"],
                    _rules()["MANDATE_MAX_TOTAL_CENTS"])
    per_payment = _amount(data.get("per_payment_limit"), "per_payment_limit",
                          _rules()["MIN_AMOUNT_CENTS"], total)
    days = data.get("days")
    if type(days) is not int or not 1 <= days <= _rules()["MANDATE_MAX_DAYS"]:
        raise invalid("invalid_days", f"Choose 1 to {_rules()['MANDATE_MAX_DAYS']} days.",
                      param="days")
    if _live(customer).count() >= _rules()["MANDATES_PER_CUSTOMER"]:
        raise ApiError(409, "mandate_limit", f"You can have up to "
                       f"{_rules()['MANDATES_PER_CUSTOMER']} active mandates. Revoke one "
                       "first.")
    # Unapproved terms older than a challenge are no use to anyone.
    Mandate.objects.filter(customer=customer, status=Mandate.Status.PENDING,
                           created_at__lt=timezone.now() - timedelta(hours=1)).delete()
    options = rp.assertion_options(Purpose.APPROVE_MANDATE, owner=customer,
                                   passkeys=[card.passkey])
    challenge = base64.urlsafe_b64decode(options["challenge"] + "=" * (-len(options["challenge"]) % 4))
    mandate = Mandate.objects.create(
        customer=customer, saved_card=card, merchant=merchant, agent_name=name.strip(),
        agent_key=data["agent_key"], per_payment_limit=per_payment, total_limit=total,
        valid_until=timezone.now() + timedelta(days=days),
        approval_challenge=hashlib.sha256(challenge).hexdigest())
    return {"mandate": to_dict(mandate), "options": options}


def approve(session: CustomerSession, data, request=None) -> dict:
    """POST /customer/agents/approve {mandate, credential}: the card's passkey signs the
    challenge made for these terms, and the mandate becomes active."""
    data = customers._body_fields(data, ("mandate", "credential"))
    customer = session.customer
    mandate = (Mandate.objects.select_related("merchant", "saved_card")
               .filter(customer=customer, status=Mandate.Status.PENDING,
                       public_id=data.get("mandate")).first()
               if isinstance(data.get("mandate"), str) else None)
    if mandate is None:
        raise not_found()
    passkey, row = rp.finish_assertion({"credential": data.get("credential")},
                                       Purpose.APPROVE_MANDATE)
    if row.challenge_hash != mandate.approval_challenge:
        raise rp.passkey_failed("That approval was for other terms. Start again.")
    if passkey.pk != mandate.saved_card.passkey_id:
        raise rp.passkey_failed("Approve with the passkey on the device the card was saved "
                                "on.")
    with transaction.atomic():
        updated = Mandate.objects.filter(pk=mandate.pk, status=Mandate.Status.PENDING).update(
            status=Mandate.Status.ACTIVE, approved_at=timezone.now(), approved_passkey=passkey)
        if not updated:
            raise not_found()
        mandate.refresh_from_db()
        customers._audit("customer.mandate_approved", customer, request,
                         mandate=mandate.public_id, agent=mandate.agent_name,
                         merchant_id=mandate.merchant.public_id,
                         per_payment_limit=mandate.per_payment_limit,
                         total_limit=mandate.total_limit,
                         valid_until=rfc3339(mandate.valid_until),
                         passkey_id=passkey.public_id)
        mail.notice(customer.email, "you gave an AI agent a spending mandate",
                    f"Hello {customer.full_name},\n\nThe agent \"{mandate.agent_name}\" may now "
                    f"pay {mandate.merchant.name} with your card ending "
                    f"{mandate.saved_card.last4}: up to S${mandate.per_payment_limit / 100:.2f} "
                    f"a payment and S${mandate.total_limit / 100:.2f} in total, until "
                    f"{timezone.localtime(mandate.valid_until):%d %b %Y %H:%M}.\n\nIf this was "
                    "not you, revoke it on your account page (AI agents) and change your "
                    "password straight away.")
    return to_dict(mandate)


def revoke(session: CustomerSession, mandate_id: str, request=None) -> dict:
    mandate = (_visible(session.customer).filter(public_id=mandate_id,
                                                 status=Mandate.Status.ACTIVE).first())
    if mandate is None:
        raise not_found()
    Mandate.objects.filter(pk=mandate.pk).update(status=Mandate.Status.REVOKED,
                                                 revoked_at=timezone.now())
    mandate.refresh_from_db()
    customers._audit("customer.mandate_revoked", session.customer, request,
                     mandate=mandate.public_id, agent=mandate.agent_name)
    return to_dict(mandate)


def revoke_for_card(card) -> int:
    """A saved card is being removed: mandates that pay with it end too."""
    return Mandate.objects.filter(saved_card=card, status__in=(
        Mandate.Status.PENDING, Mandate.Status.ACTIVE)).update(
        status=Mandate.Status.REVOKED, revoked_at=timezone.now())
