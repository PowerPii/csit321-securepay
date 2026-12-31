"""Take payment: one sale at a counter or a stall (docs/v2/TAKE-PAYMENT.md).

The seller types an amount, the dashboard shows a QR code, and the shopper scans it and pays
on the ordinary hosted checkout. A sale is a payment link (kind "counter") with two rules of
its own:

* It is paid once. At most one of its payments can be open or paid, so two people who scan
  the same code cannot both pay. After a payment that failed, the same code works again.
* It ends. The code stops after COUNTER_SALE_MINUTES, or when the seller cancels, which also
  ends a checkout the shopper has open.

state() is what the seller's screen shows. It comes from the payment itself, never from the
shopper's phone, so a screenshot of a "paid" page proves nothing.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status

from apps.audit.models import AuditEvent, record
from apps.common.errors import ApiError, invalid
from apps.common.timefmt import rfc3339
from apps.links import service
from apps.links.models import PaymentLink
from apps.payments.models import Payment
from apps.payments.states import PaymentStatus as P

DEFAULT_NAME = "Counter sale"
# The shopper has the checkout open and nothing is sent to the bank yet: it can be ended.
STOPPABLE = (P.CREATED, P.VERIFICATION_REQUIRED)
OPEN = (*STOPPABLE, P.SCREENING, P.PROCESSING, P.UNRESOLVED)
FAILED = (P.DECLINED, P.BLOCKED, P.EXPIRED)


def parse(body: dict) -> dict:
    """{amount, note?}: the note is what the shopper and the receipt see."""
    unknown = set(body) - {"amount", "note", "mode"}
    if unknown:
        raise invalid("invalid_field", f"Unknown field '{min(unknown)}'.", min(unknown))
    note = body.get("note")
    try:
        return service.parse({"amount": body.get("amount"),
                              "name": DEFAULT_NAME if note in (None, "") else note})
    except ApiError as err:
        if err.param == "name":
            raise invalid("invalid_field", "'note' must be 1 to 100 characters of text.",
                          "note") from None
        raise


def _minutes() -> timedelta:
    return timedelta(minutes=settings.GATEWAY_RULES["COUNTER_SALE_MINUTES"])


def create(merchant, data: dict, **kwargs) -> tuple[PaymentLink, bool]:
    return service.create(merchant, data, kind=PaymentLink.Kind.COUNTER,
                          expires_at=timezone.now() + _minutes(), **kwargs)


def _payment(sale: PaymentLink) -> Payment | None:
    """The sale's last payment. Earlier ones all failed, or it would not have been made."""
    return (Payment.objects.select_related("merchant").filter(link_use__link=sale)
            .order_by("-link_use__id").first())


def state(sale: PaymentLink, payment: Payment | None) -> str:
    if payment is not None:
        if payment.status in service.PAID:
            return "paid"
        if payment.status == P.UNRESOLVED:
            return "checking"  # the bank has not answered: maybe paid, so not yet
        if payment.status in OPEN:
            return "paying"
        if payment.status == P.CANCELLED:  # approved, then voided by the shop
            return "cancelled"
    if not sale.active:
        return "cancelled"
    return "expired" if timezone.now() >= sale.expires_at else "waiting"


def to_dict(sale: PaymentLink) -> dict:
    payment = _payment(sale)
    now = state(sale, payment)
    return {
        "id": sale.public_id, "object": "counter_sale", "livemode": sale.livemode,
        "amount": sale.amount, "currency": sale.currency,
        "note": None if sale.name == DEFAULT_NAME else sale.name,
        "status": now, "created_at": rfc3339(sale.created_at),
        "expires_at": rfc3339(sale.expires_at),
        # The code is only worth showing while somebody can still scan it.
        "url": service.url_for(sale) if now == "waiting" else None,
        "qr_svg": service.qr_svg(sale) if now == "waiting" else None,
        "last_attempt_failed": payment is not None and payment.status in FAILED,
        "payment": ({"id": payment.public_id, "reference": payment.reference}
                    if now == "paid" else None),
    }


def can_pay(sale: PaymentLink) -> bool:
    """For the shopper's page. start() decides again, with the sale locked."""
    payment = _payment(sale)
    return state(sale, payment) == "waiting" or _untouched(payment)


def _untouched(payment: Payment | None) -> bool:
    """A checkout that was opened but has nobody's details in it: safe to hand to whoever
    scans next (usually the same shopper, scanning again)."""
    return (payment is not None and payment.status == P.CREATED
            and timezone.now() < payment.checkout_expires_at
            and not (payment.card_token or payment.customer_email or payment.paynow_request_id))


def start(sale: PaymentLink, request_id: str = "") -> Payment:
    from apps.checkout.service import expire_if_due

    last = _payment(sale)
    if last is not None:
        expire_if_due(last, request_id)  # outside the lock: it may have to ask the bank
    fields = service.payment_fields(sale)
    try:
        with transaction.atomic():
            sale = (PaymentLink.objects.select_for_update(of=("self",))
                    .select_related("merchant").get(pk=sale.pk))
            payment = _payment(sale)
            now = state(sale, payment)
            if not sale.active or not sale.merchant.is_active_merchant or now in (
                    "cancelled", "expired"):
                raise ApiError(status.HTTP_409_CONFLICT, "payment_link_inactive",
                               "This code has ended. Ask the shop for a new one.")
            if now == "paid":
                raise ApiError(status.HTTP_409_CONFLICT, "counter_sale_paid",
                               "This has already been paid.")
            if _untouched(payment):
                return payment
            if now != "waiting":
                raise ApiError(status.HTTP_409_CONFLICT, "counter_sale_in_use",
                               "Someone is already paying with this code. Ask the shop for a "
                               "new one.")
            payment = service.create_link_payment(sale, fields, request_id)
            payment.checkout_expires_at = min(payment.checkout_expires_at,
                                              timezone.now() + _minutes())
            payment.save(update_fields=["checkout_expires_at"])
    except ApiError as err:
        raise service.for_shopper(err) from None
    return payment


def cancel(sale: PaymentLink, *, actor_id: str, request_id: str = "") -> PaymentLink:
    """The seller's Cancel. Refused once the payment is with the bank or paid: saying
    "cancelled" then could leave the shopper charged. A paid sale is refunded instead."""
    from apps.checkout.service import expire_if_due

    with transaction.atomic():
        sale = (PaymentLink.objects.select_for_update(of=("self",))
                .select_related("merchant").get(pk=sale.pk))
        last = _payment(sale)
        payment = (Payment.objects.select_for_update(of=("self",)).select_related("merchant")
                   .get(pk=last.pk) if last is not None else None)
        now = state(sale, payment)
        if now == "paid":
            raise ApiError(status.HTTP_409_CONFLICT, "counter_sale_paid",
                           "This sale is already paid. Refund the payment instead.")
        if payment is not None and payment.status in OPEN and payment.status not in STOPPABLE:
            raise ApiError(status.HTTP_409_CONFLICT, "counter_sale_in_progress",
                           "The payment is already with the bank. Wait for the result, then "
                           "refund it if you need to.")
        if payment is not None and payment.status in STOPPABLE:
            payment.checkout_expires_at = timezone.now()
            payment.save(update_fields=["checkout_expires_at"])
        if sale.active:
            sale.active = False
            sale.save(update_fields=["active"])
            record("counter_sale.cancelled", actor_type=AuditEvent.ActorType.STAFF,
                   actor_id=actor_id, merchant_id=sale.merchant.public_id,
                   target_type="payment_link", target_id=sale.public_id, request_id=request_id)
    if payment is not None and payment.status in STOPPABLE:
        # Ends the checkout, and an open PayNow QR with it. A shopper who paid that QR a moment
        # ago has paid: the sale then reads "paid", which is what the seller needs to see.
        expire_if_due(payment, request_id)
    return sale
