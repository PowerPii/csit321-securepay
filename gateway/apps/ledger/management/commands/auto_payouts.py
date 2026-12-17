"""Make today's automatic payouts now (v2 automatic payouts), for a demo or after an outage.

    python manage.py auto_payouts             # only once today's payout hour has passed
    python manage.py auto_payouts --any-hour  # today's payouts now, whatever the hour

Safe to run again: each merchant gets at most one automatic payout per mode and Singapore
day, so a later run (or the worker's own) pays nothing twice.
"""
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.ledger.auto_payouts import pay_due


class Command(BaseCommand):
    help = "Make today's automatic payouts that are still due."

    def add_arguments(self, parser):
        parser.add_argument("--any-hour", action="store_true",
                            help="Run today's payouts even before the payout hour")

    def handle(self, *args, any_hour=False, **options):
        now = timezone.now()
        local = now.astimezone(ZoneInfo("Asia/Singapore"))
        hour = settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]
        if any_hour and local.hour < hour:
            # Count as today's run at the payout hour; the money is the balance right now.
            run_at = datetime.combine(local.date(), time(hour), tzinfo=local.tzinfo)
            made = pay_due(now=max(now, run_at))
        else:
            made = pay_due(now=now)
        self.stdout.write(f"{made} automatic payout(s) made")
