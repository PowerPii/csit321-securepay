"""PayNow at a SecurePay checkout, paid from Kopi Bank (v2, docs/v2/PAYNOW.md). Nothing here
talks to the real PayNow.

    gateway --POST /sim/bank/paynow--> bank: a request for one checkout's amount (open), with
        its PayNow QR payload: SecurePay's UEN, the amount, and the payment's reference as
        the bill reference (sgqr.py)
    shopper scans the QR with the bank app's Scan and Pay (transfers.scan finds the request
        by its reference) and pays it: the money leaves their account at once (a posted
        `paynow_payment`), the request is `paid`
    gateway --GET /sim/bank/paynow/<id>--> sees `paid`, then --POST /sim/authorise--> with
        {"paynow": {"request_id": ...}} in place of a card: approved once, then captured
    refund or cancel of that authorisation: the money goes back to the payer's account
    the checkout stops it first (card instead, or the session ended): `cancelled`/`expired`;
        a cancel that comes after the payment answers `paid`, so the gateway finishes it
    paid but the gateway will not take it (blocked by screening): POST .../return sends the
        money back, once

Rules:
- one live (open or paid) request per payment; asking again for the same payment returns it;
- a request is paid once, by a signed-in account holder, only while open and before its
  expiry, and only within the account's available balance (posted less card holds);
- an authorisation may use a request only if it is paid, for the same payment, merchant and
  amount, and no other authorisation used it.
"""
import re
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.bank import cards, sgqr, transfers
from apps.bank.models import BankAccount, BankTransaction, PayNowRequest
from apps.common.http import ApiError, rfc3339
from apps.common.ids import new_id
from apps.common.validation import is_integer

REQUEST_ID = re.compile(r"^pnr_[0-9A-Za-z]{24}$")
PAYMENT_ID = re.compile(r"^pay_[0-9A-Za-z]{24}$")
MERCHANT_ID = re.compile(r"^mer_[0-9A-Za-z]{24}$")
REFERENCE = re.compile(r"^[A-Z0-9-]{1,16}$")
FIELDS = {"payment_id", "merchant_id", "merchant_name", "reference", "amount", "currency",
          "livemode", "expires_at"}
NOT_PAID = "paynow_not_paid"  # the decline reason for an authorisation that cannot use it


# ---- the gateway's side (/sim/bank/paynow) -------------------------------------------

def to_dict(r: PayNowRequest) -> dict:
    """What the gateway sees. Never who paid: the shop does not need the payer's account."""
    return {"object": "paynow_request", "request_id": r.request_id,
            "payment_id": r.payment_id, "merchant_id": r.merchant_id,
            "reference": r.reference, "amount": r.amount, "currency": "SGD",
            "livemode": r.livemode, "status": r.status, "expires_at": rfc3339(r.expires_at),
            "paid_at": rfc3339(r.paid_at), "used": r.operation_id is not None,
            "refunded_amount": r.refunded_amount, "created_at": rfc3339(r.created_at),
            "qr_payload": qr_payload(r)}


def qr_payload(r: PayNowRequest) -> str:
    """The checkout's PayNow QR: pay SecurePay this exact amount, for this payment."""
    expires = r.expires_at.astimezone(transfers.SINGAPORE).date()
    return sgqr.build(sgqr.UEN, transfers.collecting_uen(), r.merchant_name, amount=r.amount,
                      reference=r.reference, editable=False, expires=expires)


def open_by_reference(reference: str) -> str | None:
    """The request a scanned checkout QR pays: the payment's newest live one."""
    found = (PayNowRequest.objects.filter(reference=reference,
                                          status__in=[PayNowRequest.Status.OPEN,
                                                      PayNowRequest.Status.PAID])
             .order_by("-created_at", "-id").first())
    return _expire_if_due(found).request_id if found else None


def parse_create(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_request", "Body must be a JSON object.")
    for name in sorted(FIELDS):
        if name not in body:
            raise ApiError(400, "missing_field", f"'{name}' is required.", name)
    for name in body:
        if name not in FIELDS:
            raise ApiError(400, "invalid_field", f"Unknown field '{name}'.", name)
    if not PAYMENT_ID.match(str(body["payment_id"])):
        raise ApiError(400, "invalid_field", "'payment_id' must be a pay_ ID.", "payment_id")
    if not MERCHANT_ID.match(str(body["merchant_id"])):
        raise ApiError(400, "invalid_field", "'merchant_id' must be a mer_ ID.", "merchant_id")
    name = body["merchant_name"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ApiError(400, "invalid_field", "'merchant_name' must be 1 to 120 characters.",
                       "merchant_name")
    if not isinstance(body["reference"], str) or not REFERENCE.match(body["reference"]):
        raise ApiError(400, "invalid_field", "'reference' is not a payment reference.",
                       "reference")
    if not is_integer(body["amount"]) or not 1 <= body["amount"] <= 1_000_000:
        raise ApiError(400, "invalid_field", "'amount' must be 1 to 1000000 cents.", "amount")
    if body["currency"] != "SGD":
        raise ApiError(400, "currency_not_supported", "PayNow is in SGD only.", "currency")
    if type(body["livemode"]) is not bool:
        raise ApiError(400, "invalid_field", "'livemode' must be true or false.", "livemode")
    expires = (parse_datetime(body["expires_at"]) if isinstance(body["expires_at"], str)
               else None)
    if expires is None or expires.tzinfo is None or expires <= timezone.now():
        raise ApiError(400, "invalid_field", "'expires_at' must be a time in the future.",
                       "expires_at")
    return {**body, "merchant_name": " ".join(name.split()), "expires_at": expires}


def create(body: dict) -> tuple[PayNowRequest, bool]:
    """(request, created). The payment's live request if it has one, else a new one."""
    for _ in range(3):
        live = PayNowRequest.objects.filter(
            payment_id=body["payment_id"],
            status__in=[PayNowRequest.Status.OPEN, PayNowRequest.Status.PAID]).first()
        if live is not None:
            if (live.merchant_id, live.amount) != (body["merchant_id"], body["amount"]):
                raise ApiError(409, "paynow_conflict", "This payment already has a PayNow "
                               "request for another amount.", "payment_id")
            return _expire_if_due(live), False
        try:
            with transaction.atomic():
                return PayNowRequest.objects.create(
                    request_id=new_id("pnr"), payment_id=body["payment_id"],
                    merchant_id=body["merchant_id"], merchant_name=body["merchant_name"],
                    reference=body["reference"], amount=body["amount"],
                    livemode=body["livemode"], expires_at=body["expires_at"]), True
        except IntegrityError:
            continue  # another request for this payment won the race: return that one
    raise ApiError(503, "service_unavailable", "Could not make the PayNow request; try again.")


def _get(request_id: str, lock: bool = False) -> PayNowRequest:
    if not REQUEST_ID.match(request_id or ""):
        raise ApiError(404, "not_found", "There is no such PayNow request.")
    rows = PayNowRequest.objects.select_for_update() if lock else PayNowRequest.objects
    found = rows.filter(request_id=request_id).first()
    if found is None:
        raise ApiError(404, "not_found", "There is no such PayNow request.")
    return found


def _expire_if_due(r: PayNowRequest, now: datetime | None = None) -> PayNowRequest:
    now = now or timezone.now()
    if r.status == PayNowRequest.Status.OPEN and now >= r.expires_at:
        PayNowRequest.objects.filter(pk=r.pk, status=PayNowRequest.Status.OPEN).update(
            status=PayNowRequest.Status.EXPIRED)
        r.refresh_from_db()
    return r


def get(request_id: str) -> PayNowRequest:
    return _expire_if_due(_get(request_id))


def cancel(request_id: str) -> PayNowRequest:
    """Stop an open request. A paid one stays paid (the gateway then finishes the payment);
    an expired or cancelled one is answered as it is."""
    with transaction.atomic():
        r = _get(request_id, lock=True)
        if r.status == PayNowRequest.Status.OPEN:
            r.status = (PayNowRequest.Status.EXPIRED if timezone.now() >= r.expires_at
                        else PayNowRequest.Status.CANCELLED)
            r.save(update_fields=["status"])
    return r


def return_unused(request_id: str) -> PayNowRequest:
    """Send a paid request's money back when the gateway will not take the payment (it was
    blocked after the shopper paid). Once; never for a request an authorisation used."""
    with transaction.atomic():
        r = _get(request_id, lock=True)
        if r.status != PayNowRequest.Status.PAID:
            raise ApiError(409, "paynow_not_paid", "Only a paid request can be returned.")
        if r.operation_id is not None:
            raise ApiError(409, "paynow_used", "This payment went through: refund it instead.")
        if r.refunded_amount < r.amount:
            _credit(r, r.amount - r.refunded_amount, "PayNow returned")
    return r


def _credit(r: PayNowRequest, amount: int, words: str) -> None:
    """Money back to the payer (caller holds the request's lock, in a transaction)."""
    account = BankAccount.objects.select_for_update().get(pk=r.payer_id)
    account.balance += amount
    account.save(update_fields=["balance"])
    BankTransaction.objects.create(
        account=account, kind=BankTransaction.Kind.PAYNOW_REFUND,
        reference=cards.new_reference(), amount=amount, balance_after=account.balance,
        posted_at=timezone.now(), livemode=r.livemode, original=r.debit,
        description=f"{words}: {r.merchant_name}"[:140])
    r.refunded_amount += amount
    r.save(update_fields=["refunded_amount"])


# ---- the acquirer's side: an authorisation paid by PayNow ---------------------------------

def use_for_authorisation(body: dict) -> str:
    """Inside the caller's transaction: '' and the request marked as used by this operation,
    or the decline reason. `body` is a parsed /sim/authorise with `paynow`."""
    r = (PayNowRequest.objects.select_for_update()
         .filter(request_id=body["paynow"]["request_id"]).first())
    if (r is None or r.status != PayNowRequest.Status.PAID or r.operation_id is not None
            or r.refunded_amount
            or (r.payment_id, r.merchant_id, r.amount)
            != (body["payment_id"], body["merchant_id"], body["amount"])):
        return NOT_PAID
    r.operation_id = body["operation_id"]
    r.save(update_fields=["operation_id"])
    return ""


def give_back(authorisation_operation_id: str, amount: int, words: str) -> None:
    """A refund or cancel of a PayNow authorisation: the money goes back to the payer, in the
    caller's transaction. Nothing for a card authorisation."""
    r = (PayNowRequest.objects.select_for_update()
         .filter(operation_id=authorisation_operation_id).first())
    if r is not None and r.payer_id is not None:
        _credit(r, min(amount, r.amount - r.refunded_amount), words)


def is_paynow(authorisation_operation_id: str) -> bool:
    return PayNowRequest.objects.filter(operation_id=authorisation_operation_id).exists()


# ---- the shopper's side (/bank/api/paynow) ------------------------------------------------

def public_dict(r: PayNowRequest, account: BankAccount | None = None) -> dict:
    """What the bank's page shows before and after paying: the shop, never its IDs."""
    return {"object": "paynow_request", "request_id": r.request_id, "shop": r.merchant_name,
            "reference": r.reference, "amount": r.amount, "currency": "SGD",
            "status": r.status, "expires_at": rfc3339(r.expires_at),
            "paid_at": rfc3339(r.paid_at),
            "paid_by_you": bool(account and r.payer_id == account.pk)}


def pay(account: BankAccount, request_id: str) -> PayNowRequest:
    """The signed-in account holder pays the request from their account, once."""
    error = None
    with transaction.atomic():
        r = _get(request_id, lock=True)
        now = timezone.now()
        if r.status == PayNowRequest.Status.PAID:
            if r.payer_id == account.pk:
                return r  # a double tap: already paid by you
            raise ApiError(409, "already_paid", "This QR code has already been paid.")
        if r.status == PayNowRequest.Status.OPEN and now >= r.expires_at:
            r.status = PayNowRequest.Status.EXPIRED
            r.save(update_fields=["status"])
        if r.status == PayNowRequest.Status.EXPIRED:
            error = ApiError(409, "request_expired", "This QR code has expired. Go back to "
                             "the shop's checkout to pay.")
        elif r.status == PayNowRequest.Status.CANCELLED:
            error = ApiError(409, "request_cancelled", "The shop's checkout stopped this "
                             "PayNow payment. Nothing was taken.")
        else:
            holder = BankAccount.objects.select_for_update().get(pk=account.pk)
            if r.amount > cards.available(holder):
                raise ApiError(400, "insufficient_funds", "There is not enough money in your "
                               "account. Add money first.", "amount")
            holder.balance -= r.amount
            holder.save(update_fields=["balance"])
            r.debit = BankTransaction.objects.create(
                account=holder, kind=BankTransaction.Kind.PAYNOW_PAYMENT,
                reference=cards.new_reference(), amount=-r.amount,
                balance_after=holder.balance, posted_at=now, livemode=r.livemode,
                description=f"PayNow to {r.merchant_name}"[:140])
            r.status, r.payer, r.paid_at = PayNowRequest.Status.PAID, holder, now
            r.save(update_fields=["status", "payer", "debit", "paid_at"])
    if error is not None:
        raise error
    return r
