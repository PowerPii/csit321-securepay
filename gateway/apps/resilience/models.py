"""v2 self-healing: what the gateway's watchdog sees of the card network (docs/v2/SELF-HEALING.md).

The worker runs an echo test through the network every NETWORK_HEALTH_SECONDS
(/sim/network/health). `NetworkCheck` keeps the last answer for the dashboard. Every time a
node goes down a `NetworkIncident` opens; it is `recovering` once the node answers again but
something is still owed (messages held for it, or payments waiting for reconciliation), and
`resolved` when nothing is. No person has to do anything for that: the incident is the
record of the network healing itself.
"""
from django.db import models

from apps.common.ids import new_id


class NetworkCheck(models.Model):
    """The last echo test (one row)."""

    name = models.CharField(max_length=16, unique=True, default="network")
    checked_at = models.DateTimeField(null=True, blank=True)
    reachable = models.BooleanField(default=False)  # the acquirer (simulator) answered
    report = models.JSONField(default=dict)  # nodes, held messages, stand-ins: no card data


class NetworkIncident(models.Model):
    class Node(models.TextChoices):
        ACQUIRER = "acquirer"
        SWITCH = "switch"
        ISSUER = "issuer"

    class Status(models.TextChoices):
        OPEN = "open"  # the node is down
        RECOVERING = "recovering"  # back up; held messages or open payments still settling
        RESOLVED = "resolved"

    public_id = models.CharField(max_length=32, unique=True, editable=False)  # inc_
    node = models.CharField(max_length=12, choices=Node.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    started_at = models.DateTimeField()
    recovered_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    peak_held = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-started_at", "-id"]
        indexes = [models.Index(fields=["node", "status"])]

    def __str__(self):
        return f"{self.public_id} {self.node} {self.status}"

    def save(self, *args, **kwargs):
        if not self.public_id:
            self.public_id = new_id("inc")
        super().save(*args, **kwargs)
