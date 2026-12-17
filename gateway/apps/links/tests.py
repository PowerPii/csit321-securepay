"""v2 payment links: a shop with no developer takes payments by link and QR code
(docs/v2/PAYMENT-LINKS.md)."""
import pytest
from django.conf import settings
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.events.management.commands import run_worker
from apps.links import service
from apps.links.models import LinkPayment, PaymentLink
from apps.merchants.models import Merchant
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

LINK = {"name": "Pandan chiffon cake", "amount": 2500, "description": "Whole cake, 20 cm"}
# A link payment has no email from the shop, so the checkout asks the shopper for one.
CARD = {"number": "4242424242424242", "expiry_month": 12, "expiry_year": 2030, "cvc": "123",
        "email": "shopper@example.com", "privacy_consent": True}


def make(operator, key="dash-link-0001", **body):
    return operator.post("/internal/payment-links", {**LINK, **body},
                         content_type="application/json", headers={"Idempotency-Key": key})


@pytest.fixture
def operator(shop, staff_client):
    return staff_client("merchant_operator", merchant=shop.merchant)


@pytest.fixture
def link(operator):
    r = make(operator)
    assert r.status_code == 201, r.content
    return PaymentLink.objects.get(public_id=r.json()["id"])


def start(browser, link):
    r = browser.post(f"/checkout/links/{link.token}/start", {}, format="json")
    assert r.status_code == 201, r.content
    return Payment.objects.get(checkout_session_id=r.json()["session_id"])


def pay(browser, payment):
    base = f"/checkout/{payment.checkout_session_id}"
    assert browser.post(f"{base}/card", CARD, format="json").status_code == 200
    return browser.post(f"{base}/submit", {}, format="json")


# --- the dashboard ------------------------------------------------------------------------------

def test_an_operator_makes_a_link_with_its_qr_code(shop, operator):
    r = make(operator)
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["id"].startswith("plink_") and body["object"] == "payment_link"
    assert (body["name"], body["amount"], body["currency"]) == ("Pandan chiffon cake", 2500, "SGD")
    assert body["livemode"] is False and body["active"] is True
    stored = PaymentLink.objects.get(public_id=body["id"])
    assert body["url"] == f"{settings.CHECKOUT_BASE_URL.rstrip('/')}/l/{stored.token}"
    assert body["qr_svg"].startswith("data:image/svg+xml")
    assert (body["paid_count"], body["paid_total"]) == (0, 0)
    event = AuditEvent.objects.get(action="payment_link.created")
    assert (event.target_id, event.merchant_id) == (body["id"], shop.merchant.public_id)


def test_the_same_key_finds_the_same_link(operator):
    first = make(operator).json()
    again = make(operator)
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    assert make(operator, amount=3000).status_code == 409
    assert PaymentLink.objects.count() == 1


@pytest.mark.parametrize("body", [{"amount": 49}, {"amount": 25.5}, {"amount": 1_000_001},
                                  {"name": ""}, {"name": "x" * 101}, {"description": "x" * 201},
                                  {"colour": "red"}, {"mode": "dev"}])
def test_bad_links_are_refused(operator, body):
    assert make(operator, **body).status_code == 400
    assert not PaymentLink.objects.exists()


def test_an_idempotency_key_is_required(operator):
    r = operator.post("/internal/payment-links", LINK, content_type="application/json")
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_missing"


def test_links_are_listed_by_mode(operator):
    make(operator)
    make(operator, key="dash-link-0002", mode="live")
    test_links = operator.get("/internal/payment-links").json()
    live_links = operator.get("/internal/payment-links?mode=live").json()
    assert test_links["count"] == 1 and test_links["data"][0]["livemode"] is False
    assert live_links["count"] == 1 and live_links["data"][0]["livemode"] is True


def test_an_unapproved_merchant_cannot_make_links(make_merchant, staff_client):
    pending = make_merchant(name="New Shop", status=Merchant.Status.PENDING)
    operator = staff_client("merchant_operator", merchant=pending.merchant)
    r = make(operator)
    assert r.status_code == 409 and r.json()["error"]["code"] == "merchant_not_approved"


def test_only_merchant_operators_use_links(shop, staff_client, link):
    for role in ("administrator", "fraud_analyst"):
        client = staff_client(role)
        assert client.get("/internal/payment-links").status_code == 403
        assert make(client, key=f"dash-link-{role}").status_code == 403


def test_another_merchants_link_is_not_found(other_shop, staff_client, link):
    other = staff_client("merchant_operator", merchant=other_shop.merchant)
    assert other.get(f"/internal/payment-links/{link.public_id}").status_code == 404
    r = other.post(f"/internal/payment-links/{link.public_id}/active", {"active": False},
                   content_type="application/json")
    assert r.status_code == 404
    assert other.get("/internal/payment-links").json()["count"] == 0
    link.refresh_from_db()
    assert link.active is True
    assert AuditEvent.objects.filter(action="security.cross_merchant_access",
                                     target_id=link.public_id).exists()


# --- the shopper ------------------------------------------------------------------------------

def test_opening_a_link_shows_it_and_creates_nothing(shop, link):
    r = APIClient().get(f"/checkout/links/{link.token}")
    assert r.status_code == 200 and r["Cache-Control"] == "no-store"
    assert r.json() == {"object": "payment_link", "merchant": {"name": shop.merchant.name},
                        "livemode": False, "name": "Pandan chiffon cake",
                        "description": "Whole cake, 20 cm", "amount": 2500, "currency": "SGD",
                        "active": True}
    assert not Payment.objects.exists()
    assert APIClient().get("/checkout/links/nosuchlink00").status_code == 404


def test_the_thank_you_only_speaks_for_the_links_own_payments(shop, link):
    from conftest import valid_body

    unpaid = start(APIClient(), link)
    other = shop.create_payment(valid_body()).json()["id"]
    page = f"/checkout/links/{link.token}?payment_id="
    assert APIClient().get(page + unpaid.public_id).json()["payment"] == {
        "reference": unpaid.reference, "paid": False}
    assert "payment" not in APIClient().get(page + other).json()


def test_each_shopper_gets_a_payment_on_the_hosted_checkout(shop, link):
    first, second = start(APIClient(), link), start(APIClient(), link)
    assert first.pk != second.pk
    assert (first.merchant, first.amount, first.currency) == (shop.merchant, 2500, "SGD")
    assert first.order_reference == link.public_id and first.livemode is False
    assert first.line_items == [{"name": "Pandan chiffon cake", "quantity": 1,
                                 "unit_amount": 2500}]
    assert first.return_url == service.url_for(link)
    assert LinkPayment.objects.filter(link=link).count() == 2
    session = APIClient().get(f"/checkout/{first.checkout_session_id}").json()
    assert session["amount"] == 2500 and session["merchant"]["name"] == shop.merchant.name
    assert session["return_url"].endswith(f"/l/{link.token}?payment_id={first.public_id}")


def test_a_start_must_be_json(link):
    r = APIClient().post(f"/checkout/links/{link.token}/start", "x=1",
                         content_type="application/x-www-form-urlencoded")
    assert r.status_code == 415
    assert not Payment.objects.exists()


def test_a_paid_link_payment_is_captured_by_the_worker(shop, fake_sim, link, operator):
    browser = APIClient()
    payment = start(browser, link)
    assert pay(browser, payment).json()["result"] == "approved"
    payment.refresh_from_db()
    assert payment.status == "authorised"
    assert run_worker.capture_link_payments in run_worker.JOBS
    assert service.capture_due() == 1
    payment.refresh_from_db()
    assert payment.status == "captured" and payment.captured_amount == 2500
    assert AuditEvent.objects.filter(actor_id="capture_link_payments",
                                     target_id=payment.public_id).exists()
    assert service.capture_due() == 0
    back = APIClient().get(f"/checkout/links/{link.token}?payment_id={payment.public_id}")
    assert back.json()["payment"] == {"reference": payment.reference, "paid": True}
    listed = operator.get("/internal/payment-links").json()["data"][0]
    assert (listed["paid_count"], listed["paid_total"]) == (1, 2500)


def test_the_worker_leaves_other_payments_to_their_merchant(shop, fake_sim):
    from conftest import valid_body

    payment = Payment.objects.get(public_id=shop.create_payment(valid_body()).json()["id"])
    assert pay(APIClient(), payment).status_code == 200
    payment.refresh_from_db()
    assert payment.status == "authorised"
    assert service.capture_due() == 0


def test_a_turned_off_link_takes_no_payments(operator, link):
    r = operator.post(f"/internal/payment-links/{link.public_id}/active", {"active": False},
                      content_type="application/json")
    assert r.status_code == 200 and r.json()["active"] is False
    assert AuditEvent.objects.filter(action="payment_link.deactivated").exists()
    assert APIClient().get(f"/checkout/links/{link.token}").json()["active"] is False
    r = APIClient().post(f"/checkout/links/{link.token}/start", {}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_link_inactive"
    assert not Payment.objects.exists()
    r = operator.post(f"/internal/payment-links/{link.public_id}/active", {"active": "no"},
                      content_type="application/json")
    assert r.status_code == 400


def test_a_suspended_merchants_links_take_no_payments(shop, link):
    Merchant.objects.filter(pk=shop.merchant.pk).update(status=Merchant.Status.SUSPENDED)
    r = APIClient().post(f"/checkout/links/{link.token}/start", {}, format="json")
    assert r.status_code == 409
    assert not Payment.objects.exists()


def test_the_merchants_own_limit_still_applies(shop, link):
    Merchant.objects.filter(pk=shop.merchant.pk).update(max_amount_cents=2000)
    r = APIClient().post(f"/checkout/links/{link.token}/start", {}, format="json")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "amount_above_merchant_limit"
    assert not Payment.objects.exists()
