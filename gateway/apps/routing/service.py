"""v2 routing: choose the acquirer for each payment (docs/v2/ROUTING.md).

The choice is made once, just before the authorisation is sent, and kept on the payment
(`acquirer`, `acquirer_method`, `route_reason`), so capture, cancel, refunds and recovery go
to the same acquirer. A payment whose authorisation was sent is never sent to the other
acquirer as well: if the SecurePay network gives no answer, reconciliation settles it there
(sending it to Stripe too could charge the shopper twice).

Policy (an administrator picks it on the dashboard, Admin > Network health):

* `securepay`: every payment goes to the SecurePay network;
* `failover` (default): the SecurePay network, unless the watchdog's latest echo test
  (docs/v2/SELF-HEALING.md, at most ROUTING_HEALTH_MAX_AGE_SECONDS old) found the acquirer
  or the switch down; then the Stripe sandbox. A down issuer alone stays on our network: the
  switch stands in for it (stand-in processing), which is the self-healing path;
* `stripe`: every card the Stripe sandbox can stand in for goes there (for demos).

Only cards with a Stripe test twin (apps/routing/cards.py) and amounts Stripe accepts can
go to Stripe, and only while a test-mode key is configured. Everything else always stays.
"""
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from apps.audit.models import record as audit
from apps.common.timefmt import rfc3339
from apps.payments.models import Payment
from apps.routing import stripe
from apps.routing.cards import stripe_method
from apps.routing.models import RoutingPolicy

SECUREPAY = "securepay"
STRIPE = "stripe"
STRIPE_MIN_AMOUNT = 50  # S$0.50, Stripe's minimum for SGD
Mode = RoutingPolicy.Mode


@dataclass(frozen=True)
class Route:
    acquirer: str
    method: str = ""
    reason: str = ""


def policy() -> RoutingPolicy:
    row = RoutingPolicy.objects.filter(name="default").first()
    if row is None:
        default = settings.ROUTING_DEFAULT_MODE
        row = RoutingPolicy(name="default",
                            mode=default if default in Mode.values else Mode.FAILOVER)
    return row


def set_mode(mode: str, staff_id: str, request_id: str = "") -> RoutingPolicy:
    if mode not in Mode.values:
        raise ValueError(mode)
    with transaction.atomic():
        row, _ = RoutingPolicy.objects.select_for_update().get_or_create(
            name="default", defaults={"mode": policy().mode})
        before = row.mode
        row.mode, row.updated_at, row.updated_by = mode, timezone.now(), staff_id
        row.save()
        audit("routing.policy_changed", actor_type="staff", actor_id=staff_id,
              target_type="routing_policy", target_id="default", request_id=request_id,
              details={"from": before, "to": mode})
    return row


def network_down() -> str | None:
    """'acquirer' or 'switch' if the latest, fresh echo test found it down; else None."""
    from apps.resilience.models import NetworkCheck

    row = NetworkCheck.objects.filter(name="network").first()
    max_age = settings.GATEWAY_RULES["ROUTING_HEALTH_MAX_AGE_SECONDS"]
    if row is None or row.checked_at is None or \
            timezone.now() - row.checked_at > timedelta(seconds=max_age):
        return None  # no recent check: nothing is known to be down
    if not row.reachable:
        return "acquirer"
    nodes = (row.report or {}).get("nodes") or {}
    if (nodes.get("switch") or {}).get("status") == "down":
        return "switch"
    return None


def choose(payment: Payment, card, authentication: dict | None = None) -> Route:
    if authentication or not stripe.configured():
        return Route(SECUREPAY)
    if payment.settlement_amount < STRIPE_MIN_AMOUNT:
        return Route(SECUREPAY)
    method = stripe_method(card)
    if method is None:
        return Route(SECUREPAY)
    mode = policy().mode
    if mode == Mode.STRIPE:
        return Route(STRIPE, method, "policy")
    if mode == Mode.FAILOVER:
        down = network_down()
        if down:
            return Route(STRIPE, method, f"failover_{down}_down")
    return Route(SECUREPAY)


def record_route(payment: Payment, route: Route) -> None:
    """Kept before the request leaves, so recovery knows where it went."""
    if route.acquirer == SECUREPAY:
        return
    Payment.objects.filter(pk=payment.pk).update(
        acquirer=route.acquirer, acquirer_method=route.method, route_reason=route.reason)
    payment.acquirer, payment.acquirer_method = route.acquirer, route.method
    payment.route_reason = route.reason
    audit("payment.routed", actor_type="system", actor_id="router",
          merchant_id=payment.merchant.public_id, target_type="payment",
          target_id=payment.public_id,
          details={"acquirer": route.acquirer, "reason": route.reason})


def overview() -> dict:
    row = policy()
    since = timezone.now() - timedelta(hours=24)
    counts = dict(Payment.objects.filter(submitted_at__gte=since)
                  .exclude(acquirer=SECUREPAY).values_list("route_reason")
                  .annotate(n=Count("id")).values_list("route_reason", "n"))
    return {
        "object": "routing_policy",
        "mode": row.mode,
        "updated_at": rfc3339(row.updated_at) if row.updated_at else None,
        "stripe_configured": stripe.configured(),
        "network_down": network_down(),
        "routed_to_stripe_last_24h": sum(counts.values()),
        "by_reason": counts,
    }
