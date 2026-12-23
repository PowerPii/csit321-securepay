"""What each kind of seller may do (v2 small-merchant revision, docs/v2/SIGN-UP.md).

* Every self-registered merchant starts in test mode. Live payments wait until an
  administrator approves its one go-live request (`Merchant.live_status`).
* A personal seller (no UEN) takes payments through payment links and QR codes only: no API
  keys and no webhooks. Its live payments in one Singapore calendar month may not go above
  PERSONAL_SELLER_MONTHLY_CAP_CENTS, and money from a payment waits PAYOUT_WAIT_DAYS["personal"]
  before it can be paid out (apps/ledger/payouts.py). The cap is S$2,000; the wait is still a
  placeholder the team has to set (config/settings.py).

The checks sit where every payment and payout already passes (`Payment.create_for_merchant`
and `ledger.payouts.create`), so a payment link, the API and any later way in all get them.
"""
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q, Sum
from django.utils import timezone

from apps.common.errors import ApiError

SINGAPORE = ZoneInfo("Asia/Singapore")
# A payment that ended without money moving does not count toward the monthly cap, and nor
# does one nobody has paid yet: opening a payment link makes a `created` payment, and counting
# those let anyone with the link fill a seller's cap without paying (review, 23 Dec 2026).
NOT_COUNTED = ("created", "declined", "blocked", "cancelled", "expired")
# Shown to shoppers instead of the seller's own message, which says how much is left.
SHOPPER_LIMIT_MESSAGE = ("This shop can't take this payment right now. No money was taken. "
                         "Please contact the shop.")


def monthly_cap() -> int | None:
    return settings.GATEWAY_RULES["PERSONAL_SELLER_MONTHLY_CAP_CENTS"]


def payout_wait_days() -> int:
    return int(settings.GATEWAY_RULES.get("PAYOUT_WAIT_DAYS", {}).get("personal", 0))


def _dollars(cents: int) -> str:
    return f"S${cents / 100:,.2f}"


def month_start(now=None) -> datetime:
    """Midnight on the first of this month in Singapore, as an aware datetime."""
    local = (now or timezone.now()).astimezone(SINGAPORE)
    return datetime.combine(local.date().replace(day=1), time.min, tzinfo=SINGAPORE)


def month_total(merchant, now=None, *, exclude_pk=None) -> int:
    """SGD cents of this month's live payments that took money or are taking it now.

    Counted: every payment a shopper has submitted that did not fail, and a `created` one
    whose shopper has a PayNow QR open (the bank may be paying it as we speak). A `created`
    payment nobody has paid yet is not counted; `check_paying` checks again, under a lock on
    the merchant, the moment its shopper pays.
    """
    from apps.payments.models import Payment

    paynow_open = Q(status="created", payment_method="paynow") & ~Q(paynow_request_id="")
    rows = (Payment.objects.filter(merchant=merchant, livemode=True,
                                   created_at__gte=month_start(now))
            .filter(~Q(status__in=NOT_COUNTED) | paynow_open))
    if exclude_pk is not None:
        rows = rows.exclude(pk=exclude_pk)
    return rows.aggregate(total=Sum("settlement_amount"))["total"] or 0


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


def check_paying(payment) -> None:
    """Raise unless a personal seller's cap still has room for this payment, now that its
    shopper pays (card submit, or a PayNow QR). Call inside the caller's transaction: the
    merchant row is locked so two shoppers paying at once cannot both use the last room.
    The shopper gets a plain message; the seller's own amounts stay on the dashboard."""
    from apps.merchants.models import Merchant

    cap = monthly_cap()
    if not payment.livemode or cap is None or not payment.merchant.is_personal:
        return
    Merchant.objects.select_for_update().filter(pk=payment.merchant_id).first()
    used = month_total(payment.merchant, exclude_pk=payment.pk)
    if used + payment.settlement_amount > cap:
        raise ApiError(409, "monthly_limit_reached", SHOPPER_LIMIT_MESSAGE)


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
