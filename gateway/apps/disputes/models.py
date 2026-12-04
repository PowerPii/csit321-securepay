"""Disputes: payments a cardholder's bank charged back (v2 chargebacks, docs/v2/CHARGEBACKS.md).

SecurePay Bank raises the chargeback over the network; the acquirer (the simulator) records
it, and the worker reads it from the acquirer's dispute feed (`DisputeFeed` keeps where it
got to). The gateway's row is the merchant's view: the money taken back, the fee, the
deadline to answer, and the outcome.
"""
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.merchants.models import Merchant


class Dispute(models.Model):
    class Status(models.TextChoices):
        NEEDS_RESPONSE = "needs_response"  # charged back; accept or challenge by respond_by
        UNDER_REVIEW = "under_review"  # challenged; the cardholder's bank decides
        WON = "won"  # the money came back to the merchant (the fee does not)
        LOST = "lost"  # accepted, not answered in time, or decided for the cardholder

    class Reason(models.TextChoices):
        FRAUDULENT = "fraudulent"
        PRODUCT_NOT_RECEIVED = "product_not_received"
        PRODUCT_UNACCEPTABLE = "product_unacceptable"
        OTHER = "other"

    OPEN = (Status.NEEDS_RESPONSE, Status.UNDER_REVIEW)

    public_id = models.CharField(max_length=32, unique=True, editable=False)  # dp_ (acquirer's)
    payment = models.ForeignKey("payments.Payment", on_delete=models.PROTECT,
                                related_name="disputes")
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name="disputes")
    livemode = models.BooleanField(default=False, editable=False)
    amount = models.PositiveIntegerField()  # SGD cents taken back
    currency = models.CharField(max_length=3, default="SGD")
    fee = models.PositiveIntegerField(default=0)  # SGD cents, kept whatever the outcome
    reason = models.CharField(max_length=24, choices=Reason.choices)
    reason_code = models.CharField(max_length=4)  # the network's (DE 25)
    status = models.CharField(max_length=16, choices=Status.choices,
                              default=Status.NEEDS_RESPONSE)
    evidence = models.TextField(blank=True)  # the merchant's challenge
    responded_by = models.CharField(max_length=40, blank=True)  # stf_..., or system (expired)
    bank_case_id = models.CharField(max_length=16, blank=True)
    respond_by = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["merchant", "livemode", "-created_at"]),
                   models.Index(fields=["status", "respond_by"])]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="dispute_amount_positive"),
        ]

    def __str__(self):
        return f"{self.public_id} {self.status} {self.amount}"


class DisputeFeed(models.Model):
    """How far the worker has read the acquirer's dispute feed (one row)."""

    name = models.CharField(max_length=16, unique=True, default="acquirer")
    last_sequence = models.BigIntegerField(default=0)
    synced_at = models.DateTimeField(null=True, blank=True)
