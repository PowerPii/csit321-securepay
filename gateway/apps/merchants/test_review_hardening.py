"""Fixes from the end-to-end review of 23 Dec 2026: a personal seller's cap counts money that
was paid (not payment links merely opened), shoppers never see a seller's takings, Kopi Bank
account checks are limited, and a test-mode upgrade to a business is complete."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.common.errors import ApiError
from apps.links.models import PaymentLink
from apps.merchants import tiers
from apps.merchants.models import Merchant
from apps.merchants.test_golive import (  # noqa: F401 - kopi_bank is a fixture
    BAKES,
    go_live,
    kopi_bank,  # autouse: the Kopi Bank accounts
    payout_account,
    signed_up,
    upgrade,
    verify_identity,
)
from apps.payments.models import Payment
from apps.payments.views import validate_create
from conftest import FakeSimulator, valid_body

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

LINK = {"name": "Kueh box", "amount": 4000}


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def seller(make_merchant, settings):
    """A live personal seller with a S$100 cap."""
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "PERSONAL_SELLER_MONTHLY_CAP_CENTS": 10_000}
    return make_merchant(seller_type=Merchant.SellerType.PERSONAL,
                         live_status=Merchant.LiveStatus.APPROVED)


def live_link(seller, staff_client) -> PaymentLink:
    operator = staff_client("merchant_operator", merchant=seller.merchant)
    r = operator.post("/internal/payment-links", {**LINK, "mode": "live"},
                      content_type="application/json", headers={"Idempotency-Key": "dash-link-0001"})
    assert r.status_code == 201, r.content
    return PaymentLink.objects.get(public_id=r.json()["id"])


def start(link):
    return APIClient().post(f"/checkout/links/{link.token}/start", {}, format="json")


def pay(payment):
    browser = APIClient()
    base = f"/checkout/{payment.checkout_session_id}"
    card = {"number": FakeSimulator.KOPI_CARD, "expiry_month": 12, "expiry_year": 2030,
            "cvc": "123", "email": "shopper@example.com", "privacy_consent": True}
    assert browser.post(f"{base}/card", card, format="json").status_code == 200
    return browser.post(f"{base}/submit", {}, format="json")


def test_opened_links_that_nobody_paid_do_not_fill_the_cap(seller, staff_client, fake_sim):
    link = live_link(seller, staff_client)
    for _ in range(10):  # S$400 of unpaid payments against a S$100 cap
        assert start(link).status_code == 201
    assert tiers.month_total(seller.merchant) == 0
    payment = Payment.objects.get(public_id=Payment.objects.order_by("-id")
                                  .values_list("public_id", flat=True).first())
    r = pay(payment)
    assert r.status_code == 200, r.content
    payment.refresh_from_db()
    assert payment.status in ("authorised", "captured")
    assert tiers.month_total(seller.merchant) == 4000


def test_the_cap_is_checked_again_when_the_shopper_pays(seller, staff_client, fake_sim):
    link = live_link(seller, staff_client)
    first, second, third = (
        Payment.objects.get(checkout_session_id=start(link).json()["session_id"])
        for _ in range(3))
    assert pay(first).status_code == 200
    assert pay(second).status_code == 200  # S$80 of S$100 used
    r = pay(third)
    assert r.status_code == 409
    error = r.json()["error"]
    assert error["code"] == "monthly_limit_reached"
    assert "S$" not in error["message"] and "left" not in error["message"]
    third.refresh_from_db()
    assert third.status == "created"  # nothing happened: no screening, no money


def test_a_full_cap_shows_shoppers_no_amounts(seller, staff_client, fake_sim):
    link = live_link(seller, staff_client)
    for _ in range(2):
        payment = Payment.objects.get(checkout_session_id=start(link).json()["session_id"])
        assert pay(payment).status_code == 200
    Payment.objects.filter(merchant=seller.merchant).update(status="captured")
    r = start(link)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "monthly_limit_reached"
    assert "S$" not in r.json()["error"]["message"]
    # The seller's own API message still says how much is left.
    with pytest.raises(ApiError) as err:
        Payment.create_for_merchant(seller.merchant, livemode=True,
                                    **validate_create(valid_body(amount=4000), seller.merchant))
    assert "S$20.00 is left" in err.value.message


def test_an_open_paynow_code_counts_toward_the_cap(seller):
    fields = validate_create(valid_body(amount=6000), seller.merchant)
    payment = Payment.create_for_merchant(seller.merchant, livemode=True, **fields)
    Payment.objects.filter(pk=payment.pk).update(payment_method="paynow",
                                                 paynow_request_id="pnr_test")
    assert tiers.month_total(seller.merchant) == 6000
    assert tiers.month_total(seller.merchant, exclude_pk=payment.pk) == 0


def test_each_link_has_its_own_start_limit(seller, staff_client, fake_sim, settings):
    rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK,
                               "DEFAULT_THROTTLE_RATES": {**rates,
                                                          "payment_link_start": "3/hour"}}
    from apps.links.views import LinkStartThrottle

    LinkStartThrottle.THROTTLE_RATES = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
    try:
        link = live_link(seller, staff_client)
        assert [start(link).status_code for _ in range(4)] == [201, 201, 201, 429]
    finally:
        from rest_framework.settings import api_settings

        LinkStartThrottle.THROTTLE_RATES = api_settings.DEFAULT_THROTTLE_RATES


def test_a_test_mode_merchant_cannot_make_live_links(staff_client, make_merchant):
    shop = make_merchant(live_status=Merchant.LiveStatus.NOT_STARTED)
    operator = staff_client("merchant_operator", merchant=shop.merchant)
    r = operator.post("/internal/payment-links", {**LINK, "mode": "live"},
                      content_type="application/json", headers={"Idempotency-Key": "dash-link-0002"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "merchant_not_live"
    r = operator.post("/internal/payment-links", {**LINK, "mode": "test"},
                      content_type="application/json", headers={"Idempotency-Key": "dash-link-0003"})
    assert r.status_code == 201


# --- Kopi Bank account checks --------------------------------------------------------------

def test_kopi_bank_account_checks_are_limited_per_merchant(settings):
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES, "PAYOUT_ACCOUNT_CHECKS_PER_HOUR": 3}
    personal = signed_up("guess@home.example", "personal", "Mei Ling")
    verify_identity(personal)
    codes = [payout_account(personal, account_number=f"999-0000{i}-1").status_code
             for i in range(4)]
    assert codes == [422, 422, 422, 429]
    assert payout_account(personal).status_code == 429  # even the right one, for an hour
    cache.clear()
    assert payout_account(personal).status_code == 200


def test_go_live_asks_the_bank_and_still_checks_again_under_the_lock():
    personal = signed_up("meiling@home.example", "personal", "Mei Ling")
    verify_identity(personal)
    r = go_live(personal, account_name="Tan Mei Ling")
    assert r.status_code in (200, 201, 202), r.content
    again = go_live(personal, account_name="Tan Mei Ling")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "live_request_pending"


def test_a_test_mode_upgrade_keeps_the_uen_and_drops_the_personal_account():
    personal = signed_up("meiling@home.example", "personal", "Mei Ling")
    verify_identity(personal)
    assert payout_account(personal).status_code == 200
    merchant = Merchant.objects.get()
    assert merchant.payout_account_verified_at is not None

    r = upgrade(personal)
    assert r.status_code == 200, r.content
    merchant.refresh_from_db()
    assert merchant.seller_type == "business"
    assert merchant.registration_number == "202612345K"
    assert merchant.payout_account_verified_at is None
    assert merchant.payout_account_last4 == "" and merchant.payout_account_number_encrypted == ""
    # The business adds its own business account, which must match the UEN now kept.
    r = payout_account(personal, account_name="Mei Ling Bakes Pte. Ltd.",
                       account_number=BAKES)
    assert r.status_code == 200, r.content
