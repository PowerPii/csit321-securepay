"""Write (or show) v2 settlement files (docs/v2/SETTLEMENT-FILES.md).

    python manage.py settlement_files                     # every due day the worker would write
    python manage.py settlement_files --date 2026-12-12   # one Singapore day, every merchant
    python manage.py settlement_files --date 2026-12-12 --merchant mer_... --print
        (--print previews any day, today included, and saves nothing)

Safe to run again: a file that exists is never rewritten.
"""
from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.ledger import settlement
from apps.merchants.models import Merchant


class Command(BaseCommand):
    help = "Write each merchant's settlement file (CSV) for a Singapore day."

    def add_arguments(self, parser):
        parser.add_argument("--date", help="YYYY-MM-DD (Asia/Singapore); default: every due day")
        parser.add_argument("--merchant", help="Only this merchant (mer_...)")
        parser.add_argument("--live", action="store_true", help="Live mode (default test)")
        parser.add_argument("--print", action="store_true", dest="show",
                            help="Print the CSV instead of saving it (needs --merchant)")

    def handle(self, *args, date=None, merchant=None, live=False, show=False, **options):
        days = settlement.due_days()
        if date:
            try:
                days = [_parse(date)]
            except ValueError:
                raise CommandError("--date must be YYYY-MM-DD") from None
            if days[0] >= settlement.sgt_today() and not show:
                raise CommandError("That day has not ended in Singapore yet.")
        m = None
        if merchant:
            m = Merchant.objects.filter(public_id=merchant).first()
            if m is None:
                raise CommandError(f"No merchant {merchant}")
        if show:
            if m is None or len(days) != 1:
                raise CommandError("--print needs --merchant and --date")
            content, summary, rows = settlement.build(m, days[0], livemode=live)
            self.stdout.write(content, ending="")
            self.stderr.write(f"{rows} rows, balanced={summary['balanced']}")
            return
        made = 0
        for day in days:
            files = ([settlement.generate(m, day, livemode=live)] if m
                     else settlement.generate_day(day))
            for f in filter(None, files):
                made += 1
                self.stdout.write(f"{f.business_date} {f.merchant.public_id} "
                                  f"{'live' if f.livemode else 'test'} {f.public_id} "
                                  f"{f.row_count} rows net {f.summary['net']}")
        self.stdout.write(f"{made} file(s)")


def _parse(text: str) -> date:
    return date.fromisoformat(text)
