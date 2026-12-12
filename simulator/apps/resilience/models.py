"""v2 self-healing (docs/v2/SELF-HEALING.md, NETWORK-CONTRACT.md section 14).

A `Link` is one node's view of the next node it sends to: the acquirer watches the switch,
the switch watches the issuer. A link that failed is `down` and is tried again (probed) only
after `next_probe_at`, so a dead node costs one timeout every few seconds instead of one per
payment.

A `StoredMessage` is a message a node accepted but could not pass on yet: a capture, cancel
or refund (store and forward), or the switch's advice of an authorisation it approved in the
issuer's place (stand-in, MTI 0120). They are delivered in the order they were stored, once
the link is back. The message is sealed (AES-256-GCM), because a stand-in advice carries the
card number; the row keeps only a keyed hash of the card, for the stand-in limits.
"""
from django.db import models


class Link(models.Model):
    class Status(models.TextChoices):
        UP = "up"
        DOWN = "down"

    name = models.CharField(max_length=32, unique=True)  # "acquirer>switch", "switch>issuer"
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.UP)
    down_since = models.DateTimeField(null=True, blank=True)
    next_probe_at = models.DateTimeField(null=True, blank=True)
    failures = models.PositiveIntegerField(default=0)  # in a row, while down
    last_error = models.CharField(max_length=120, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} {self.status}"


class StoredMessage(models.Model):
    class Kind(models.TextChoices):
        STAND_IN = "stand_in"  # 0120: the switch approved for the issuer
        FOLLOW_UP = "follow_up"  # 0220 capture, 0400 cancel, 0200 refund

    link = models.CharField(max_length=32, db_index=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    mti = models.CharField(max_length=4)
    stan = models.CharField(max_length=6)
    rrn = models.CharField(max_length=12)
    amount = models.BigIntegerField(default=0)
    card_hash = models.CharField(max_length=64, blank=True, db_index=True)  # stand-in only
    sealed = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    attempts = models.PositiveIntegerField(default=0)
    delivered_at = models.DateTimeField(null=True, blank=True)
    response_code = models.CharField(max_length=2, blank=True)  # the next node's answer

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["link", "delivered_at"])]

    def __str__(self):
        return f"{self.link} {self.mti} {self.stan}/{self.rrn}"
