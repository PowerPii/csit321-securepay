"""v2 routing: the Stripe sandbox as a second acquirer (docs/v2/ROUTING.md).

Stripe is never called for real here: a fake Stripe (httpx.MockTransport) answers like the
API does, including saved results for a repeated Idempotency-Key.
"""
import json
import uuid
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.payments import reconciliation
from apps.payments.models import Operation, Payment
from apps.resilience.models import NetworkCheck
from apps.routing import cards, service
from apps.routing import stripe as stripe_adapter
from apps.routing.models import RoutingPolicy

pytestmark = pytest.mark.django_db(databases=["default", "vault"])
KEY = "sk_test_" + "x" * 40


class FakeStripe:
    def __init__(self):
        self.requests = []  # (path, form, idempotency key)
        self.saved = {}  # idempotency key -> response
        self.intents = {}
        self.down = False
        self.n = 0

    def _id(self, prefix):
        self.n += 1
        return f"{prefix}_{self.n:024d}"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down", request=request)
        assert request.headers["Authorization"].startswith("Basic ")
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        key = request.headers.get("Idempotency-Key")
        self.requests.append((request.url.path, form, key))
        if key in self.saved:
            return self.saved[key]
        response = self._handle(request.url.path, form)
        self.saved[key] = response
        return response

    def _handle(self, path, form):
        if path == "/v1/payment_intents":
            pi = {"id": self._id("pi"), "object": "payment_intent",
                  "amount": int(form["amount"]), "currency": form["currency"],
                  "status": "requires_capture"}
            decline = {cards.DECLINED: "generic_decline",
                       cards.NO_FUNDS: "insufficient_funds",
                       cards.EXPIRED: None}
            if form["payment_method"] in decline:
                pi["status"] = "requires_payment_method"
                self.intents[pi["id"]] = pi
                code = decline[form["payment_method"]]
                error = {"type": "card_error", "payment_intent": pi,
                         "code": "expired_card" if code is None else "card_declined"}
                if code:
                    error["decline_code"] = code
                return httpx.Response(402, json={"error": error})
            self.intents[pi["id"]] = pi
            return httpx.Response(200, json=pi)
        if path.startswith("/v1/payment_intents/"):
            _, _, _, pi_id, action = path.split("/")
            pi = self.intents.get(pi_id)
            if pi is None:
                return httpx.Response(404, json={"error": {"type": "invalid_request_error",
                                                           "code": "resource_missing"}})
            if pi["status"] != "requires_capture":
                return httpx.Response(400, json={"error": {
                    "type": "invalid_request_error",
                    "code": "payment_intent_unexpected_state"}})
            if action == "capture":
                pi.update(status="succeeded", latest_charge=self._id("ch"),
                          amount_received=int(form["amount_to_capture"]))
            else:
                pi["status"] = "canceled"
            return httpx.Response(200, json=pi)
        if path == "/v1/refunds":
            pi = self.intents[form["payment_intent"]]
            return httpx.Response(200, json={"id": self._id("re"), "object": "refund",
                                             "amount": int(form["amount"]),
                                             "payment_intent": pi["id"],
                                             "status": "succeeded"})
        return httpx.Response(404, json={"error": {"type": "invalid_request_error"}})

    def paths(self):
        return [p for p, _, _ in self.requests]


@pytest.fixture
def fake_stripe(settings, monkeypatch, fake_sim):
    settings.STRIPE_SECRET_KEY = KEY
    fake = FakeStripe()
    monkeypatch.setattr(stripe_adapter, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def set_mode(mode):
    RoutingPolicy.objects.update_or_create(name="default", defaults={"mode": mode})


def network(acquirer=True, switch="up", age=0):
    NetworkCheck.objects.update_or_create(name="network", defaults={
        "checked_at": timezone.now() - timedelta(seconds=age), "reachable": acquirer,
        "report": {"nodes": {"acquirer": {"status": "up"}, "switch": {"status": switch},
                             "issuer": {"status": "up"}}} if acquirer else {}})


def pay(shop, number="4242424242424242", expiry_year=2030, amount=4590):
    from conftest import valid_body

    payment = Payment.objects.get(
        public_id=shop.create_payment(valid_body(amount=amount)).json()["id"])
    browser = APIClient()
    base = f"/checkout/{payment.checkout_session_id}"
    card = {"number": number, "expiry_month": 12, "expiry_year": expiry_year, "cvc": "123",
            "privacy_consent": True}
    assert browser.post(f"{base}/card", card, format="json").status_code == 200
    assert browser.post(f"{base}/submit", {}, format="json").status_code == 200
    payment.refresh_from_db()
    return payment


def post(shop, payment, action, body=None):
    return shop.post(f"/v1/payments/{payment.public_id}/{action}", body or {}, format="json",
                     headers={"Idempotency-Key": str(uuid.uuid4())})


def sim_paths(fake_sim):
    return [path for _, path, _ in fake_sim.requests]


# --- which cards Stripe can stand in for ------------------------------------------------------

@pytest.mark.parametrize(("number", "method"), [
    ("4242424242424242", cards.VISA), ("5555555555554444", cards.MASTERCARD),
    ("4000000000009995", cards.NO_FUNDS), ("4000000000000002", cards.DECLINED),
    ("4242420012345678", cards.VISA), ("5555550012345678", cards.MASTERCARD),
    ("4000009912345678", cards.NO_FUNDS),
    ("4000000000000119", None), ("4000000000003220", None), ("4000322012345678", None),
    ("4571201234567890", None), ("4571301234567890", None), ("5112340012345678", None),
    ("4111111111111111", None)])
def test_only_cards_with_a_stripe_twin_can_go_there(number, method):
    class Card:
        expiry_month, expiry_year = 12, 2030

    Card.number = number
    assert cards.stripe_method(Card) == method


def test_a_saved_card_token_or_an_expired_card():
    class Token:
        number, expiry_month, expiry_year, cryptogram = "4242424242424242", 12, 2030, "c"

    class Old:
        number, expiry_month, expiry_year = "4242424242424242", 1, 2020

    assert cards.stripe_method(Token) is None
    assert cards.stripe_method(Old) == cards.EXPIRED


def test_only_a_test_mode_key_counts(settings):
    settings.STRIPE_SECRET_KEY = ""
    assert not stripe_adapter.configured()
    settings.STRIPE_SECRET_KEY = "sk_live_" + "x" * 40
    assert not stripe_adapter.configured()
    settings.STRIPE_SECRET_KEY = KEY
    assert stripe_adapter.configured()


# --- the policy -------------------------------------------------------------------------------

def test_failover_keeps_payments_on_our_network_while_it_is_up(shop, fake_stripe, fake_sim):
    network()
    payment = pay(shop)
    assert payment.status == "authorised" and payment.acquirer == "securepay"
    assert fake_stripe.requests == [] and "/sim/authorise" in sim_paths(fake_sim)


@pytest.mark.parametrize(("acquirer", "switch", "reason"), [
    (False, "unknown", "failover_acquirer_down"), (True, "down", "failover_switch_down")])
def test_failover_sends_the_payment_to_stripe_when_our_network_is_down(
        shop, fake_stripe, fake_sim, acquirer, switch, reason):
    network(acquirer=acquirer, switch=switch)
    payment = pay(shop)
    assert payment.status == "authorised"
    assert (payment.acquirer, payment.acquirer_method, payment.route_reason) == (
        "stripe", cards.VISA, reason)
    assert "/sim/authorise" not in sim_paths(fake_sim)
    path, form, key = fake_stripe.requests[0]
    op = Operation.objects.get(payment=payment)
    assert path == "/v1/payment_intents" and key == op.public_id
    assert form["capture_method"] == "manual" and form["currency"] == "sgd"
    assert form["payment_method"] == cards.VISA and form["amount"] == "4590"
    assert "number" not in json.dumps(form) and "4242" not in json.dumps(form)
    assert op.simulator_reference.startswith("pi_") and op.evidence_signature == ""
    assert json.loads(op.evidence_body)["acquirer"] == "stripe"
    assert AuditEvent.objects.filter(action="payment.routed", target_id=payment.public_id,
                                     details__reason=reason).exists()


def test_a_down_issuer_alone_stays_on_our_network_for_stand_in(shop, fake_stripe):
    NetworkCheck.objects.update_or_create(name="network", defaults={
        "checked_at": timezone.now(), "reachable": True,
        "report": {"nodes": {"acquirer": {"status": "up"}, "switch": {"status": "up"},
                             "issuer": {"status": "down"}}}})
    assert pay(shop).acquirer == "securepay"


def test_an_old_health_check_is_not_trusted(shop, fake_stripe):
    network(acquirer=False, age=120)
    assert pay(shop).acquirer == "securepay"


def test_cards_stripe_cannot_take_stay_even_in_stripe_mode(shop, fake_stripe):
    set_mode("stripe")
    assert pay(shop, "4000000000003220").acquirer == "securepay"
    assert fake_stripe.requests == []


def test_securepay_mode_or_no_key_never_uses_stripe(shop, fake_stripe, settings):
    network(acquirer=False)
    set_mode("securepay")
    assert pay(shop).acquirer == "securepay"
    set_mode("stripe")
    settings.STRIPE_SECRET_KEY = ""
    assert pay(shop).acquirer == "securepay"
    assert fake_stripe.requests == []


# --- the whole life of a Stripe payment ---------------------------------------------------------

def test_capture_and_refund_follow_the_payment_to_stripe(shop, fake_stripe, fake_sim):
    set_mode("stripe")
    payment = pay(shop)
    assert payment.status == "authorised" and payment.acquirer == "stripe"
    r = post(shop, payment, "capture")
    assert r.status_code == 200 and r.json()["status"] == "captured", r.content
    r = post(shop, payment, "refunds", {"amount": 1000})
    assert r.status_code == 201 and r.json()["status"] == "completed", r.content
    intent = Operation.objects.get(payment=payment, type="authorise").simulator_reference
    assert fake_stripe.paths() == ["/v1/payment_intents",
                                   f"/v1/payment_intents/{intent}/capture", "/v1/refunds"]
    refund_form = fake_stripe.requests[2][1]
    assert refund_form["amount"] == "1000"
    assert not any(p.startswith("/sim/") and p != "/sim/network/health"
                   for p in sim_paths(fake_sim))


def test_cancel_goes_to_stripe(shop, fake_stripe):
    set_mode("stripe")
    payment = pay(shop)
    r = post(shop, payment, "cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled", r.content
    assert fake_stripe.paths()[-1].endswith("/cancel")


@pytest.mark.parametrize(("number", "expiry_year", "reason"), [
    ("4000000000009995", 2030, "insufficient_funds"),
    ("4000000000000002", 2030, "card_declined")])
def test_a_stripe_decline_declines_the_payment(shop, fake_stripe, number, expiry_year,
                                               reason):
    set_mode("stripe")
    payment = pay(shop, number, expiry_year)
    assert payment.status == "declined" and payment.outcome_reason == "card_declined"
    op = Operation.objects.get(payment=payment)
    assert json.loads(op.evidence_body)["decline_reason"] == reason


def test_a_lost_stripe_reply_is_recovered_with_the_same_idempotency_key(shop, fake_stripe):
    set_mode("stripe")
    fake_stripe.down = True
    payment = pay(shop)
    assert payment.status == "unresolved" and payment.acquirer == "stripe"
    fake_stripe.down = False
    Operation.objects.filter(status="unresolved").update(
        next_check_at=timezone.now() - timedelta(seconds=1))
    assert reconciliation.reconcile_due() == 1
    payment.refresh_from_db()
    assert payment.status == "authorised"
    op = Operation.objects.get(payment=payment)
    assert [k for _, _, k in fake_stripe.requests] == [op.public_id]

    # A second replay gets Stripe's saved answer: still one PaymentIntent.
    assert stripe_adapter.status_query(op).record["simulator_reference"] == \
        op.simulator_reference
    assert len(fake_stripe.intents) == 1


def test_stripe_refusing_the_key_is_not_processed(shop, fake_stripe, monkeypatch):
    set_mode("stripe")
    monkeypatch.setattr(stripe_adapter, "TRANSPORT", httpx.MockTransport(
        lambda request: httpx.Response(401, json={"error": {
            "type": "invalid_request_error", "message": "Invalid API Key provided"}})))
    payment = pay(shop)
    assert payment.status == "declined" and payment.outcome_reason == "not_processed"


# --- the administrators' switch ---------------------------------------------------------------

def test_admin_reads_and_changes_the_policy(staff_client, fake_stripe):
    client = staff_client("administrator")
    r = client.get("/internal/routing")
    assert r.status_code == 200
    data = r.json()
    assert (data["mode"], data["stripe_configured"]) == ("failover", True)
    assert KEY not in json.dumps(data)
    r = client.put("/internal/routing", {"mode": "stripe"},
                   content_type="application/json")
    assert r.status_code == 200 and r.json()["mode"] == "stripe"
    assert service.policy().mode == "stripe"
    assert AuditEvent.objects.filter(action="routing.policy_changed",
                                     details__to="stripe").exists()
    assert client.put("/internal/routing", {"mode": "x"},
                      content_type="application/json").status_code == 400
    assert staff_client("fraud_analyst").get("/internal/routing").status_code == 403


def test_stripe_check_command(settings, monkeypatch):
    from io import StringIO

    from django.core.management import CommandError, call_command

    settings.STRIPE_SECRET_KEY = ""
    with pytest.raises(CommandError, match="No Stripe key"):
        call_command("stripe_check")
    settings.STRIPE_SECRET_KEY = KEY
    monkeypatch.setattr(stripe_adapter, "TRANSPORT", httpx.MockTransport(
        lambda request: httpx.Response(200, json={"object": "balance", "livemode": False})))
    out = StringIO()
    call_command("stripe_check", stdout=out)
    assert "Stripe sandbox OK" in out.getvalue() and KEY not in out.getvalue()
