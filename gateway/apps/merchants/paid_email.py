"""v2 small-merchant revision: a plain "You got paid" email to the seller for each payment.

Queued in the transaction that captures the payment (apps.payments.settlement), right after
its ledger entry, so the seller hears about money only once it is in their balance, and only
once even if a late or repeated answer arrives. Sent by the worker like every other email.

It goes to the merchant's contact email (self-registered sellers) and to each active
operator of the merchant, once per address. It names the amount, what it was for, what
reached the balance after the fee and the reserve, when it goes to the bank, and links to
the payment in the dashboard, where it can be refunded. It never carries the shopper's
email address or a card number: only the card brand and last four digits, as on a receipt.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings

from apps.events.emails import queue
from apps.events.models import OutboundEmail
from apps.fx.currencies import SETTLEMENT, format_amount

BRANDS = {"visa": "Visa", "mastercard": "Mastercard"}
SUBJECT_ITEM_MAX = 60


def recipients(merchant) -> list[str]:
    from apps.accounts.models import StaffAccount

    addresses = {a.strip().lower() for a in StaffAccount.objects.filter(
        merchant=merchant, status=StaffAccount.Status.ACTIVE, user__is_active=True)
        .values_list("user__email", flat=True) if a}
    if merchant.contact_email:
        addresses.add(merchant.contact_email.strip().lower())
    return sorted(addresses)


def what_for(payment) -> str:
    """"Tote bag", "Tote bag x 2", "Tote bag and 2 more items", else the description or the
    shop's own order reference."""
    items = payment.line_items or []
    if items:
        first = items[0]
        name = str(first.get("name") or "").strip()
        if name:
            if len(items) > 1:
                more = len(items) - 1
                return f"{name} and {more} more item{'s' if more > 1 else ''}"
            quantity = first.get("quantity") or 1
            return f"{name} x {quantity}" if quantity > 1 else name
    if payment.description:
        return payment.description.strip()
    return f"order {payment.order_reference}" if payment.order_reference else payment.reference


def _short(text: str, limit: int = SUBJECT_ITEM_MAX) -> str:
    text = " ".join(text.split())  # no line breaks in a subject
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def _split(entry) -> dict:
    """The capture's own ledger lines, as positive SGD cents."""
    out = {"gross": 0, "fee": 0, "fx_fee": 0, "reserve": 0, "net": 0}
    for line in entry.lines.all():
        if line.memo in out:
            out[line.memo] += abs(line.amount)
    return out


def subject_for(payment) -> str:
    amount = format_amount(payment.captured_amount or payment.amount, payment.currency)
    test = "" if payment.livemode else "[Test] "
    return f"{test}You got paid {amount} for {_short(what_for(payment))}"


def body_for(payment, entry) -> str:
    from apps.ledger.auto_payouts import SGT
    from apps.ledger.payouts import wait_days

    rules = settings.GATEWAY_RULES
    s = _split(entry)
    when = payment.captured_at.astimezone(ZoneInfo(settings.DASHBOARD_TIME_ZONE))
    amount = format_amount(payment.captured_amount or payment.amount, payment.currency)
    card = (f"{BRANDS.get(payment.card_brand, payment.card_brand.title() or 'Card')} "
            f"ending {payment.card_last4}" if payment.card_last4 else "Card")
    money = format_amount
    lines = [
        f"You got paid {amount} for {what_for(payment)}.",
        "",
        f"Amount:     {amount}",
    ]
    if payment.currency != SETTLEMENT:
        lines.append(f"In SGD:     {money(s['gross'], SETTLEMENT)}")
    lines += [
        f"For:        {what_for(payment)}",
        f"Paid with:  {card}",
        f"Date:       {when:%d %b %Y, %H:%M} (Singapore time)",
        f"Reference:  {payment.reference}",
        "",
        (f"{money(s['net'], SETTLEMENT)} is now in your balance, after our fee of "
         f"{money(s['fee'] + s['fx_fee'], SETTLEMENT)}."),
    ]
    if s["reserve"]:
        lines.append(f"{money(s['reserve'], SETTLEMENT)} is held for "
                     f"{rules['RESERVE_HOLD_DAYS']} days in case of a refund or dispute, then "
                     "it joins your balance.")
    hour = rules["AUTO_PAYOUT_HOUR_SGT"]
    clock = f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"
    days = wait_days(payment.merchant)
    if days > 0:
        from_day = (payment.captured_at + timedelta(days=days)).astimezone(SGT)
        lines.append(f"It goes to your bank in the first automatic payout after "
                     f"{from_day:%d %b %Y}. Payouts run each day after {clock}.")
    else:
        lines.append(f"It goes to your bank in the next automatic payout, each day after "
                     f"{clock}. You can also pay out sooner from the Balance page.")
    base = settings.DASHBOARD_URL
    lines += [
        "",
        "See this payment:",
        f"{base}/payments/{payment.public_id}",
        "",
        "Refund it:",
        f"{base}/payments/{payment.public_id}/refund",
    ]
    if not payment.livemode:
        lines += ["", "This was a test payment, so no real money moved."]
    lines += ["", "SecurePay"]
    return "\n".join(lines) + "\n"


def queue_paid_email(payment, entry) -> list[OutboundEmail]:
    """Call inside the capture's transaction, with its ledger entry. One email per address."""
    to = recipients(payment.merchant)
    if not to:
        return []
    subject, body = subject_for(payment), body_for(payment, entry)
    return [queue(OutboundEmail.Kind.PAYMENT_RECEIVED, payment, address, subject, body)
            for address in to]
