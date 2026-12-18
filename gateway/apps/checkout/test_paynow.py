"""v2 simulated PayNow at the hosted checkout (docs/v2/PAYNOW.md).

The simulator is conftest's FakeSimulator, taught here to keep Kopi Bank's PayNow requests
and to approve an authorisation that points at a paid one.
"""
import json
import uuid
from datetime import timedelta

import httpx
import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.common import crypto
from apps.events.models import OutboundEmail
from apps.merchants.models import Merchant
from apps.payments.models import Payment
from conftest import FakeSimulator

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

PAN = "4242424242424242"
BIG = 60_000  # S$600, over the S$500 verification rule


class PayNowSimulator(FakeSimulator):
    """FakeSimulator plus Kopi Bank's PayNow requests (simulator apps/bank/paynow.py)."""

    def __init__(self, secret):
        super().__init__(secret)
        self.paynow = {}  # request_id -> the bank's request
        self.paynow_mode = "normal"  # "normal", "hang"

    def __call__(self, request):
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        if path.startswith("/sim/bank/paynow"):
            self.requests.append((request.method, path, body))
            if self.paynow_mode == "hang":
                raise httpx.ReadTimeout("no reply", request=request)
            return self.paynow_api(request.method, path, body)
        if path == "/sim/authorise" and "paynow" in body:
            self.requests.append((request.method, path, body))
            return self.authorise_paynow(body)
        return super().__call__(request)

    def paynow_api(self, method, path, body):
        if path == "/sim/bank/paynow":
            for r in self.paynow.values():
                if r["payment_id"] == body["payment_id"] and r["status"] in ("open", "paid"):
                    return self.reply(r)
            request_id = "pnr_" + f"{len(self.paynow) + 1:024d}"
            self.paynow[request_id] = {
                "object": "paynow_request", "request_id": request_id,
                "payment_id": body["payment_id"], "merchant_id": body["merchant_id"],
                "reference": body["reference"], "amount": body["amount"], "currency": "SGD",
                "livemode": body["livemode"], "status": "open",
                "expires_at": body["expires_at"], "paid_at": None, "used": False,
                "refunded_amount": 0, "created_at": "2026-12-17T05:00:00Z",
                "merchant_name": body["merchant_name"],
                "qr_payload": f"00020101021226480009SG.PAYNOW010120210T26SP0001K0301{request_id}"}
            return self.reply(self.paynow[request_id], 201)
        parts = path.split("/")  # ['', 'sim', 'bank', 'paynow', id, action?]
        r = self.paynow[parts[4]]
        action = parts[5] if len(parts) > 5 else None
        if action == "cancel" and r["status"] == "open":
            r["status"] = "cancelled"
        elif action == "return":
            if r["status"] != "paid":
                return self.reply({"error": {"code": "paynow_not_paid"}}, 409)
            if r["used"]:
                return self.reply({"error": {"code": "paynow_used"}}, 409)
            r["refunded_amount"] = r["amount"]
        return self.reply(r)

    def authorise_paynow(self, body):
        r = self.paynow.get(body["paynow"]["request_id"])
        ok = (r is not None and r["status"] == "paid" and not r["used"]
              and (r["payment_id"], r["merchant_id"], r["amount"])
              == (body["payment_id"], body["merchant_id"], body["amount"]))
        if ok:
            r["used"] = True
        rec = {"operation_id": body["operation_id"], "object": "operation",
               "type": "authorise", "status": "approved" if ok else "declined",
               "decline_reason": None if ok else "paynow_not_paid",
               "merchant_id": body["merchant_id"], "payment_id": body["payment_id"],
               "authorisation_id": None, "refund_id": None, "amount": body["amount"],
               "currency": "SGD", "card": None, "simulator_reference": "sim_" + "P" * 24,
               "authorisation": ({"state": "open", "authorised_amount": body["amount"],
                                  "captured_amount": 0, "refunded_amount": 0}
                                 if ok else None),
               "network": None, "recorded_at": "2026-12-17T05:00:00Z"}
        self.records[body["operation_id"]] = rec
        return self.reply(rec)

    def shopper_pays(self, request_id=None):
        r = self.paynow[request_id or next(iter(self.paynow))]
        r["status"], r["paid_at"] = "paid", "2026-12-17T05:01:00Z"
        return r

    def calls(self, path_start):
        return [(m, p, b) for m, p, b in self.requests if p.startswith(path_start)]


@pytest.fixture
def sim(settings, monkeypatch):
    from apps.payments import processor

    settings.BANK_APP_URL = "https://bank.localhost"
    fake = PayNowSimulator(settings.SIMULATOR_SIGNING_SECRET)
    monkeypatch.setattr(processor, "TRANSPORT", httpx.MockTransport(fake))
    return fake


@pytest.fixture
def browser():
    return APIClient()


@pytest.fixture
def make_payment(shop):
    def make(**overrides):
        from conftest import valid_body

        r = shop.create_payment(valid_body(**overrides))
        assert r.status_code == 201, r.content
        return Payment.objects.get(public_id=r.json()["id"])

    return make


@pytest.fixture
def payment(make_payment):
    return make_payment()


def url(payment, suffix=""):
    return f"/checkout/{payment.checkout_session_id}{suffix}"


def start(browser, payment, **body):
    return browser.post(url(payment, "/paynow"), {"privacy_consent": True, **body},
                        format="json")


def check(browser, payment):
    return browser.post(url(payment, "/paynow/check"), {}, format="json")


def body_of(email) -> str:
    return crypto.decrypt(email.body_encrypted)


# --- the QR -----------------------------------------------------------------------------

def test_picking_paynow_shows_a_qr_for_the_payment(browser, payment, sim):
    r = start(browser, payment)
    assert r.status_code == 200, r.content
    data = r.json()
    assert (data["status"], data["result"], data["payment_method"]) == ("created", "open",
                                                                        "paynow")
    qr = data["paynow"]
    assert qr["status"] == "waiting" and qr["qr_svg"].startswith("data:image/svg+xml")
    request_id = next(iter(sim.paynow))
    assert qr["bank_url"] == f"https://bank.localhost/paynow#{request_id}"
    assert qr["reference"] == payment.reference
    payment.refresh_from_db()  # the QR is the bank's PayNow code, for Scan and Pay
    assert payment.paynow_qr == sim.paynow[request_id]["qr_payload"]
    (_, _, sent), = sim.calls("/sim/bank/paynow")
    assert (sent["payment_id"], sent["amount"], sent["currency"]) == (payment.public_id, 4590,
                                                                       "SGD")
    assert (sent["merchant_name"], sent["livemode"]) == ("Demo Shop", False)
    assert sent["reference"] == payment.reference
    # a reload asks again and gets the same QR
    assert start(browser, payment).json()["paynow"]["bank_url"] == qr["bank_url"]
    assert len(sim.paynow) == 1
    assert AuditEvent.objects.filter(action="checkout.paynow_started").count() == 1


def test_paynow_needs_consent_and_an_email(browser, make_payment, sim):
    payment = make_payment(customer_email=...)
    r = browser.post(url(payment, "/paynow"), {}, format="json")
    assert r.json()["error"]["code"] == "privacy_consent_required"
    assert start(browser, payment).json()["error"]["code"] == "invalid_email"
    assert start(browser, payment, email="sam@example.com").status_code == 200
    payment.refresh_from_db()
    assert payment.customer_email == "sam@example.com"
    assert start(browser, payment, colour="blue").status_code == 400


def test_the_amount_shown_must_match(browser, payment, sim):
    r = start(browser, payment, amount=1)
    assert r.status_code == 400 and r.json()["error"]["code"] == "amount_mismatch"
    assert sim.paynow == {}


def test_no_paynow_without_a_bank_app_to_scan_into(browser, payment, sim, settings):
    settings.BANK_APP_URL = ""
    r = start(browser, payment)
    assert r.status_code == 409 and r.json()["error"]["code"] == "paynow_unavailable"
    assert sim.paynow == {}


def test_a_bank_that_does_not_answer_leaves_the_card_open(browser, payment, sim):
    sim.paynow_mode = "hang"
    r = start(browser, payment)
    assert r.status_code == 503 and r.json()["error"]["code"] == "bank_unavailable"
    payment.refresh_from_db()
    assert (payment.payment_method, payment.paynow_request_id) == ("card", "")


# --- waiting, then paid ---------------------------------------------------------------------

def test_nothing_happens_until_the_shopper_pays(browser, payment, sim):
    start(browser, payment)
    data = check(browser, payment).json()
    assert (data["status"], data["paynow"]["status"]) == ("created", "waiting")
    assert sim.calls("/sim/authorise") == []


def test_once_paid_the_payment_is_authorised_like_a_card_payment(browser, payment, sim, shop,
                                                                  payment_schema):
    Merchant.objects.filter(pk=shop.merchant.pk).update(contact_email="owner@tote.sg")
    start(browser, payment)
    sim.shopper_pays()
    data = check(browser, payment).json()
    assert (data["status"], data["result"]) == ("authorised", "approved")
    assert (data["card"], data["payment_method"]) == (None, "paynow")
    assert data["paynow"] == {**data["paynow"], "status": "paid", "qr_svg": None}
    (_, _, sent), = sim.calls("/sim/authorise")
    assert sent["paynow"] == {"request_id": next(iter(sim.paynow))} and "card" not in sent
    payment.refresh_from_db()
    assert payment.route_reason == "paynow" and payment.screening_decision == "allow"
    receipt = OutboundEmail.objects.get(kind=OutboundEmail.Kind.RECEIPT)
    assert "Paid with:  PayNow" in body_of(receipt)
    # the shop sees an ordinary authorised payment, with no card
    api = shop.get(f"/v1/payments/{payment.public_id}").json()
    payment_schema.validate(api)
    assert (api["status"], api["card"]) == ("authorised", None)
    # and captures it as usual: balance and "You got paid" as for a card
    r = shop.post(f"/v1/payments/{payment.public_id}/capture", {}, format="json",
                  headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 200 and r.json()["status"] == "captured"
    paid = OutboundEmail.objects.get(kind=OutboundEmail.Kind.PAYMENT_RECEIVED)
    assert "Paid with:  PayNow" in body_of(paid)
    # a second poll changes nothing
    assert check(browser, payment).json()["status"] == "captured"
    assert len(sim.calls("/sim/authorise")) == 1


def test_a_card_cannot_pay_while_the_qr_is_open(browser, payment, sim):
    start(browser, payment)
    card = {"number": PAN, "expiry_month": 12, "expiry_year": 2030, "cvc": "123",
            "privacy_consent": True}
    assert browser.post(url(payment, "/card"), card, format="json").status_code == 200
    r = browser.post(url(payment, "/submit"), {}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "paynow_in_progress"
    assert sim.calls("/sim/authorise") == []


def test_pay_by_card_instead_stops_the_qr(browser, payment, sim):
    start(browser, payment)
    data = browser.post(url(payment, "/paynow/cancel"), {}, format="json").json()
    assert (data["status"], data["payment_method"], data["paynow"]) == ("created", "card", None)
    assert next(iter(sim.paynow.values()))["status"] == "cancelled"
    card = {"number": PAN, "expiry_month": 12, "expiry_year": 2030, "cvc": "123",
            "privacy_consent": True}
    browser.post(url(payment, "/card"), card, format="json")
    paid = browser.post(url(payment, "/submit"), {}, format="json").json()
    assert (paid["status"], paid["card"]["last4"]) == ("authorised", "4242")
    payment.refresh_from_db()
    assert payment.payment_method == "card"


def test_pay_by_card_instead_after_paying_goes_ahead_with_paynow(browser, payment, sim):
    start(browser, payment)
    sim.shopper_pays()
    data = browser.post(url(payment, "/paynow/cancel"), {}, format="json").json()
    assert (data["status"], data["payment_method"]) == ("authorised", "paynow")


def test_a_card_typed_before_switching_is_not_used(browser, payment, sim):
    card = {"number": PAN, "expiry_month": 12, "expiry_year": 2030, "cvc": "123",
            "privacy_consent": True}
    browser.post(url(payment, "/card"), card, format="json")
    start(browser, payment)
    sim.shopper_pays()
    data = check(browser, payment).json()
    assert data["status"] == "authorised" and data["card"] is None
    payment.refresh_from_db()
    assert (payment.card_token, payment.card_last4) == ("", "")


# --- screening -------------------------------------------------------------------------------

def test_verify_goes_ahead_because_the_bank_approved_it(browser, make_payment, sim):
    payment = make_payment(amount=BIG)
    start(browser, payment)
    sim.shopper_pays()
    data = check(browser, payment).json()
    assert data["status"] == "authorised"
    payment.refresh_from_db()
    assert payment.screening_decision == "verify"
    event = AuditEvent.objects.get(action="payment.verified", target_id=payment.public_id)
    assert event.details["method"] == "paynow"


def test_a_blocked_payment_gives_the_money_back(browser, payment, sim, settings):
    start(browser, payment)
    sim.shopper_pays()
    settings.DEBUG = True  # the outage switch is DEBUG-only
    settings.RISK_SIMULATE_OUTAGE = "error"
    data = check(browser, payment).json()
    assert (data["status"], data["result"]) == ("blocked", "unavailable")
    assert sim.calls("/sim/authorise") == []
    assert next(iter(sim.paynow.values()))["refunded_amount"] == 4590
    payment.refresh_from_db()
    assert payment.paynow_returned_at is not None
    assert AuditEvent.objects.filter(action="payment.paynow_returned").exists()


def test_the_worker_gives_it_back_if_the_bank_was_down(browser, payment, sim, settings):
    from apps.checkout.paynow import finish_due

    start(browser, payment)
    sim.shopper_pays()
    settings.DEBUG = True
    settings.RISK_SIMULATE_OUTAGE = "error"
    real = sim.paynow_api

    def no_return(method, path, body):
        if path.endswith("/return"):
            raise httpx.ReadTimeout("no reply")
        return real(method, path, body)

    sim.paynow_api = no_return
    assert check(browser, payment).json()["status"] == "blocked"
    payment.refresh_from_db()
    assert payment.paynow_returned_at is None
    sim.paynow_api = real
    finish_due()
    payment.refresh_from_db()
    assert payment.paynow_returned_at is not None
    assert next(iter(sim.paynow.values()))["refunded_amount"] == 4590
    finish_due()  # once only
    assert len(sim.calls("/sim/bank/paynow/")) == 3  # check, the lost return, the return


# --- the page was closed, or the session ended -----------------------------------------

def test_the_worker_takes_a_payment_paid_after_the_page_closed(browser, payment, sim):
    from apps.checkout.paynow import finish_due

    start(browser, payment)
    sim.shopper_pays()
    finish_due()
    payment.refresh_from_db()
    assert payment.status == "authorised"


def test_paid_just_before_the_session_ended_still_goes_ahead(browser, payment, sim):
    start(browser, payment)
    sim.shopper_pays()
    Payment.objects.filter(pk=payment.pk).update(
        checkout_expires_at=timezone.now() - timedelta(seconds=1))
    assert browser.get(url(payment)).json()["status"] == "authorised"


def test_an_unpaid_qr_ends_with_the_session(browser, payment, sim):
    start(browser, payment)
    Payment.objects.filter(pk=payment.pk).update(
        checkout_expires_at=timezone.now() - timedelta(seconds=1))
    data = browser.get(url(payment)).json()
    assert (data["status"], data["paynow"]) == ("expired", None)
    assert next(iter(sim.paynow.values()))["status"] == "cancelled"


def test_staff_rows_say_how_it_was_paid(payment):
    from apps.internal.serializers import payment_row

    assert payment_row(payment)["payment_method"] == "card"
