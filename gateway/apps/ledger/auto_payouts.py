"""v2 automatic payouts (docs/v2/LEDGER.md, "Automatic payouts").

Once a day, after AUTO_PAYOUT_HOUR_SGT in Singapore, the worker pays each merchant's
available balance to its bank account, so a seller with no IT team gets their money without
pressing Pay out. Pay out stays on the Balance page for an early payout.

* One automatic payout per merchant, mode and Singapore day (`Payout.scheduled_for`, unique),
  so a second worker, a restart or a repeated run never pays twice.
* The amount is worked out under the same lock as any payout (`payouts.create`): the whole
  available balance, less money still in the seller tier's payout wait. Below
  PAYOUT_MIN_CENTS nothing is paid that day; the next check tries again.
* Test-mode balances are paid out too (sandbox money, to the same simulated bank account),
  for any merchant that is not suspended, deactivated or rejected. Live-mode balances only
  for active merchants.
* A worker that was down at the hour catches up when it starts, the same day.
"""
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError
from django.db.models import Exists, OuterRef, Sum
from django.utils import timezone

from apps.ledger import payouts
from apps.ledger.models import LedgerAccount, Payout
from apps.merchants.models import Merchant

logger = logging.getLogger(__name__)

SGT = ZoneInfo("Asia/Singapore")
ACTOR = "auto_payout"
CHECK_EVERY_SECONDS = 300
_next_check = 0.0

# Merchants whose money must not move on its own.
STOPPED = (Merchant.Status.SUSPENDED, Merchant.Status.DEACTIVATED, Merchant.Status.REJECTED)


def due_day(now=None) -> date | None:
    """Today's Singapore date once the payout hour has passed, else None."""
    local = (now or timezone.now()).astimezone(SGT)
    if local.hour < settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]:
        return None
    return local.date()


def next_run(now=None) -> datetime:
    """When the next automatic payout happens (for the dashboard)."""
    now = now or timezone.now()
    local = now.astimezone(SGT)
    at = datetime.combine(local.date(), time(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]),
                          tzinfo=SGT)
    if local >= at:
        at = datetime.combine(local.date() + timedelta(days=1), at.timetz())
    return at


def _candidates(day: date):
    """Available accounts with money in them, a confirmed Kopi Bank account to pay into, and
    no automatic payout yet today."""
    done = Payout.objects.filter(merchant=OuterRef("merchant"), livemode=OuterRef("livemode"),
                                 currency=OuterRef("currency"), scheduled_for=day)
    accounts = (LedgerAccount.objects
                .filter(kind=LedgerAccount.Kind.MERCHANT_AVAILABLE)
                .exclude(merchant__status__in=STOPPED)
                .exclude(livemode=True, merchant__status__in=[
                    s for s in Merchant.Status.values if s != Merchant.Status.ACTIVE])
                # No account to pay into: nothing to do yet. Left in, these filled every batch
                # and the merchants after them were never paid (review, 23 Dec 2026).
                .exclude(merchant__payout_account_verified_at__isnull=True)
                .exclude(merchant__payout_account_number_encrypted="")
                .exclude(Exists(done))
                .annotate(total=Sum("lines__amount"))
                # A liability's balance is minus its lines' sum.
                .filter(total__lte=-settings.GATEWAY_RULES["PAYOUT_MIN_CENTS"])
                .select_related("merchant")
                .order_by("merchant_id", "livemode"))
    return accounts


def pay_due(now=None, limit: int | None = None) -> int:
    """Make today's automatic payouts that are due. Returns how many were made."""
    now = now or timezone.now()
    day = due_day(now)
    if day is None:
        return 0
    made = 0
    batch = limit or settings.WORKER_BATCH_SIZE
    # An account whose money is all inside a seller's payout wait gets no payout today and
    # stays a candidate, so look past those rather than at the same first `batch` each time.
    for account in _candidates(day)[:batch * 10].iterator():
        if made >= batch:
            break
        try:
            payout = payouts.create(account.merchant, None, actor_type="system",
                                    actor_id=ACTOR, currency=account.currency,
                                    livemode=account.livemode, scheduled_for=day, now=now)
        except IntegrityError:
            continue  # another worker made today's payout first
        except Exception:
            logger.exception("Automatic payout failed for %s", account.merchant.public_id)
            continue
        if payout is not None:
            made += 1
    if made:
        logger.info("Made %d automatic payout(s) for %s", made, day.isoformat())
    return made


def run_due(now=None) -> int:
    """The worker's job: checks every 5 minutes (a test passes `now` to run at once)."""
    global _next_check
    import time as _time

    if now is None:
        if _time.monotonic() < _next_check:
            return 0
        _next_check = _time.monotonic() + CHECK_EVERY_SECONDS
    return pay_due(now)
