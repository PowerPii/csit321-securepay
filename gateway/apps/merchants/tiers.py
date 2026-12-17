"""What each kind of seller may do (v2 small-merchant revision, docs/v2/SIGN-UP.md).

* Every self-registered merchant starts in test mode. Live payments wait until an
  administrator approves its one go-live request (`Merchant.live_status`).
* A personal seller (no UEN) takes payments through payment links and QR codes only: no API
  keys and no webhooks. Its live payments in one Singapore calendar month may not go above
  PERSONAL_SELLER_MONTHLY_CAP_CENTS, and money from a payment waits
  PERSONAL_SELLER_PAYOUT_WAIT_DAYS before it can be paid out. Both are placeholders the team
  still has to set (config/settings.py).

The checks sit where every payment and payout already passes (`Payment.create_for_merchant`
and `ledger.payouts.create`), so a payment link, the API and any later way in all get them.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from apps.common.errors import ApiError

SINGAPORE = ZoneInfo("Asia/Singapore")
# A payment that ended without money moving does not count toward the monthly cap.
NOT_COUNTED = ("declined", "blocked", "cancelled", "expired")


def monthly_cap() -> int | None:
    return settings.GATEWAY_RULES["PERSONAL_SELLER_MONTHLY_CAP_CENTS"]


def payout_wait_days() -> int:
    return settings.GATEWAY_RULES["PERSONAL_SELLER_PAYOUT_WAIT_DAYS"]


def _dollars(cents: int) -> str:
    return f"S${cents / 100:,.2f}"


def month_start(now=None) -> datetime:
    """Midnight on the first of this month in Singapore, as an aware datetime."""
    local = (now or timezone.now()).astimezone(SINGAPORE)
    return datetime.combine(local.date().replace(day=1), time.min, tzinfo=SINGAPORE)


def month_total(merchant, now=None) -> int:
    """SGD cents of this month's live payments that may still take or have taken money."""
    from apps.payments.models import Payment

    total = (Payment.objects.filter(merchant=merchant, livemode=True,
                                    created_at__gte=month_start(now))
             .exclude(status__in=NOT_COUNTED)
             .aggregate(total=Sum("settlement_amount"))["total"])
    return total or 0


def not_live() -> ApiError:
    return ApiError(409, "merchant_not_live", "This merchant cannot take live payments yet. "
                    "It can go live once its go-live request is approved.")


def check_new_payment(merchant, *, livemode: bool, settlement_amount: int) -> None:
    """Raise unless the merchant may create this payment. Test mode is always open."""
    if not livemode:
        return
    if not merchant.can_go_live:
        raise not_live()
    cap = monthly_cap()
    if merchant.is_personal and cap is not None:
        used = month_total(merchant)
        if used + settlement_amount > cap:
            raise ApiError(422, "monthly_limit_reached",
                           f"Personal sellers can take up to {_dollars(cap)} a month. "
                           f"{_dollars(max(cap - used, 0))} is left this month.",
                           param="amount")


def held_for_payout(merchant, *, currency: str, livemode: bool, now=None) -> int:
    """Cents of the available balance a personal seller cannot pay out yet: the net of
    captures in the last PERSONAL_SELLER_PAYOUT_WAIT_DAYS. Zero for business sellers."""
    if not merchant.is_personal:
        return 0
    from apps.ledger.models import JournalEntry, JournalLine, LedgerAccount

    since = (now or timezone.now()) - timedelta(days=payout_wait_days())
    total = (JournalLine.objects.filter(
        entry__kind=JournalEntry.Kind.CAPTURE, entry__merchant=merchant,
        entry__livemode=livemode, entry__occurred_at__gte=since,
        account__kind=LedgerAccount.Kind.MERCHANT_AVAILABLE, account__currency=currency)
        .aggregate(total=Sum("amount"))["total"])
    return -(total or 0)  # credits to a liability are negative lines


def limits(merchant) -> dict | None:
    """What the dashboard shows a personal seller about its limits."""
    if not merchant.is_personal:
        return None
    cap = monthly_cap()
    used = month_total(merchant)
    return {"monthly_cap": cap, "used_this_month": used,
            "left_this_month": None if cap is None else max(cap - used, 0),
            "payout_wait_days": payout_wait_days()}


def personal_no_api() -> ApiError:
    return ApiError(409, "personal_seller_no_api", "Personal sellers take payments with "
                    "payment links and QR codes, so they have no API keys or webhooks. Move "
                    "up to a business account to use the API.")
