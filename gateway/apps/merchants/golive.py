"""Going live, the personal seller's identity check, and moving up to a business (v2 small-
merchant revision, docs/v2/SIGN-UP.md).

* `verify_identity()`: a personal seller confirms who they are with Singpass Myinfo. This is
  simulated: the dashboard shows the Myinfo notice, the seller agrees, and the sandbox takes
  the NRIC and name a real Myinfo would return. Only the name, a masked NRIC (S****567D) and a
  keyed digest are kept; the name becomes the name shoppers see at checkout and on receipts.
* `submit_go_live()`: the payout account, and the UEN for a business, sent once for an
  administrator to check. Payouts only go to Kopi Bank: the gateway asks the bank to confirm
  the account first (it exists, it is personal for a personal seller and business for a
  business, the name matches, and a business account is under the UEN given). A personal
  seller's account must also be in their own name, as Singpass gave it.
* `set_payout_account()`: add or change the payout account at any time, confirmed the same
  way. The merchant's operators are told by email.
* `submit_upgrade()`: a personal seller moves up to a business. Before it is live this happens
  at once; once it is live an administrator checks the UEN first. Either way it is the same
  merchant, so its payments, links and balance stay.
* `decide()`: an administrator approves or rejects a pending request; the merchant's operators
  are told by email.
"""
import re

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.accounts import mail
from apps.accounts.models import StaffAccount
from apps.audit.models import AuditEvent
from apps.audit.models import record as audit
from apps.common import crypto
from apps.common.errors import ApiError, invalid
from apps.common.throttling import counter_lock
from apps.merchants.models import LiveApplication, Merchant
from apps.merchants.registration import UEN_PATTERN

# The wording the seller agrees to before the (simulated) Myinfo step; its version is kept
# with the result, as PDPA consent needs. Change the version whenever the wording changes.
IDENTITY_NOTICE_VERSION = "2026-12-17"
IDENTITY_NOTICE = (
    "SecurePay will get your full name and NRIC number from Singpass Myinfo to confirm who "
    "you are. Your full name as on your NRIC is shown to shoppers at checkout and on "
    "receipts, because a seller with no registered business must trade under their own "
    "name. We keep your name and only a masked NRIC (for example S****567D), never the full "
    "number. Payouts can only go to a bank account in this name.")

NRIC_PATTERN = re.compile(r"^[STFGM]\d{7}[A-Z]$")
WEIGHTS = (2, 7, 6, 5, 4, 3, 2)
CHECK_LETTERS = {"ST": "JZIHGFEDCBA", "FG": "XWUTRQPNMLK", "M": "KLJNPQRTUWX"}
ACCOUNT_NUMBER = re.compile(r"^\d{6,17}$")
PAYOUT_BANK = "Kopi Bank"  # v2: the one bank SecurePay pays out to


def nric_valid(nric: str) -> bool:
    """Format and check letter of a Singapore NRIC or FIN."""
    if not NRIC_PATTERN.match(nric):
        return False
    prefix, digits, letter = nric[0], nric[1:8], nric[8]
    total = sum(int(d) * w for d, w in zip(digits, WEIGHTS, strict=True))
    if prefix in "TG":
        total += 4
    elif prefix == "M":
        total += 3
    remainder = total % 11
    if prefix in "ST":
        return CHECK_LETTERS["ST"][remainder] == letter
    if prefix in "FG":
        return CHECK_LETTERS["FG"][remainder] == letter
    return CHECK_LETTERS["M"][10 - remainder] == letter


def mask_nric(nric: str) -> str:
    return f"{nric[0]}****{nric[5:]}"


def nric_digest(nric: str) -> str:
    return salted_hmac("securepay.merchants.identity", nric, algorithm="sha256").hexdigest()


def same_name(a: str, b: str) -> bool:
    """Names match ignoring case, spacing and punctuation ("TAN AH KOW" = "Tan Ah-Kow")."""
    def key(s):
        return re.sub(r"[^a-z0-9]", "", s.lower())
    return bool(key(a)) and key(a) == key(b)


def _text(body: dict, field: str, label: str, max_length: int, required=True) -> str:
    value = body.get(field)
    if value in (None, "") and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise invalid("missing_field", f"Enter the {label}.", param=field)
    value = " ".join(value.split())
    if len(value) > max_length:
        raise invalid("invalid_field", f"The {label} can be up to {max_length} characters.",
                      param=field)
    return value


def _uen(body: dict, required: bool) -> str:
    uen = _text(body, "registration_number", "UEN", 12, required=required)
    uen = uen.upper().replace(" ", "")
    if uen and not UEN_PATTERN.match(uen):
        raise invalid("invalid_field", "Enter a valid UEN, for example 202612345K.",
                      param="registration_number")
    return uen


def _website(body: dict) -> str:
    """Optional. A social media page counts, so any https:// or http:// address does."""
    website = _text(body, "website", "website or social media page", 300, required=False)
    if website:
        try:
            URLValidator(schemes=["https", "http"])(website)
        except ValidationError:
            raise invalid("invalid_field", "Enter the address starting with https://.",
                          param="website") from None
    return website


def _bank(body: dict) -> dict:
    """The payout account as typed: Kopi Bank (the only payout bank), name and number."""
    bank = body.get("bank")
    if bank not in (None, "") and (not isinstance(bank, str)
                                   or bank.strip().lower() != PAYOUT_BANK.lower()):
        raise invalid("invalid_field", "Payouts go to a Kopi Bank account.", param="bank")
    name = _text(body, "account_name", "name on the account", 120)
    number = body.get("account_number")
    number = re.sub(r"[\s-]", "", number) if isinstance(number, str) else ""
    if not ACCOUNT_NUMBER.match(number):
        raise invalid("invalid_field", "Enter the Kopi Bank account number, for example "
                      "123-45678-9.", param="account_number")
    return {"bank": PAYOUT_BANK, "account_name": name, "account_number": number}


def _count_check(merchant: Merchant) -> None:
    """At most PAYOUT_ACCOUNT_CHECKS_PER_HOUR Kopi Bank account checks per merchant an hour."""
    limit = settings.GATEWAY_RULES["PAYOUT_ACCOUNT_CHECKS_PER_HOUR"]
    key = f"payout-account-checks:{merchant.public_id}"
    with counter_lock(key):
        used = cache.get(key, 0)
        if used >= limit:
            raise ApiError(429, "too_many_account_checks", "You've checked several Kopi Bank "
                           "accounts in the last hour. Try again in an hour.")
        cache.set(key, used + 1, 3600)


def _confirm(account: dict, seller_type: str, registration_number: str = "", *,
             merchant: Merchant | None = None) -> dict:
    """Ask Kopi Bank whether payouts can go to this account; the fields to keep if so."""
    from apps.ledger import bank
    from apps.ledger.payouts import unavailable

    if merchant is not None:
        _count_check(merchant)
    try:
        answer = bank.verify(account["account_number"], account["account_name"],
                             registration_number)
    except bank.BankUnavailable:
        raise unavailable() from None
    if not answer["found"]:
        raise ApiError(422, "account_not_found", "Kopi Bank has no account with this "
                       "number. Check the number in the Kopi Bank app.",
                       param="account_number")
    if answer.get("account_type") != seller_type:
        if seller_type == Merchant.SellerType.PERSONAL:
            message = ("This is a Kopi Bank business account. As a personal seller, add "
                       "your personal account.")
        else:
            message = ("This is a Kopi Bank personal account. Payouts for a business go to "
                       "a Kopi Bank business account.")
        raise ApiError(422, "account_type_mismatch", message, param="account_number")
    if answer.get("name_matches") is not True:
        raise ApiError(422, "account_name_mismatch", "The name does not match the name on "
                       "this Kopi Bank account.", param="account_name")
    if registration_number and answer.get("registration_number_matches") is not True:
        raise ApiError(422, "account_uen_mismatch", "This Kopi Bank business account is "
                       "registered under a different UEN.", param="registration_number")
    number = account["account_number"]
    return {"bank": PAYOUT_BANK, "account_name": account["account_name"],
            "account_last4": number[-4:], "account_number_encrypted": crypto.encrypt(number),
            "account_verified_at": timezone.now()}


def _uen_taken(uen: str, merchant: Merchant) -> bool:
    return Merchant.objects.filter(registration_number=uen).exclude(pk=merchant.pk).exclude(
        status=Merchant.Status.REJECTED).exists()


def uen_taken_error() -> ApiError:
    return ApiError(409, "business_already_registered", "This business is already registered.",
                    param="registration_number")


def _audit(action, staff, merchant, target_type="merchant", target_id=None, request_id="",
           **details):
    audit(action, actor_type=AuditEvent.ActorType.STAFF, actor_id=staff.public_id,
          merchant_id=merchant.public_id, target_type=target_type,
          target_id=target_id or merchant.public_id, request_id=request_id, details=details)


def _locked(merchant_pk) -> Merchant:
    return Merchant.objects.select_for_update().get(pk=merchant_pk)


def pending(merchant: Merchant) -> LiveApplication | None:
    return merchant.live_applications.filter(status=LiveApplication.Status.PENDING).first()


def _need_active(merchant: Merchant) -> None:
    if not merchant.is_active_merchant:
        raise ApiError(409, "merchant_not_active", "This merchant account is not active.")


def verify_identity(staff, body: dict, request_id: str = "") -> Merchant:
    if body.get("consent") is not True:
        raise invalid("missing_field", "Agree to the notice to continue with Singpass.",
                      param="consent")
    nric = body.get("nric")
    nric = nric.strip().upper() if isinstance(nric, str) else ""
    if not nric_valid(nric):
        raise invalid("invalid_field", "Enter a valid NRIC or FIN, for example S1234567D.",
                      param="nric")
    name = _text(body, "name", "full name as on the NRIC", 120)
    with transaction.atomic():
        merchant = _locked(staff.merchant_id)
        _need_active(merchant)
        if not merchant.is_personal:
            raise ApiError(409, "not_personal_seller", "Only personal sellers confirm their "
                           "identity with Singpass.")
        if merchant.identity_verified_at is not None:
            raise ApiError(409, "identity_already_verified", "Your identity is already "
                           "confirmed.")
        merchant.identity_name = name
        merchant.identity_nric_masked = mask_nric(nric)
        merchant.identity_nric_digest = nric_digest(nric)
        merchant.identity_notice_version = IDENTITY_NOTICE_VERSION
        merchant.identity_verified_at = timezone.now()
        merchant.name = name  # shoppers see the seller's own name at checkout and on receipts
        try:
            with transaction.atomic():
                merchant.save()
        except IntegrityError:
            raise ApiError(409, "identity_already_used", "This NRIC already has a personal "
                           "seller account.", param="nric") from None
        _audit("merchant.identity_verified", staff, merchant, request_id=request_id,
               source="myinfo_simulated", nric=merchant.identity_nric_masked,
               notice_version=IDENTITY_NOTICE_VERSION)
    return merchant


def _new_application(merchant, staff, kind, seller_type, **fields) -> LiveApplication:
    application = LiveApplication(merchant=merchant, kind=kind, seller_type=seller_type,
                                  submitted_by=staff.public_id, **fields)
    try:
        with transaction.atomic():
            application.save()
    except IntegrityError:
        raise request_pending() from None
    return application


def request_pending() -> ApiError:
    return ApiError(409, "live_request_pending", "A request is already waiting for review.")


def _go_live_checks(merchant: Merchant, body: dict) -> tuple[dict, str, str]:
    """(account, website, uen) once the request may go ahead. Raises otherwise."""
    _need_active(merchant)
    if merchant.live_status == Merchant.LiveStatus.APPROVED:
        raise ApiError(409, "already_live", "This merchant is already live.")
    if pending(merchant):
        raise request_pending()
    if body.get("confirmed") is not True:
        raise invalid("missing_field", "Confirm that these details are correct.",
                      param="confirmed")
    account = _bank(body)
    website = _website(body)
    uen = ""
    if merchant.is_personal:
        if merchant.identity_verified_at is None:
            raise ApiError(409, "identity_not_verified", "Confirm your identity with "
                           "Singpass before you go live.")
        _own_name(account, merchant)
    else:
        uen = _uen(body, required=True)
        if _uen_taken(uen, merchant):
            raise uen_taken_error()
    return account, website, uen


def submit_go_live(staff, body: dict, request_id: str = "") -> LiveApplication:
    merchant = Merchant.objects.get(pk=staff.merchant_id)
    account, website, uen = _go_live_checks(merchant, body)
    seller_type = merchant.seller_type
    # Outside the lock: it calls the bank (up to 5 s), and every other write to the merchant
    # would wait for it. The checks run again under the lock below.
    bank = _confirm(account, seller_type, uen, merchant=merchant)
    with transaction.atomic():
        merchant = _locked(staff.merchant_id)
        if merchant.seller_type != seller_type:
            raise ApiError(409, "merchant_changed", "Your account changed. Try again.")
        _go_live_checks(merchant, body)
        application = _new_application(
            merchant, staff, LiveApplication.Kind.GO_LIVE, merchant.seller_type,
            business_name=merchant.name, registration_number=uen, website=website, **bank)
        merchant.live_status = Merchant.LiveStatus.PENDING
        merchant.live_status_reason = ""
        merchant.save(update_fields=["live_status", "live_status_reason", "updated_at"])
        _audit("merchant.go_live_requested", staff, merchant, target_type="live_application",
               target_id=application.public_id, request_id=request_id,
               seller_type=merchant.seller_type, registration_number=uen,
               account_last4=application.account_last4)
        mail.notify_administrators(
            f"go-live request: {merchant.name}",
            f"Hello,\n\n{merchant.name} ({merchant.get_seller_type_display().lower()} seller) "
            "asked to go live. Check its details and approve or reject the request at "
            f"{mail.dashboard_link('merchants')}.")
    return application


def _own_name(account: dict, merchant: Merchant) -> None:
    if not same_name(account["account_name"], merchant.identity_name):
        raise ApiError(422, "account_name_mismatch", "Payouts can only go to a Kopi Bank "
                       f"account in your own name, {merchant.identity_name}.",
                       param="account_name")


def set_payout_account(staff, body: dict, request_id: str = "") -> Merchant:
    """Add or change where payouts go, once Kopi Bank confirms the account (v2)."""
    account = _bank(body)
    merchant = Merchant.objects.get(pk=staff.merchant_id)
    _need_active(merchant)
    if pending(merchant):
        raise request_pending()
    seller_type = merchant.seller_type
    if merchant.is_personal:
        if merchant.identity_verified_at is None:
            raise ApiError(409, "identity_not_verified", "Confirm your identity with Singpass "
                           "before you add a payout account.")
        _own_name(account, merchant)
    uen = merchant.registration_number
    # Outside the lock: it calls the bank.
    confirmed = _confirm(account, seller_type, uen, merchant=merchant)
    with transaction.atomic():
        merchant = _locked(staff.merchant_id)
        _need_active(merchant)
        if merchant.seller_type != seller_type or merchant.registration_number != uen:
            raise ApiError(409, "merchant_changed", "Your account changed. Try again.")
        if pending(merchant):
            raise request_pending()
        previous = merchant.payout_account_last4
        merchant.payout_bank = confirmed["bank"]
        merchant.payout_account_name = confirmed["account_name"]
        merchant.payout_account_last4 = confirmed["account_last4"]
        merchant.payout_account_number_encrypted = confirmed["account_number_encrypted"]
        merchant.payout_account_verified_at = confirmed["account_verified_at"]
        merchant.save(update_fields=["payout_bank", "payout_account_name",
                                     "payout_account_last4", "payout_account_number_encrypted",
                                     "payout_account_verified_at", "updated_at"])
        _audit("merchant.payout_account_changed", staff, merchant, request_id=request_id,
               account_last4=merchant.payout_account_last4,
               previous_last4=previous or None)
        _tell_operators(
            merchant, "your payout account changed",
            f"Hello,\n\nPayouts for {merchant.name} now go to the Kopi Bank account ending "
            f"{merchant.payout_account_last4}. If you did not make this change, sign in at "
            f"{mail.dashboard_link('')} and change it back, then change your password.")
    return merchant


def submit_upgrade(staff, body: dict, request_id: str = "") -> Merchant:
    """Personal seller to business. Returns the merchant; the request, if one was needed,
    is its pending application."""
    name = _text(body, "business_name", "business name", 120)
    uen = _uen(body, required=True)
    website = _website(body)

    def checks(merchant):
        _need_active(merchant)
        if not merchant.is_personal:
            raise ApiError(409, "already_business", "This account is already a business.")
        if pending(merchant):
            raise request_pending()
        if _uen_taken(uen, merchant):
            raise uen_taken_error()

    merchant = Merchant.objects.get(pk=staff.merchant_id)
    checks(merchant)
    bank = None
    if merchant.live_status == Merchant.LiveStatus.APPROVED:
        # Live: an administrator checks the UEN and the business account first. Ask the bank
        # outside the lock (it can take seconds), then check everything again under it.
        bank = _confirm(_bank(body), Merchant.SellerType.BUSINESS, uen, merchant=merchant)
    with transaction.atomic():
        merchant = _locked(staff.merchant_id)
        checks(merchant)
        if (merchant.live_status == Merchant.LiveStatus.APPROVED) != (bank is not None):
            raise ApiError(409, "merchant_changed", "Your account changed. Try again.")
        if bank is None:
            # Still in test mode: nothing live depends on the details, so switch now and let
            # the go-live request check the UEN. The personal payout account cannot take a
            # business's payouts, so it goes; the business adds its own (review, 23 Dec 2026).
            merchant.seller_type = Merchant.SellerType.BUSINESS
            merchant.name = name
            merchant.registration_number = uen
            merchant.website = website or merchant.website
            merchant.payout_bank = merchant.payout_account_name = ""
            merchant.payout_account_last4 = merchant.payout_account_number_encrypted = ""
            merchant.payout_account_verified_at = None
            if merchant.live_status == Merchant.LiveStatus.REJECTED:
                merchant.live_status = Merchant.LiveStatus.NOT_STARTED
                merchant.live_status_reason = ""
            try:
                with transaction.atomic():
                    merchant.save()
            except IntegrityError:  # the same UEN saved by another merchant a moment ago
                raise uen_taken_error() from None
            _audit("merchant.upgraded", staff, merchant, request_id=request_id,
                   registration_number=uen, reviewed=False)
            return merchant
        application = _new_application(
            merchant, staff, LiveApplication.Kind.UPGRADE, Merchant.SellerType.BUSINESS,
            business_name=name, registration_number=uen, website=website, **bank)
        _audit("merchant.upgrade_requested", staff, merchant, target_type="live_application",
               target_id=application.public_id, request_id=request_id,
               registration_number=uen, account_last4=application.account_last4)
        mail.notify_administrators(
            f"business upgrade request: {merchant.name}",
            f"Hello,\n\n{merchant.name}, a live personal seller, asked to move up to a business "
            f"as {name} (UEN {uen}). Check the request at {mail.dashboard_link('merchants')}.")
    return merchant


def _tell_operators(merchant: Merchant, subject: str, body: str) -> None:
    addresses = set(StaffAccount.objects.filter(merchant=merchant)
                    .values_list("user__email", flat=True))
    if merchant.contact_email:
        addresses.add(merchant.contact_email)
    for address in sorted(a for a in addresses if a):
        mail.notice(address, subject, body)


def _copy_bank(merchant: Merchant, application: LiveApplication) -> list[str]:
    merchant.payout_bank = application.bank
    merchant.payout_account_name = application.account_name
    merchant.payout_account_last4 = application.account_last4
    merchant.payout_account_number_encrypted = application.account_number_encrypted
    merchant.payout_account_verified_at = application.account_verified_at
    return ["payout_bank", "payout_account_name", "payout_account_last4",
            "payout_account_number_encrypted", "payout_account_verified_at"]


def decide(staff, merchant_id: str, approve: bool, reason: str = "",
           request_id: str = "") -> Merchant:
    if not approve and not (isinstance(reason, str) and reason.strip()):
        raise invalid("missing_field", "Give a reason, so the merchant knows what to fix.",
                      param="reason")
    reason = " ".join(reason.split())[:200] if reason else ""
    from apps.common.errors import not_found

    with transaction.atomic():
        merchant = Merchant.objects.select_for_update().filter(public_id=merchant_id).first()
        if merchant is None:
            raise not_found()
        application = (merchant.live_applications.select_for_update()
                       .filter(status=LiveApplication.Status.PENDING).first())
        if application is None:
            raise ApiError(409, "no_live_request", "This merchant has no request waiting.")
        now = timezone.now()
        application.status = (LiveApplication.Status.APPROVED if approve
                              else LiveApplication.Status.REJECTED)
        application.reason = reason
        application.decided_by = staff.public_id
        application.decided_at = now
        application.save(update_fields=["status", "reason", "decided_by", "decided_at"])
        fields = ["updated_at"]
        upgrade = application.kind == LiveApplication.Kind.UPGRADE
        if approve:
            if application.registration_number:
                if _uen_taken(application.registration_number, merchant):
                    raise uen_taken_error()
                merchant.registration_number = application.registration_number
                fields.append("registration_number")
            if application.website:
                merchant.website = application.website
                fields.append("website")
            fields += _copy_bank(merchant, application)
            if upgrade:
                merchant.seller_type = Merchant.SellerType.BUSINESS
                merchant.name = application.business_name
                fields += ["seller_type", "name"]
            else:
                merchant.live_status = Merchant.LiveStatus.APPROVED
                merchant.live_status_reason = ""
                merchant.live_approved_at = now
                fields += ["live_status", "live_status_reason", "live_approved_at"]
        elif not upgrade:
            merchant.live_status = Merchant.LiveStatus.REJECTED
            merchant.live_status_reason = reason
            fields += ["live_status", "live_status_reason"]
        try:
            with transaction.atomic():
                merchant.save(update_fields=fields)
        except IntegrityError:
            raise uen_taken_error() from None
        action = ("upgrade" if upgrade else "go_live") + (".approved" if approve
                                                          else ".rejected")
        audit(f"merchant.{action}", actor_type=AuditEvent.ActorType.STAFF,
              actor_id=staff.public_id, merchant_id=merchant.public_id,
              target_type="live_application", target_id=application.public_id,
              request_id=request_id, details={"reason": reason} if reason else {})
        link = mail.dashboard_link("")
        if approve and upgrade:
            body = (f"Hello,\n\n{merchant.name} is now a business account on SecurePay. Your "
                    "payments, links and balance are all still there, and you can now use "
                    f"API keys and webhooks. Sign in at {link}.")
            subject = "you are now a business account"
        elif approve:
            body = (f"Hello,\n\n{merchant.name} can now take live payments. Switch the "
                    f"dashboard to live mode and share your links at {link}.")
            subject = "you are live"
        else:
            body = (f"Hello,\n\nYour request for {merchant.name} was not approved: {reason}\n\n"
                    f"Correct the details and send it again at {link}.")
            subject = "your request needs changes"
        _tell_operators(merchant, subject, body)  # queued in this transaction
    return merchant


def application_to_dict(application: LiveApplication | None) -> dict | None:
    if application is None:
        return None
    from apps.common.timefmt import rfc3339

    return {
        "id": application.public_id, "kind": application.kind,
        "seller_type": application.seller_type, "status": application.status,
        "business_name": application.business_name,
        "registration_number": application.registration_number or None,
        "website": application.website or None,
        "bank": application.bank, "account_name": application.account_name,
        "account_last4": application.account_last4,
        "reason": application.reason or None,
        "created_at": rfc3339(application.created_at),
        "decided_at": rfc3339(application.decided_at),
    }


# ----------------------------------------------------------------- getting-started checklist

def _has_links(merchant: Merchant) -> bool | None:
    """Whether the merchant made a payment link; None while payment links are not built."""
    from django.apps import apps

    try:
        model = apps.get_model("links", "PaymentLink")
    except LookupError:
        return None
    return model.objects.filter(merchant=merchant, kind="link").exists()


def checklist(merchant: Merchant) -> dict:
    from apps.payments.models import Payment

    links = _has_links(merchant)
    paid = Payment.objects.filter(merchant=merchant, livemode=False,
                                  status__in=["authorised", "captured"]).exists()
    steps = [
        {"key": "verify_email",
         "done": merchant.email_verified_at is not None or not merchant.self_registered},
        {"key": "create_link", "done": bool(links), "available": links is not None},
        {"key": "test_payment", "done": paid},
        {"key": "share_link", "done": merchant.link_shared_at is not None},
        {"key": "go_live", "done": merchant.live_status == Merchant.LiveStatus.APPROVED},
    ]
    return {"steps": steps, "complete": all(s["done"] for s in steps),
            "dismissed": merchant.checklist_dismissed_at is not None}


def mark_checklist(staff, action: str, request_id: str = "") -> Merchant:
    fields = {"shared": "link_shared_at", "dismiss": "checklist_dismissed_at",
              "show": "checklist_dismissed_at"}
    if action not in fields:
        raise invalid("invalid_field", "'action' must be shared, dismiss or show.",
                      param="action")
    with transaction.atomic():
        merchant = _locked(staff.merchant_id)
        value = None if action == "show" else timezone.now()
        field = fields[action]
        if action == "shared" and merchant.link_shared_at is not None:
            return merchant
        setattr(merchant, field, value)
        merchant.save(update_fields=[field, "updated_at"])
        _audit(f"merchant.checklist_{action}", staff, merchant, request_id=request_id)
    return merchant
