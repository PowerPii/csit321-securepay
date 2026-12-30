"""v2 Take payment: one sale at the counter, paid once (docs/v2/TAKE-PAYMENT.md)."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.checkout.test_paynow import sim  # noqa: F401  (Kopi Bank with PayNow requests)
from apps.links import service
from apps.links.models import LinkPayment, PaymentLink
from apps.links.tests import CARD, pay
from apps.merchants.golive import checklist
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

DECLINED = {**CARD, "number": "4000000000000002"}
NO_ANSWER = {**CARD, "number": "4000000000000119"}


@pytest.fixture
def operator(shop, staff_client):
    return staff_client("merchant_operator", merchant=shop.merchant)


def make(operator, key="dash-sale-0001", **body):
    return operator.post("/internal/counter-sales", {"amount": 1250, **body},
                         content_type="application/json", headers={"Idempotency-Key": key})


@pytest.fixture
def sale(operator):
    r = make(operator)
    assert r.status_code == 201, r.content
    return PaymentLink.objects.get(public_id=r.json()["id"])


def screen(operator, sale):
    r = operator.get(f"/internal/counter-sales/{sale.public_id}")
    assert r.status_code == 200, r.content
    return r.json()


def cancel(operator, sale):
    return operator.post(f"/internal/counter-sales/{sale.public_id}/cancel", {},
                         content_type="application/json")


def scan(sale):
    return APIClient().post(f"/checkout/links/{sale.token}/start", {}, format="json")


def scanned(sale):
    r = scan(sale)
    assert r.status_code == 201, r.content
    return Payment.objects.get(checkout_session_id=r.json()["session_id"])


def card(payment, details):
    base = f"/checkout/{payment.checkout_session_id}"
    assert APIClient().post(f"{base}/card", details, format="json").status_code == 200
    return APIClient().post(f"{base}/submit", {}, format="json")


def code(response):
    return response.json()["error"]["code"]


# --- the seller's screen --------------------------------------------------------------------

def test_an_amount_is_enough_to_show_a_qr_code(operator):
    body = make(operator).json()
    assert (body["object"], body["amount"], body["status"]) == ("counter_sale", 1250, "waiting")
    assert body["note"] is None and body["livemode"] is False and body["payment"] is None
    assert body["qr_svg"].startswith("data:image/svg+xml") and "/l/" in body["url"]
    assert make(operator).json()["id"] == body["id"]
    assert make(operator, amount=1300).status_code == 409
    assert make(operator, key="dash-sale-0002", note="2x kopi").json()["note"] == "2x kopi"


@pytest.mark.parametrize(("body", "param"), [
    ({"amount": 49}, "amount"), ({"amount": 12.5}, "amount"), ({"amount": 1_000_001}, "amount"),
    ({"note": "x" * 101}, "note"), ({"note": 5}, "note"), ({"name": "Cake"}, "name")])
def test_bad_sales_are_refused(operator, body, param):
    r = make(operator, **body)
    assert r.status_code == 400 and r.json()["error"]["param"] == param
    assert not PaymentLink.objects.exists()


def test_an_idempotency_key_is_required(operator):
    r = operator.post("/internal/counter-sales", {"amount": 1250},
                      content_type="application/json")
    assert r.status_code == 400 and code(r) == "idempotency_key_missing"


def test_sales_and_links_stay_apart(shop, operator, sale):
    assert operator.get("/internal/payment-links").json()["count"] == 0
    assert operator.get(f"/internal/payment-links/{sale.public_id}").status_code == 404
    step = next(s for s in checklist(shop.merchant)["steps"] if s["key"] == "create_link")
    assert step["done"] is False
    link = operator.post("/internal/payment-links", {"name": "Cake", "amount": 2500},
                         content_type="application/json",
                         headers={"Idempotency-Key": "dash-sale-0001"})
    assert link.status_code == 201
    assert operator.get(f"/internal/counter-sales/{link.json()['id']}").status_code == 404


def test_only_the_merchants_own_operators(other_shop, staff_client, sale):
    other = staff_client("merchant_operator", merchant=other_shop.merchant)
    assert other.get(f"/internal/counter-sales/{sale.public_id}").status_code == 404
    assert cancel(other, sale).status_code == 404
    assert staff_client("administrator").get(
        f"/internal/counter-sales/{sale.public_id}").status_code == 403
    sale.refresh_from_db()
    assert sale.active is True


# --- paid once ------------------------------------------------------------------------------

def test_the_screen_follows_the_payment_to_paid(fake_sim, operator, sale):
    payment = scanned(sale)
    seen = screen(operator, sale)
    assert seen["status"] == "paying" and seen["qr_svg"] is None
    assert pay(APIClient(), payment).json()["result"] == "approved"
    seen = screen(operator, sale)
    assert seen["status"] == "paid"
    assert seen["payment"] == {"id": payment.public_id, "reference": payment.reference}
    assert service.capture_due() == 1
    assert screen(operator, sale)["status"] == "paid"
    again = scan(sale)
    assert again.status_code == 409 and code(again) == "counter_sale_paid"
    page = APIClient().get(f"/checkout/links/{sale.token}?payment_id={payment.public_id}").json()
    assert page["active"] is False and page["payment"]["paid"] is True


def test_scanning_again_opens_the_same_checkout(sale):
    assert scanned(sale).pk == scanned(sale).pk
    assert LinkPayment.objects.filter(link=sale).count() == 1


def test_a_second_person_cannot_use_a_checkout_with_details_in_it(sale):
    first = scanned(sale)
    base = f"/checkout/{first.checkout_session_id}"
    assert APIClient().post(f"{base}/card", CARD, format="json").status_code == 200
    r = scan(sale)
    assert r.status_code == 409 and code(r) == "counter_sale_in_use"
    assert APIClient().get(f"/checkout/links/{sale.token}").json()["active"] is False


def test_a_declined_shopper_can_scan_again(fake_sim, operator, sale):
    first = scanned(sale)
    assert card(first, DECLINED).json()["result"] == "declined"
    seen = screen(operator, sale)
    assert (seen["status"], seen["last_attempt_failed"]) == ("waiting", True) and seen["qr_svg"]
    second = scanned(sale)
    assert second.pk != first.pk
    assert pay(APIClient(), second).json()["result"] == "approved"
    assert screen(operator, sale)["status"] == "paid"


def test_no_answer_from_the_bank_is_not_paid_and_not_retried(fake_sim, operator, sale):
    card(scanned(sale), NO_ANSWER)
    assert screen(operator, sale)["status"] == "checking"
    assert code(scan(sale)) == "counter_sale_in_use"
    r = cancel(operator, sale)
    assert r.status_code == 409 and code(r) == "counter_sale_in_progress"


# --- it ends --------------------------------------------------------------------------------

def test_the_code_stops_after_its_minutes(operator, sale):
    PaymentLink.objects.filter(pk=sale.pk).update(expires_at=timezone.now())
    seen = screen(operator, sale)
    assert seen["status"] == "expired" and seen["qr_svg"] is None
    assert code(scan(sale)) == "payment_link_inactive"
    assert not Payment.objects.exists()


def test_a_shopper_who_scanned_in_time_gets_their_minutes(settings, sale):
    payment = scanned(sale)
    left = payment.checkout_expires_at - timezone.now()
    minutes = settings.GATEWAY_RULES["COUNTER_SALE_MINUTES"]
    assert timedelta(minutes=minutes - 1) < left <= timedelta(minutes=minutes)


def test_cancelling_ends_the_checkout_the_shopper_has_open(fake_sim, operator, sale):
    payment = scanned(sale)
    base = f"/checkout/{payment.checkout_session_id}"
    assert APIClient().post(f"{base}/card", CARD, format="json").status_code == 200
    r = cancel(operator, sale)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert APIClient().post(f"{base}/submit", {}, format="json").status_code == 410
    payment.refresh_from_db()
    assert payment.status == "expired"
    assert code(scan(sale)) == "payment_link_inactive"
    assert cancel(operator, sale).status_code == 200  # a second tap
    assert AuditEvent.objects.filter(action="counter_sale.cancelled").count() == 1


def test_a_paid_sale_is_refunded_not_cancelled(fake_sim, operator, sale):
    pay(APIClient(), scanned(sale))
    r = cancel(operator, sale)
    assert r.status_code == 409 and code(r) == "counter_sale_paid"
    assert screen(operator, sale)["status"] == "paid"


# --- PayNow ---------------------------------------------------------------------------------

@pytest.fixture
def paynow_sale(sim, sale):  # noqa: F811
    payment = scanned(sale)
    r = APIClient().post(f"/checkout/{payment.checkout_session_id}/paynow",
                         {"privacy_consent": True, "email": "shopper@example.com"},
                         format="json")
    assert r.status_code in (200, 201), r.content
    return payment


def test_paying_by_paynow_turns_the_screen_to_paid(sim, operator, sale, paynow_sale):  # noqa: F811
    assert screen(operator, sale)["status"] == "paying"
    sim.shopper_pays()
    APIClient().post(f"/checkout/{paynow_sale.checkout_session_id}/paynow/check", {},
                     format="json")
    assert screen(operator, sale)["status"] == "paid"


def test_cancelling_closes_the_paynow_qr(sim, operator, sale, paynow_sale):  # noqa: F811
    assert cancel(operator, sale).json()["status"] == "cancelled"
    assert next(iter(sim.paynow.values()))["status"] == "cancelled"


def test_paynow_paid_just_before_cancel_counts_as_paid(sim, operator, sale, paynow_sale):  # noqa: F811
    sim.shopper_pays()
    r = cancel(operator, sale)
    assert r.status_code == 200 and r.json()["status"] == "paid"


@pytest.mark.django_db(databases=["default", "vault"], transaction=True)
def test_people_scanning_at_the_same_moment_share_one_payment(sale):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import connections

    def one(_):
        try:
            # The service, not the page: the page's rate limit is not what is tested here.
            return service.start(PaymentLink.objects.get(pk=sale.pk)).checkout_session_id
        finally:
            connections.close_all()

    with ThreadPoolExecutor(6) as pool:
        sessions = set(pool.map(one, range(6)))
    assert len(sessions) == 1 and Payment.objects.count() == 1
