"""Spending mandates for AI agents (v2 agentic payments, docs/v2/AGENTIC.md).

A shopper lets one agent pay at one shop, with one of their saved cards, inside limits they
set: an amount per payment, a total, and an end date. The shopper approves the terms with the
passkey the card is bound to, and can revoke the mandate at any time.

The agent holds its own Ed25519 key. We keep only its public key, and every payment the agent
asks for must be signed with it (apps/mandates/signing.py). Each try, paid or refused, is kept
as an AgentAttempt, so the shopper sees exactly what the agent did.
"""
from django.db import models

from apps.common.ids import new_id


class Mandate(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"  # terms set, waiting for the shopper's passkey
        ACTIVE = "active"
        REVOKED = "revoked"  # by the shopper, or with the saved card it pays with

    public_id = models.CharField(max_length=32, unique=True, editable=False)  # mdt_...
    customer = models.ForeignKey("customers.CustomerAccount", on_delete=models.CASCADE,
                                 related_name="mandates")
    saved_card = models.ForeignKey("tokens.SavedCard", on_delete=models.CASCADE,
                                   related_name="mandates")
    merchant = models.ForeignKey("merchants.Merchant", on_delete=models.CASCADE,
                                 related_name="+")
    agent_name = models.CharField(max_length=60)
    agent_key = models.CharField(max_length=43)  # Ed25519 public key, base64url, no padding
    # Limits in SGD cents: what the merchant is paid (settlement amount), whatever currency
    # the shop charges in.
    per_payment_limit = models.PositiveIntegerField()
    total_limit = models.PositiveIntegerField()
    valid_until = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    # SHA-256 of the WebAuthn challenge made for these exact terms (apps/passkeys/rp.py).
    approval_challenge = models.CharField(max_length=64, blank=True)
    approved_passkey = models.ForeignKey("passkeys.Passkey", on_delete=models.SET_NULL,
                                         null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["customer", "status"])]

    def __str__(self):
        return f"{self.public_id} {self.agent_name} ({self.status})"

    def save(self, *args, **kwargs):
        if not self.public_id:
            self.public_id = new_id("mdt")
        super().save(*args, **kwargs)


class AgentAttempt(models.Model):
    """One signed request from the agent: paid (with its payment) or refused (and why)."""

    class Outcome(models.TextChoices):
        PAID = "paid"  # handed to screening and the card network; the payment says the rest
        REFUSED = "refused"  # broke the mandate: nothing reached the card network

    mandate = models.ForeignKey(Mandate, on_delete=models.CASCADE, related_name="attempts")
    payment = models.OneToOneField("payments.Payment", on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name="agent_attempt")
    checkout_session_id = models.CharField(max_length=40)
    amount = models.PositiveIntegerField()  # SGD cents, as the limits
    nonce = models.CharField(max_length=64)
    outcome = models.CharField(max_length=8, choices=Outcome.choices)
    reason = models.CharField(max_length=40, blank=True)  # the error code, when refused
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["mandate", "nonce"],
                                               name="agent_attempt_nonce_once")]
