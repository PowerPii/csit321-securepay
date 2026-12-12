"""SecurePay Token Service: network tokens for saved cards (v2, docs/v2/NETWORK-TOKENS.md).

SecurePay Bank, the issuer on our network, is also the token service provider. A network
token is a second card number, in its own range, that stands in for the real one:

- it works only from the one device it was made for (the shopper's passkey), and
- every payment with it needs a fresh one-time cryptogram for that amount and shop.

The bank keeps the real card number and the token number encrypted together (AES-256-GCM,
the token reference bound in as associated data): it must swap the token back at
authorisation, and hand the token number to the device's payment with each cryptogram. To
find a token in a 0100 it uses a keyed hash. Neither number is ever stored by the gateway.
"""
from django.db import models


class NetworkToken(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active"
        DELETED = "deleted"  # the shopper removed the card, or its device

    token_ref = models.CharField(max_length=28, unique=True)  # ntk_ + 24
    token_hash = models.CharField(max_length=64, unique=True)
    token_last4 = models.CharField(max_length=4)
    token_expiry_month = models.PositiveSmallIntegerField()
    token_expiry_year = models.PositiveSmallIntegerField()
    ciphertext = models.TextField()  # {pan, token}, sealed
    pan_hash = models.CharField(max_length=64, db_index=True)  # one token per card and device
    card_last4 = models.CharField(max_length=4)
    card_expiry_month = models.PositiveSmallIntegerField()
    card_expiry_year = models.PositiveSmallIntegerField()
    device_id = models.CharField(max_length=64)  # SHA-256 of the passkey's credential ID
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.token_ref} *{self.token_last4} -> *{self.card_last4} {self.status}"


class Cryptogram(models.Model):
    """One payment's permission to use a token: this amount, this shop, once, soon."""

    token = models.ForeignKey(NetworkToken, on_delete=models.CASCADE,
                              related_name="cryptograms")
    cryptogram_hash = models.CharField(max_length=64, unique=True)
    amount = models.PositiveIntegerField()  # SGD cents, as the 0100's DE 4 will carry it
    acceptor_id = models.CharField(max_length=15)  # DE 42
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["expires_at"])]
