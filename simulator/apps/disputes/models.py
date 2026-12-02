"""The acquirer's disputes (v2 chargebacks, docs/v2/CHARGEBACKS.md).

SecurePay Bank (the issuer) raises a chargeback over the network when its cardholder
disputes a captured payment. The acquirer records it here against the authorisation, and
every change is one `DisputeEvent`: the gateway reads that feed in order (`after` its last
`sequence`), so it never misses a dispute even when it was down.
"""
from django.db import models


class Dispute(models.Model):
    class Status(models.TextChoices):
        NEEDS_RESPONSE = "needs_response"  # charged back; the merchant can accept or challenge
        UNDER_REVIEW = "under_review"  # the merchant challenged; the bank's cardholder decides
        WON = "won"  # the merchant won: the money came back
        LOST = "lost"  # accepted, or the bank sided with its cardholder

    dispute_id = models.CharField(max_length=32, unique=True)  # dp_...
    case_id = models.CharField(max_length=10, unique=True)  # the bank's case (DE 48)
    authorisation = models.OneToOneField("operations.Authorisation", on_delete=models.PROTECT,
                                         related_name="dispute")
    merchant_id = models.CharField(max_length=32)
    payment_id = models.CharField(max_length=32)
    amount = models.PositiveIntegerField()  # SGD cents, taken back from the merchant
    reason_code = models.CharField(max_length=4)  # DE 25
    status = models.CharField(max_length=16, choices=Status.choices,
                              default=Status.NEEDS_RESPONSE)
    evidence = models.TextField(blank=True)  # the merchant's challenge, sent in DE 72
    network = models.JSONField(default=dict)  # {"chargeback": {...}, "answer": {...}, ...}
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.dispute_id} {self.status} {self.amount}"


class DisputeEvent(models.Model):
    """One change to a dispute, with its state after the change. `id` is the feed order."""

    dispute = models.ForeignKey(Dispute, on_delete=models.PROTECT, related_name="events")
    type = models.CharField(max_length=24)  # dispute.created, dispute.updated, dispute.closed
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
