"""Payment links (v2 small-merchant revision, docs/v2/PAYMENT-LINKS.md).

A shop with no website or developer makes a link in the dashboard: an item name and a price.
SecurePay gives it a short address and a QR code to share on WhatsApp or Instagram. Every
time a shopper presses "Continue to payment" on the link's page, a new payment is created
for the link's merchant and the shopper pays on the ordinary hosted checkout.
"""
from django.db import models
from django.utils import timezone

from apps.merchants.models import Merchant
from apps.payments.models import Payment


class PaymentLink(models.Model):
    class Kind(models.TextChoices):
        LINK = "link"  # shared anywhere, paid any number of times
        COUNTER = "counter"  # one sale in person: paid once, then done (apps/links/counter.py)

    public_id = models.CharField(max_length=32, unique=True, editable=False)  # plink_...
    # In the shared address (/pay/l/<token>): short enough to type, long enough not to guess.
    token = models.CharField(max_length=16, unique=True, editable=False)
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name="payment_links")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.LINK, editable=False)
    livemode = models.BooleanField(default=False, editable=False)
    # SHA-256 of the merchant, mode and Idempotency-Key: a retried create finds the same link.
    request_hash = models.CharField(max_length=64, unique=True, editable=False)
    name = models.CharField(max_length=100)  # the item, shown to the shopper
    description = models.CharField(max_length=200, blank=True)
    amount = models.PositiveIntegerField()  # SGD cents
    currency = models.CharField(max_length=3, default="SGD", editable=False)
    active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True)  # counter sales only
    created_by = models.CharField(max_length=40, blank=True)  # stf_...
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.public_id} {self.name}"


class LinkPayment(models.Model):
    """Which payments a link started. The payment itself is an ordinary hosted-checkout
    payment; this row only ties it to the link (for the link's totals and auto-capture)."""

    link = models.ForeignKey(PaymentLink, on_delete=models.PROTECT, related_name="uses")
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="link_use")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-created_at", "-id"]
