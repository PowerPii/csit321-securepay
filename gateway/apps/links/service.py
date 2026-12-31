"""Make, list and use payment links (docs/v2/PAYMENT-LINKS.md).

* create(): the dashboard's "Create link" (operator only). A retry with the same
  Idempotency-Key gets the same link.
* summary(): what the link's public page shows. Opening the page creates nothing, so link
  previews in WhatsApp or Instagram never make payments.
* start(): the shopper's "Continue to payment". A new payment for the link's merchant,
  created through the same checks as the merchant API (amount limits, the merchant's own
  limit), and its checkout session for the hosted checkout.
* capture_due(): the worker captures what a link's shopper paid, because the shop has no
  server to capture it.
"""
import hashlib
import secrets

import segno
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q, Sum
from rest_framework import status

from apps.audit.models import AuditEvent, record
from apps.common.errors import ApiError, invalid, not_found
from apps.common.ids import BASE62, new_id
from apps.common.timefmt import rfc3339
from apps.links.models import LinkPayment, PaymentLink
from apps.merchants import tiers
from apps.merchants.models import Merchant
from apps.payments.models import Payment
from apps.payments.states import PaymentStatus

FIELDS = {"name", "description", "amount", "mode"}
PAID = (PaymentStatus.AUTHORISED, PaymentStatus.CAPTURED)


def url_for(link: PaymentLink) -> str:
    """The address the shop shares: the hosted checkout's /pay/l/<token> page."""
    return f"{settings.CHECKOUT_BASE_URL.rstrip('/')}/l/{link.token}"


def qr_svg(link: PaymentLink) -> str:
    """The link's QR code as an SVG data URI, for the dashboard to show and download."""
    return segno.make(url_for(link), error="m").svg_data_uri(scale=8, border=2)


def to_dict(link: PaymentLink, *, totals: bool = False) -> dict:
    out = {
        "id": link.public_id, "object": "payment_link", "livemode": link.livemode,
        "url": url_for(link), "name": link.name, "description": link.description or None,
        "amount": link.amount, "currency": link.currency, "active": link.active,
        "created_at": rfc3339(link.created_at),
    }
    if totals:
        paid = getattr(link, "paid_count", None)
        if paid is None:
            agg = link.uses.filter(payment__status__in=PAID).aggregate(
                n=Count("id"), total=Sum("payment__amount"))
            paid, total = agg["n"], agg["total"]
        else:
            total = link.paid_total
        out["paid_count"] = paid or 0
        out["paid_total"] = total or 0
    return out


def with_totals(links):
    """Annotate a PaymentLink queryset with how many of its payments were paid, and how much."""
    paid = Q(uses__payment__status__in=PAID)
    return links.annotate(paid_count=Count("uses", filter=paid),
                          paid_total=Sum("uses__payment__amount", filter=paid))


def parse(body: dict) -> dict:
    unknown = set(body) - FIELDS
    if unknown:
        name = min(unknown)
        raise invalid("invalid_field", f"Unknown field '{name}'.", name)
    name = body.get("name")
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 100
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise invalid("invalid_field", "'name' must be 1 to 100 characters of text.", "name")
    description = body.get("description", "")
    if description is None:
        description = ""
    if (not isinstance(description, str) or len(description) > 200
            or any(ord(c) < 32 or ord(c) == 127 for c in description)):
        raise invalid("invalid_field", "'description' must be text of at most 200 characters.",
                      "description")
    rules = settings.GATEWAY_RULES
    amount = body.get("amount")
    low, high = rules["MIN_AMOUNT_CENTS"], rules["MAX_AMOUNT_CENTS"]
    if type(amount) is not int or not low <= amount <= high:
        raise invalid("invalid_field", f"'amount' must be a whole number of cents from {low} "
                      f"to {high} (S${low / 100:,.2f} to S${high / 100:,.2f}).", "amount")
    return {"name": name.strip(), "description": description.strip(), "amount": amount}


def _new_token() -> str:
    return "".join(secrets.choice(BASE62) for _ in range(12))  # about 71 bits


def create(merchant: Merchant, data: dict, *, key: str, livemode: bool, actor_id: str,
           request_id: str = "", kind: str = PaymentLink.Kind.LINK, expires_at=None,
           ) -> tuple[PaymentLink, bool]:
    """(link, created). Only an approved merchant can take payments, test or live."""
    if not merchant.is_active_merchant:
        raise ApiError(status.HTTP_409_CONFLICT, "merchant_not_approved",
                       "Payments can be taken once an administrator has approved the "
                       "merchant.")
    if livemode and not merchant.can_go_live:
        # A live link would only show shoppers an error; make test links until go-live.
        raise tiers.not_live()
    # A counter sale and a link never share a key's row; links keep the hash they always had.
    scope = "" if kind == PaymentLink.Kind.LINK else f"{kind}|"
    request_hash = hashlib.sha256(
        f"{scope}{merchant.public_id}|{int(livemode)}|{key}".encode()).hexdigest()
    existing = PaymentLink.objects.filter(request_hash=request_hash).first()
    if existing is not None:
        if (existing.name, existing.description, existing.amount) != (
                data["name"], data["description"], data["amount"]):
            raise ApiError(status.HTTP_409_CONFLICT, "idempotency_key_reused",
                           "This Idempotency-Key was already used with a different request.")
        return existing, False
    for attempt in range(5):
        try:
            with transaction.atomic():
                link = PaymentLink.objects.create(
                    public_id=new_id("plink"), token=_new_token(), merchant=merchant,
                    livemode=livemode, request_hash=request_hash, created_by=actor_id,
                    kind=kind, expires_at=expires_at, **data)
                record("payment_link.created", actor_type=AuditEvent.ActorType.STAFF,
                       actor_id=actor_id, merchant_id=merchant.public_id,
                       target_type="payment_link", target_id=link.public_id,
                       request_id=request_id,
                       details={"amount": link.amount, "livemode": livemode,
                                "kind": link.kind})
            return link, True
        except IntegrityError:
            existing = PaymentLink.objects.filter(request_hash=request_hash).first()
            if existing is not None:  # a concurrent retry with the same key saved it first
                return existing, False
            if attempt == 4:  # five token clashes in a row
                raise
    raise AssertionError("unreachable")


def set_active(link: PaymentLink, active: bool, *, actor_id: str, request_id: str = ""
               ) -> PaymentLink:
    if link.active != active:
        with transaction.atomic():
            link.active = active
            link.save(update_fields=["active"])
            record("payment_link.activated" if active else "payment_link.deactivated",
                   actor_type=AuditEvent.ActorType.STAFF, actor_id=actor_id,
                   merchant_id=link.merchant.public_id, target_type="payment_link",
                   target_id=link.public_id, request_id=request_id)
    return link


def load(token: str) -> PaymentLink:
    """A link that can take payments now; anything else is a plain 404 to the shopper."""
    if not isinstance(token, str) or not 1 <= len(token) <= 16:
        raise not_found()
    link = PaymentLink.objects.select_related("merchant").filter(token=token).first()
    if link is None:
        raise not_found()
    return link


def _can_pay(link: PaymentLink) -> bool:
    if not (link.active and link.merchant.is_active_merchant):
        return False
    if link.kind == PaymentLink.Kind.COUNTER:
        from apps.links import counter

        return counter.can_pay(link)
    return True


def summary(link: PaymentLink, payment_id: str | None = None) -> dict:
    """The public page: who is asking, for what, and whether it can be paid now.

    With `payment_id` (the checkout sends the shopper back with it) also whether that
    payment, one of this link's, went through: the page's thank-you or "not paid".
    """
    out = {"object": "payment_link", "merchant": {"name": link.merchant.name},
           "livemode": link.livemode, "name": link.name,
           "description": link.description or None, "amount": link.amount,
           "currency": link.currency, "active": _can_pay(link)}
    if payment_id:
        use = (LinkPayment.objects.select_related("payment")
               .filter(link=link, payment__public_id=str(payment_id)[:32]).first())
        if use is not None:
            out["payment"] = {"reference": use.payment.reference,
                              "paid": use.payment.status in PAID}
    return out


def start(link: PaymentLink, request_id: str = "") -> Payment:
    """A new payment for one shopper, through the merchant API's own checks."""
    if link.kind == PaymentLink.Kind.COUNTER:
        from apps.links import counter

        return counter.start(link, request_id)
    if not _can_pay(link):
        raise ApiError(status.HTTP_409_CONFLICT, "payment_link_inactive",
                       "This payment link is no longer taking payments.")
    fields = payment_fields(link)
    try:
        with transaction.atomic():
            payment = create_link_payment(link, fields, request_id)
    except ApiError as err:
        raise for_shopper(err) from None
    return payment


def for_shopper(err: ApiError) -> ApiError:
    """The seller's takings are not the shopper's business."""
    if err.code == "monthly_limit_reached":
        return ApiError(status.HTTP_409_CONFLICT, err.code, tiers.SHOPPER_LIMIT_MESSAGE)
    return err


def payment_fields(link: PaymentLink) -> dict:
    from apps.payments.views import validate_create

    body = {
        "amount": link.amount, "currency": link.currency,
        "order_reference": link.public_id,
        # The shopper comes back to the link's own page, which says thank you.
        "return_url": url_for(link),
        "line_items": [{"name": link.name, "quantity": 1, "unit_amount": link.amount}],
    }
    if link.description:
        body["description"] = link.description
    return validate_create(body, link.merchant)


def create_link_payment(link: PaymentLink, fields: dict, request_id: str) -> Payment:
    payment = Payment.create_for_merchant(link.merchant, livemode=link.livemode, **fields)
    LinkPayment.objects.create(link=link, payment=payment)
    record("payment.created", actor_type=AuditEvent.ActorType.SYSTEM,
           actor_id=f"payment_link:{link.public_id}", merchant_id=link.merchant.public_id,
           target_type="payment", target_id=payment.public_id, request_id=request_id,
           details={"amount": payment.amount, "currency": payment.currency,
                    "settlement_amount": payment.settlement_amount,
                    "order_reference": payment.order_reference,
                    "payment_link": link.public_id})
    return payment


def capture_due(limit: int | None = None) -> int:
    """Capture every authorised payment a link started (the shop has no server to do it).

    Same path as a merchant's capture: settlement.start() then settle(), with the system as
    the actor. A payment already being captured or cancelled is left to that operation.
    """
    from apps.payments import settlement
    from apps.payments.models import Operation

    open_ops = Operation.objects.filter(payment=OuterRef("pk"),
                                        type__in=settlement.SETTLEMENT_TYPES,
                                        status__in=Operation.OPEN_STATUSES)
    due = (Payment.objects.filter(status=PaymentStatus.AUTHORISED, link_use__isnull=False)
           .exclude(Exists(open_ops)).order_by("authorised_at")
           .values_list("public_id", flat=True)[:limit or settings.WORKER_BATCH_SIZE])
    actor = settlement.Actor(AuditEvent.ActorType.SYSTEM, "capture_link_payments")
    done = 0
    for payment_id in list(due):
        try:
            operation, created = settlement.start(payment_id, Operation.Type.CAPTURE, actor)
        except ApiError:
            continue  # captured, cancelled or picked up by another worker meanwhile
        settlement.settle(operation, created)
        done += 1
    return done
