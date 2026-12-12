"""Saved cards (v2 network tokens, docs/v2/NETWORK-TOKENS.md).

A shopper with an account saves a card once. SecurePay Bank's token service gives back a
network token bound to the shopper's passkey on that device; we keep only the token's
reference and summaries. No card number, no token number and no security code is stored
anywhere on the gateway, the vault included.
"""
from django.db import models

from apps.common.ids import new_id


class SavedCard(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active"
        REMOVED = "removed"  # by the shopper, or with the passkey it was bound to

    public_id = models.CharField(max_length=32, unique=True, editable=False)  # card_...
    customer = models.ForeignKey("customers.CustomerAccount", on_delete=models.CASCADE,
                                 related_name="saved_cards")
    # The device: a payment with this card must be approved by this passkey.
    passkey = models.ForeignKey("passkeys.Passkey", on_delete=models.SET_NULL, null=True,
                                blank=True, related_name="saved_cards")
    device_id = models.CharField(max_length=64)  # SHA-256 of the passkey's credential ID
    token_ref = models.CharField(max_length=28, unique=True)  # the bank's ntk_ reference
    token_last4 = models.CharField(max_length=4)
    token_expiry_month = models.PositiveSmallIntegerField()
    token_expiry_year = models.PositiveSmallIntegerField()
    # The card it stands for, as summaries only (as on a payment).
    brand = models.CharField(max_length=16)
    last4 = models.CharField(max_length=4)
    card_bin = models.CharField(max_length=8)
    fingerprint = models.CharField(max_length=64)  # keyed HMAC, apps/vault/fingerprint.py
    expiry_month = models.PositiveSmallIntegerField()
    expiry_year = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["customer", "status"])]

    def __str__(self):
        return f"{self.public_id} {self.brand} {self.last4} ({self.status})"

    def save(self, *args, **kwargs):
        if not self.public_id:
            self.public_id = new_id("card")
        super().save(*args, **kwargs)
