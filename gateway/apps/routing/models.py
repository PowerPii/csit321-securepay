"""v2 routing: which acquirer takes a payment (docs/v2/ROUTING.md)."""
from django.db import models


class RoutingPolicy(models.Model):
    """The gateway-wide routing policy (one row). Administrators change it on the dashboard."""

    class Mode(models.TextChoices):
        SECUREPAY = "securepay"  # every payment on the SecurePay network
        FAILOVER = "failover"  # SecurePay network; the Stripe sandbox while it is down
        STRIPE = "stripe"  # every card the Stripe sandbox can take goes there (demo)

    name = models.CharField(max_length=16, unique=True, default="default")
    mode = models.CharField(max_length=12, choices=Mode.choices)
    updated_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.CharField(max_length=32, blank=True)  # staff public ID

    def __str__(self):
        return f"routing {self.mode}"
