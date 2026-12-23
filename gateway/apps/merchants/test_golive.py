"""v2 small-merchant revision (docs/v2/SIGN-UP.md): go-live, the personal seller tier, moving
up to a business, and the getting-started checklist."""
from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.common.errors import ApiError
from apps.ledger import payouts, posting
from apps.ledger.models import LedgerAccount
from apps.merchants import golive, tiers
from apps.merchants.models import ApiKey, LiveApplication, Merchant
from apps.merchants.test_registration import (
    PASSWORD,
    csrf_client,
    emails_to,
    post,
    sign_in,
    verify_token,
)
from apps.payments.models import Payment
from apps.payments.views import validate_create
from apps.refunds.tests import captured_payment
from conftest import valid_body

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

NRIC = "S1234567D"  # a valid check letter; a Myinfo test persona
OTHER_NRIC = "T0123456G"
BANK = {"bank": "Kopi Bank", "account_number": "123-45678-9"}  # Tan Mei Ling's, personal
KOPI_CORNER = "300-05312-3"  # Kopi Corner Pte. Ltd., business, UEN 53123456A
KOPI_CORNER_2 = "300-05312-4"  # Kopi Corner, business, UEN 53123457A
BAKES = "400-01234-5"  # Mei Ling Bakes Pte. Ltd., business, UEN 202612345K


@pytest.fixture(autouse=True)
def kopi_bank(fake_sim):
    """v2: the Kopi Bank accounts these sellers opened themselves."""
    fake_sim.bank_accounts.update({
        "123456789": {"kind": "personal", "name": "Tan Mei Ling"},
        "300053123": {"kind": "business", "name": "Kopi Corner Pte. Ltd.", "uen": "53123456A"},
        "300053124": {"kind": "business", "name": "Kopi Corner", "uen": "53123457A"},
        "400012345": {"kind": "business", "name": "Mei Ling Bakes Pte. Ltd.",
                      "uen": "202612345K"}})
    return fake_sim


@pytest.fixture
def admin(staff_client):
    return staff_client("administrator")


def signed_up(email, seller_type="business", name="Kopi Corner"):
    """Sign up, verify the email and sign in. Returns the operator's client."""
    r = post(csrf_client(), "/register", {"seller_type": seller_type, "business_name": name,
                                          "email": email, "password": PASSWORD})
    assert r.status_code == 202, r.content
    assert post(csrf_client(), "/register/verify",
                {"token": verify_token(email)}).status_code == 200
    return sign_in(email)


@pytest.fixture
def personal():
    return signed_up("meiling@home.example", "personal", "Mei Ling")


def own(client):
    return client.get("/internal/merchant").json()


def verify_identity(client, nric=NRIC, name="TAN MEI LING", consent=True):
    return post(client, "/merchant/identity", {"consent": consent, "nric": nric, "name": name})


# --- NRIC checks ----------------------------------------------------------------------------

@pytest.mark.parametrize(("nric", "ok"), [
    ("S1234567D", True), ("T0123456G", True), ("F1234567N", True), ("G1234567X", True),
    ("S1234567A", False), ("S123456D", False), ("X1234567D", False), ("s1234567d", False),
])
def test_nric_check_letter(nric, ok):
    assert golive.nric_valid(nric) is ok


def test_nric_is_masked_and_digest_is_keyed():
    assert golive.mask_nric(NRIC) == "S****567D"
    assert golive.nric_digest(NRIC) != golive.nric_digest(OTHER_NRIC)
    assert NRIC not in golive.nric_digest(NRIC)


# --- personal seller: identity, no API, go-live ---------------------------------------------

def test_personal_seller_has_no_api_keys_or_webhooks(personal):
    data = own(personal)
    assert data["seller_type"] == "personal" and data["can_use_api"] is False
    assert data["can_generate_key"] is False
    assert data["identity"] == {"verified": False, "name": None, "nric": None,
                                "verified_at": None}
    for path, body in [("/merchant/api-key", {}), ("/merchant/api-key", {"mode": "live"}),
                       ("/merchant/webhook", {"webhook_url": "https://hooks.example/x"})]:
        r = post(personal, path, body)
        assert r.status_code == 409 and r.json()["error"]["code"] == "personal_seller_no_api"


def test_identity_needs_consent_and_a_valid_nric(personal):
    notice = personal.get("/internal/merchant/identity").json()
    assert "NRIC" in notice["notice"] and notice["notice_version"]
    r = verify_identity(personal, consent=False)
    assert r.status_code == 400 and r.json()["error"]["param"] == "consent"
    r = verify_identity(personal, nric="S1234567A")
    assert r.status_code == 400 and r.json()["error"]["param"] == "nric"
    assert not Merchant.objects.get().identity_verified_at


def test_identity_keeps_only_a_masked_nric_and_shows_the_nric_name(personal):
    r = verify_identity(personal)
    assert r.status_code == 200, r.content
    assert r.json()["identity"]["nric"] == "S****567D" and r.json()["name"] == "TAN MEI LING"
    merchant = Merchant.objects.get()
    assert merchant.name == "TAN MEI LING"  # what shoppers see at checkout and on receipts
    stored = " ".join(str(v) for v in Merchant.objects.values().get().values())
    assert NRIC not in stored
    event = AuditEvent.objects.get(action="merchant.identity_verified")
    assert event.details["nric"] == "S****567D" and NRIC not in str(event.details)
    assert event.details["notice_version"] == golive.IDENTITY_NOTICE_VERSION
    again = verify_identity(personal)
    assert again.status_code == 409 and again.json()["error"]["code"] == \
        "identity_already_verified"


def test_one_personal_seller_account_per_person(personal):
    assert verify_identity(personal).status_code == 200
    second = signed_up("second@home.example", "personal", "Mei Ling again")
    r = verify_identity(second)
    assert r.status_code == 409 and r.json()["error"]["code"] == "identity_already_used"


def test_business_does_not_verify_identity_with_singpass():
    client = signed_up("ops@kopi.example")
    r = verify_identity(client)
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_personal_seller"


def go_live(client, **over):
    return post(client, "/merchant/go-live", {**BANK, "confirmed": True, **over})


def test_personal_seller_goes_live_with_an_account_in_their_own_name(personal, admin):
    r = go_live(personal, account_name="Tan Mei Ling")
    assert r.status_code == 409 and r.json()["error"]["code"] == "identity_not_verified"
    verify_identity(personal)
    r = go_live(personal, account_name="Mei Ling Bakes")
    assert r.status_code == 422 and r.json()["error"]["code"] == "account_name_mismatch"
    r = go_live(personal, account_name="tan mei-ling")
    assert r.status_code == 202, r.content
    assert r.json()["live_status"] == "pending"
    assert r.json()["pending_request"]["account_last4"] == "6789"
    assert "12345" not in str(r.json())
    assert emails_to(admin.account.email, "go-live request")
    again = go_live(personal, account_name="Tan Mei Ling")
    assert again.status_code == 409 and again.json()["error"]["code"] == "live_request_pending"

    merchant = Merchant.objects.get()
    listed = {m["id"]: m for m in admin.get("/internal/merchants").json()["data"]}
    request = listed[merchant.public_id]["pending_request"]
    assert request["kind"] == "go_live" and request["account_last4"] == "6789"
    assert listed[merchant.public_id]["identity"]["nric"] == "S****567D"

    r = post(admin, f"/merchants/{merchant.public_id}/live/approve")
    assert r.status_code == 200, r.content
    assert r.json()["live_status"] == "approved" and r.json()["pending_request"] is None
    merchant.refresh_from_db()
    assert merchant.can_go_live and merchant.payout_account_last4 == "6789"
    assert merchant.live_approved_at is not None
    account = own(personal)["payout_account"]
    assert (account["bank"], account["account_name"], account["account_last4"],
            account["verified"]) == ("Kopi Bank", "tan mei-ling", "6789", True)
    assert emails_to("meiling@home.example", "you are live")
    # Still no API after going live: links and QR only.
    assert post(personal, "/merchant/api-key", {"mode": "live"}).status_code == 409


def test_go_live_needs_confirmation_and_a_valid_account(personal):
    verify_identity(personal)
    r = go_live(personal, account_name="Tan Mei Ling", confirmed=False)
    assert r.status_code == 400 and r.json()["error"]["param"] == "confirmed"
    r = go_live(personal, account_name="Tan Mei Ling", account_number="12ab")
    assert r.status_code == 400 and r.json()["error"]["param"] == "account_number"
    assert not LiveApplication.objects.exists()


# --- business go-live -----------------------------------------------------------------------

def test_business_go_live_needs_a_uen_that_is_free(admin, shop):
    Merchant.objects.filter(pk=shop.merchant.pk).update(registration_number="202612345K")
    client = signed_up("ops@kopi.example")
    r = go_live(client, account_name="Kopi Corner Pte. Ltd.", account_number=KOPI_CORNER)
    assert r.status_code == 400 and r.json()["error"]["param"] == "registration_number"
    r = go_live(client, account_name="Kopi Corner Pte. Ltd.", account_number=KOPI_CORNER,
                registration_number="202612345K")
    assert r.status_code == 409 and r.json()["error"]["code"] == "business_already_registered"
    r = go_live(client, account_name="Kopi Corner Pte. Ltd.", registration_number="53123456A",
                account_number=KOPI_CORNER, website="https://instagram.com/kopicorner")
    assert r.status_code == 202, r.content
    merchant = Merchant.objects.get(contact_email="ops@kopi.example")
    assert merchant.registration_number == ""  # copied only once approved
    post(admin, f"/merchants/{merchant.public_id}/live/approve")
    merchant.refresh_from_db()
    assert merchant.registration_number == "53123456A"
    assert merchant.website == "https://instagram.com/kopicorner"


def test_rejection_needs_a_reason_and_the_merchant_can_ask_again(admin):
    client = signed_up("ops@kopi.example")
    assert go_live(client, account_name="Kopi Corner Pte Ltd", registration_number="53123456A",
                   account_number=KOPI_CORNER).status_code == 202
    merchant = Merchant.objects.get(contact_email="ops@kopi.example")
    r = post(admin, f"/merchants/{merchant.public_id}/live/reject", {"reason": " "})
    assert r.status_code == 400
    r = post(admin, f"/merchants/{merchant.public_id}/live/reject",
             {"reason": "The UEN belongs to another business"})
    assert r.status_code == 200 and r.json()["live_status"] == "rejected"
    (notice,) = emails_to("ops@kopi.example", "needs changes")
    assert "belongs to another business" in notice.body
    assert own(client)["live_status_reason"] == "The UEN belongs to another business"
    assert go_live(client, account_name="Kopi Corner", account_number=KOPI_CORNER_2,
                   registration_number="53123457A").status_code == 202
    r = post(admin, f"/merchants/{merchant.public_id}/live/approve")
    assert r.json()["live_status"] == "approved"
    r = post(admin, f"/merchants/{merchant.public_id}/live/approve")
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_live_request"
    assert post(admin, "/merchants/mer_nope/live/approve").status_code == 404


def test_merchant_already_live_cannot_ask_again(staff_client, shop):
    operator = staff_client("merchant_operator", merchant=shop.merchant)
    r = go_live(operator, account_name="Demo Shop", registration_number="53123456A")
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_live"


def test_operators_and_administrators_keep_to_their_own_pages(staff_client, shop, admin):
    operator = staff_client("merchant_operator", merchant=shop.merchant)
    assert post(operator, f"/merchants/{shop.merchant.public_id}/live/approve").status_code \
        == 403
    assert post(admin, "/merchant/go-live", {}).status_code == 403
    assert post(admin, "/merchant/checklist", {"action": "dismiss"}).status_code == 403


# --- live mode gate -------------------------------------------------------------------------

def test_live_payments_wait_for_go_live(make_merchant):
    shop = make_merchant(live_status=Merchant.LiveStatus.NOT_STARTED)
    fields = validate_create(valid_body(), shop.merchant)
    with pytest.raises(ApiError) as err:
        Payment.create_for_merchant(shop.merchant, livemode=True, **fields)
    assert err.value.code == "merchant_not_live"
    assert Payment.create_for_merchant(shop.merchant, livemode=False, **fields).pk
    # A live key, from before a go-live was taken back, is refused on the API.
    _, live_key = ApiKey.issue(shop.merchant, livemode=True)
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {live_key}")
    r = api.post("/v1/payments", valid_body(), format="json",
                 headers={"Idempotency-Key": "live-1"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "merchant_not_live"


# --- personal seller limits -----------------------------------------------------------------

def live_payment(merchant, amount):
    fields = validate_create(valid_body(amount=amount), merchant)
    return Payment.create_for_merchant(merchant, livemode=True, **fields)


def test_personal_seller_monthly_cap(make_merchant, settings):
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "PERSONAL_SELLER_MONTHLY_CAP_CENTS": 10_000}
    seller = make_merchant(seller_type=Merchant.SellerType.PERSONAL).merchant
    paid = live_payment(seller, 6000)
    Payment.objects.filter(pk=paid.pk).update(status="captured")
    declined = live_payment(seller, 3000)
    Payment.objects.filter(pk=declined.pk).update(status="declined")  # does not count
    last_month = live_payment(seller, 3000)
    Payment.objects.filter(pk=last_month.pk).update(
        status="captured", created_at=tiers.month_start() - timedelta(minutes=1))
    assert tiers.month_total(seller) == 6000
    last = live_payment(seller, 4000)  # exactly the cap
    Payment.objects.filter(pk=last.pk).update(status="authorised")
    with pytest.raises(ApiError) as err:
        live_payment(seller, 50)
    assert err.value.code == "monthly_limit_reached" and "S$0.00 is left" in err.value.message
    # Test mode has no cap.
    fields = validate_create(valid_body(amount=50_000), seller)
    assert Payment.create_for_merchant(seller, livemode=False, **fields).pk
    assert tiers.limits(seller)["left_this_month"] == 0


def test_personal_seller_cap_is_two_thousand_dollars(make_merchant):
    # The team set S$2,000 a month (17 Dec 2026); the payout wait is still a placeholder.
    seller = make_merchant(seller_type=Merchant.SellerType.PERSONAL).merchant
    assert tiers.monthly_cap() == 200_000
    assert tiers.limits(seller)["monthly_cap"] == 200_000
    paid = live_payment(seller, 199_950)
    Payment.objects.filter(pk=paid.pk).update(status="captured")  # unpaid ones do not count
    with pytest.raises(ApiError) as err:
        live_payment(seller, 100)
    assert err.value.code == "monthly_limit_reached" and "S$0.50 is left" in err.value.message


def test_business_has_no_monthly_cap(make_merchant, settings):
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "PERSONAL_SELLER_MONTHLY_CAP_CENTS": 100}
    shop = make_merchant().merchant
    assert live_payment(shop, 4590).pk
    assert tiers.limits(shop) is None


def test_month_starts_at_midnight_in_singapore():
    start = tiers.month_start(datetime(2027, 3, 1, 15, 59, tzinfo=UTC))
    assert start.isoformat() == "2027-03-01T00:00:00+08:00"
    start = tiers.month_start(datetime(2027, 2, 28, 16, 0, tzinfo=UTC))
    assert start.isoformat() == "2027-03-01T00:00:00+08:00"


def test_personal_seller_payout_waits(shop, fake_sim, settings,
                                      django_capture_on_commit_callbacks):
    payment = captured_payment(shop)
    Merchant.objects.filter(pk=shop.merchant.pk).update(seller_type="personal")
    shop.merchant.refresh_from_db()
    assert payouts.wait_days(shop.merchant) == tiers.payout_wait_days() > 0
    available = posting.account(LedgerAccount.Kind.MERCHANT_AVAILABLE, shop.merchant, "SGD")
    assert payouts.held_for_wait(available, shop.merchant) > 0
    with pytest.raises(ApiError) as err:
        payouts.create(shop.merchant, 100, actor_type="staff", actor_id="stf_x")
    assert err.value.code == "insufficient_balance" and "waits" in err.value.message
    later = payment.captured_at + timedelta(days=tiers.payout_wait_days(), seconds=1)
    assert payouts.held_for_wait(available, shop.merchant, now=later) == 0
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "PAYOUT_WAIT_DAYS": {"business": 0, "personal": 0}}
    with django_capture_on_commit_callbacks(execute=True):
        assert payouts.create(shop.merchant, 100, actor_type="staff", actor_id="stf_x").pk


# --- moving up to a business ----------------------------------------------------------------

def upgrade(client, **over):
    return post(client, "/merchant/upgrade", {"business_name": "Mei Ling Bakes Pte. Ltd.",
                                              "registration_number": "202612345K",
                                              "account_name": "Mei Ling Bakes Pte. Ltd.",
                                              "account_number": BAKES, **over})


def test_upgrade_before_going_live_happens_at_once(personal):
    r = upgrade(personal)
    assert r.status_code == 200, r.content
    assert r.json()["seller_type"] == "business" and r.json()["can_use_api"] is True
    assert r.json()["name"] == "Mei Ling Bakes Pte. Ltd."
    assert post(personal, "/merchant/api-key").status_code == 201
    assert upgrade(personal).json()["error"]["code"] == "already_business"


def test_upgrade_of_a_live_personal_seller_keeps_its_history(personal, admin):
    verify_identity(personal)
    go_live(personal, account_name="Tan Mei Ling")
    merchant = Merchant.objects.get()
    post(admin, f"/merchants/{merchant.public_id}/live/approve")
    paid = live_payment(Merchant.objects.get(), 2000)

    r = upgrade(personal)
    assert r.status_code == 200, r.content
    assert r.json()["seller_type"] == "personal"  # until an administrator checks the UEN
    assert r.json()["pending_request"]["kind"] == "upgrade"
    assert r.json()["live_status"] == "approved"  # keeps selling meanwhile
    assert emails_to(admin.account.email, "business upgrade request")

    r = post(admin, f"/merchants/{merchant.public_id}/live/approve")
    assert r.status_code == 200, r.content
    merchant.refresh_from_db()
    assert merchant.seller_type == "business" and merchant.can_go_live
    assert merchant.name == "Mei Ling Bakes Pte. Ltd."
    assert merchant.registration_number == "202612345K"
    assert merchant.payout_account_last4 == "2345"  # the business account from now on
    assert merchant.identity_nric_masked == "S****567D"  # the record of who signed up stays
    assert Payment.objects.get(pk=paid.pk).merchant_id == merchant.pk
    assert emails_to("meiling@home.example", "now a business account")
    assert tiers.limits(merchant) is None


def test_rejected_upgrade_changes_nothing(personal, admin):
    verify_identity(personal)
    go_live(personal, account_name="Tan Mei Ling")
    merchant = Merchant.objects.get()
    post(admin, f"/merchants/{merchant.public_id}/live/approve")
    upgrade(personal)
    r = post(admin, f"/merchants/{merchant.public_id}/live/reject", {"reason": "UEN not found"})
    assert r.status_code == 200
    merchant.refresh_from_db()
    assert merchant.seller_type == "personal" and merchant.live_status == "approved"


# --- v2: Kopi Bank confirms the payout account ------------------------------------------------

def test_kopi_bank_must_confirm_the_account(personal, kopi_bank):
    verify_identity(personal)

    def code(**over):
        r = go_live(personal, account_name="Tan Mei Ling", **over)
        return r.status_code, r.json()["error"]["code"], r.json()["error"].get("param")

    assert code(bank="DBS") == (400, "invalid_field", "bank")
    assert code(account_number="999-99999-9") == (422, "account_not_found", "account_number")
    assert code(account_number=BAKES) == (422, "account_type_mismatch", "account_number")
    kopi_bank.bank_accounts["123456789"]["name"] = "Tan Mei Lin"
    assert code() == (422, "account_name_mismatch", "account_name")
    kopi_bank.bank_mode = "hang"
    assert code() == (503, "bank_unavailable", None)
    assert not LiveApplication.objects.exists()
    kopi_bank.bank_mode = "normal"
    kopi_bank.bank_accounts["123456789"]["name"] = "Tan Mei Ling"
    r = go_live(personal, account_name="Tan Mei Ling", bank=None)  # Kopi Bank is the default
    assert r.status_code == 202, r.content
    assert LiveApplication.objects.get().account_verified_at is not None


def test_a_business_account_must_be_under_its_uen(kopi_bank):
    client = signed_up("ops@kopi.example")
    r = go_live(client, account_name="Kopi Corner", account_number=KOPI_CORNER_2,
                registration_number="53123456A")
    assert r.status_code == 422 and r.json()["error"]["code"] == "account_uen_mismatch"
    r = go_live(client, account_name="Tan Mei Ling", registration_number="53123456A")
    assert r.status_code == 422 and r.json()["error"]["code"] == "account_type_mismatch"


def payout_account(client, **over):
    return post(client, "/merchant/payout-account",
                {"account_name": "Tan Mei Ling", **BANK, **over})


def test_a_seller_adds_and_changes_the_payout_account(personal, kopi_bank):
    r = payout_account(personal)
    assert r.status_code == 409 and r.json()["error"]["code"] == "identity_not_verified"
    verify_identity(personal)
    assert own(personal)["payout_account"] is None
    r = payout_account(personal, account_name="Someone Else")
    assert r.json()["error"]["code"] == "account_name_mismatch"
    r = payout_account(personal)
    assert r.status_code == 200, r.content
    assert r.json()["payout_account"]["verified"] is True
    assert r.json()["payout_account"]["account_last4"] == "6789"
    (notice,) = emails_to("meiling@home.example", "payout account changed")
    assert "6789" in notice.body and "12345" not in notice.body
    assert AuditEvent.objects.filter(action="merchant.payout_account_changed").count() == 1
    kopi_bank.bank_accounts["123459999"] = {"kind": "personal", "name": "Tan Mei Ling"}
    r = payout_account(personal, account_number="123459999")
    assert r.json()["payout_account"]["account_last4"] == "9999"


def test_a_business_payout_account_is_checked_against_its_uen(staff_client, shop, kopi_bank):
    Merchant.objects.filter(pk=shop.merchant.pk).update(registration_number="53123456A")
    operator = staff_client("merchant_operator", merchant=shop.merchant)
    r = payout_account(operator, account_name="Kopi Corner", account_number=KOPI_CORNER_2)
    assert r.json()["error"]["code"] == "account_uen_mismatch"
    r = payout_account(operator, account_name="Kopi Corner Pte. Ltd.",
                       account_number=KOPI_CORNER)
    assert r.status_code == 200, r.content
    shop.merchant.refresh_from_db()
    assert shop.merchant.payout_account_last4 == "3123"


# --- getting-started checklist --------------------------------------------------------------

def steps(client):
    return {s["key"]: s for s in own(client)["checklist"]["steps"]}


def test_checklist_follows_the_merchant(fake_sim):
    client = signed_up("ops@kopi.example")
    done = {k: s["done"] for k, s in steps(client).items()}
    assert done == {"verify_email": True, "create_link": False, "test_payment": False,
                    "share_link": False, "go_live": False}
    key = post(client, "/merchant/api-key").json()["credentials"]["api_key"]
    merchant = Merchant.objects.get(contact_email="ops@kopi.example")
    from conftest import MerchantClient

    shop = MerchantClient(merchant, ApiKey.objects.get(merchant=merchant), key, "")
    captured_payment(shop)
    assert steps(client)["test_payment"]["done"] is True

    r = post(client, "/merchant/checklist", {"action": "shared"})
    assert r.status_code == 200 and steps(client)["share_link"]["done"] is True
    r = post(client, "/merchant/checklist", {"action": "dismiss"})
    assert r.json()["checklist"]["dismissed"] is True
    r = post(client, "/merchant/checklist", {"action": "show"})
    assert r.json()["checklist"]["dismissed"] is False
    r = post(client, "/merchant/checklist", {"action": "explode"})
    assert r.status_code == 400
    assert AuditEvent.objects.filter(action="merchant.checklist_shared").count() == 1


def test_a_personal_sellers_live_link_stops_at_the_monthly_limit(shop, staff_client):
    # Payment links (PR #135) start payments through Payment.create_for_merchant, so the
    # personal seller's monthly limit applies to them as well.
    from rest_framework.test import APIClient

    from apps.links.models import PaymentLink

    Merchant.objects.filter(pk=shop.merchant.pk).update(seller_type=Merchant.SellerType.PERSONAL)
    operator = staff_client("merchant_operator", merchant=shop.merchant)
    r = operator.post("/internal/payment-links?mode=live",
                      {"name": "Pandan chiffon cake", "amount": 2500, "mode": "live"},
                      content_type="application/json", headers={"Idempotency-Key": "cap-link-0001"})
    assert r.status_code == 201, r.content
    link = PaymentLink.objects.get(public_id=r.json()["id"])
    assert link.livemode
    shop.merchant.refresh_from_db()
    paid = live_payment(shop.merchant, 199_000)
    Payment.objects.filter(pk=paid.pk).update(status="captured")
    r = APIClient().post(f"/checkout/links/{link.token}/start", {}, format="json")
    assert r.status_code == 409, r.content
    assert r.json()["error"]["code"] == "monthly_limit_reached"
    assert "S$" not in r.json()["error"]["message"]  # a shopper never sees the seller's takings
