"""Check the Stripe sandbox key without moving money: python manage.py stripe_check

Reads the balance (GET /v1/balance), which only needs a valid key. Prints whether the key is
a test key and the gateway reaches Stripe; never prints the key.
"""
import httpx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.routing import service, stripe


class Command(BaseCommand):
    help = "Check that the Stripe sandbox (test-mode) key works. Moves no money."

    def handle(self, *args, **options):
        key = settings.STRIPE_SECRET_KEY or ""
        if not key:
            raise CommandError("No Stripe key: deploy/secrets/stripe_secret_key is empty "
                               "(docs/v2/ROUTING.md).")
        if not stripe.configured():
            raise CommandError("The key is not a Stripe test-mode secret key (sk_test_...). "
                               "Live keys are never used.")
        try:
            response = stripe._client().get("/v1/balance")
        except httpx.HTTPError as exc:
            raise CommandError(f"Could not reach Stripe: {type(exc).__name__}") from exc
        if response.status_code != 200:
            code = (response.json().get("error") or {}).get("type", "") \
                if response.headers.get("content-type", "").startswith("application/json") \
                else ""
            raise CommandError(f"Stripe refused the key: HTTP {response.status_code} {code}")
        if response.json().get("livemode") is not False:
            raise CommandError("Stripe says this is not test mode. Remove the key.")
        policy = service.policy().mode
        self.stdout.write(self.style.SUCCESS(
            f"Stripe sandbox OK (test mode). Routing policy: {policy}."))
