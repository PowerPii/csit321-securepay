# ruff: noqa: F811 (pytest fixtures imported from apps.passkeys.tests and apps.tokens.tests)
"""v2 agentic payments: an AI agent pays under a shopper's mandate (docs/v2/AGENTIC.md).

The shopper's authenticator is apps/passkeys/testing.py (real WebAuthn checks), the bank's
token service the FakeSimulator in conftest.py, and the agent a real Ed25519 key.
"""
import time
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.core import mail
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.events.emails import send_due
from apps.mandates import signing
from apps.mandates.models import AgentAttempt, Mandate
from apps.passkeys.tests import BIG, add_passkey, device, jane, post, signed_in  # noqa: F401
from apps.payments.models import Payment
from apps.tokens.tests import checkout, pay_saved, saved  # noqa: F401

pytestmark = pytest.mark.django_db(databases=["default", "vault"])


class Agent:
    def __init__(self):
        self.key = Ed25519PrivateKey.generate()
        self.public = signing.b64url_encode(
            self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))

    def request(self, mandate_id, session_id, amount, currency="SGD", signed_at=None,
                nonce=None):
        signed_at = int(time.time()) if signed_at is None else signed_at
        nonce = nonce or uuid.uuid4().hex
        payload = signing.message(mandate_id, session_id, amount, currency, signed_at, nonce)
        return {"mandate": mandate_id, "amount": amount, "currency": currency,
                "signed_at": signed_at, "nonce": nonce,
                "signature": signing.b64url_encode(self.key.sign(payload))}


def agent_pay(payment, body):
    # The agent is a script: no cookies, no Origin, just signed JSON.
    return APIClient().post(f"/checkout/{payment.checkout_session_id}/agent-pay", body,
                            format="json")


@pytest.fixture
def shopper(saved, shop, fake_sim):
    """Jane, with a saved card, who has paid the demo shop once while signed in."""
    client, authenticator, card = saved
    _, base = checkout(shop)
    assert pay_saved(client, base, authenticator, card["id"]).json()["status"] == "authorised"
    return client, authenticator, card


def give_mandate(client, authenticator, card, agent, shop, *, per_payment=5000,
                 total=5000, days=7):
    listed = client.get("/customer/agents").json()
    merchant = listed["shops"][0]["id"]
    r = post(client, "/customer/agents/options", {
        "agent_name": "Shopping assistant", "agent_key": agent.public, "merchant": merchant,
        "saved_card": card["id"], "per_payment_limit": per_payment, "total_limit": total,
        "days": days})
    assert r.status_code == 200, r.content
    pending = r.json()
    assert pending["mandate"]["status"] == "pending"
    r = post(client, "/customer/agents/approve", {
        "mandate": pending["mandate"]["id"],
        "credential": authenticator.get(pending["options"])})
    assert r.status_code == 200, r.content
    return r.json()


@pytest.fixture
def mandate(shopper, shop):
    client, authenticator, card = shopper
    agent = Agent()
    return client, agent, give_mandate(client, authenticator, card, agent, shop)


def test_the_shopper_gives_an_agent_a_mandate_with_their_passkey(mandate, shop):
    client, _agent, m = mandate
    assert m["status"] == "active" and m["agent"]["name"] == "Shopping assistant"
    assert (m["per_payment_limit"], m["total_limit"], m["remaining"]) == (5000, 5000, 5000)
    assert m["shop"]["id"] == shop.merchant.public_id
    listed = client.get("/customer/agents").json()
    assert [x["id"] for x in listed["data"]] == [m["id"]]
    assert AuditEvent.objects.filter(action="customer.mandate_approved").count() == 1
    send_due()
    assert any("spending mandate" in x.subject for x in mail.outbox)


def test_an_agent_buys_inside_its_mandate_and_is_refused_past_it(mandate, shop, fake_sim):
    """The roadmap's demo: S$45.90 goes through; an S$80 try is refused for the mandate."""
    client, agent, m = mandate
    payment, _ = checkout(shop, amount=4590)
    r = agent_pay(payment, agent.request(m["id"], payment.checkout_session_id, 4590))
    assert r.status_code == 200, r.content
    assert (r.json()["status"], r.json()["result"]) == ("authorised", "approved")
    sent = [b for _, p, b in fake_sim.requests if p == "/sim/authorise"][-1]
    assert sent["card"]["number"].startswith("489537")  # the network token, never the card
    payment.refresh_from_db()
    assert payment.customer.email == "jane@example.com"

    big, _ = checkout(shop, amount=8000)
    r = agent_pay(big, agent.request(m["id"], big.checkout_session_id, 8000))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mandate_amount_over_limit"
    big.refresh_from_db()
    assert big.status == "created" and not big.card_token  # nothing reached the network

    rest, _ = checkout(shop, amount=500)  # S$45.90 + S$5.00 > S$50.00
    r = agent_pay(rest, agent.request(m["id"], rest.checkout_session_id, 500))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mandate_total_reached"

    seen = client.get("/customer/agents").json()["data"][0]
    assert (seen["spent"], seen["remaining"]) == (4590, 410)
    assert [(a["outcome"], a["reason"]) for a in seen["attempts"]] == [
        ("refused", "mandate_total_reached"), ("refused", "mandate_amount_over_limit"),
        ("paid", None)]
    assert seen["attempts"][2]["payment"]["status"] == "authorised"
    assert AuditEvent.objects.filter(action="payment.agent_refused").count() == 2


def test_only_the_agents_key_and_a_fresh_signature_pay(mandate, shop):
    _, agent, m = mandate
    payment, _ = checkout(shop)
    sid = payment.checkout_session_id
    stranger = Agent()
    for body, code in [
        (stranger.request(m["id"], sid, 4590), "agent_signature_invalid"),
        ({**agent.request(m["id"], sid, 4590), "amount": 459}, "agent_signature_invalid"),
        (agent.request(m["id"], "cs_" + "A" * 24, 4590), "agent_signature_invalid"),
        (agent.request("mdt_" + "A" * 24, sid, 4590), "agent_signature_invalid"),
        (agent.request(m["id"], sid, 4590, signed_at=int(time.time()) - 3600),
         "agent_signature_stale"),
    ]:
        r = agent_pay(payment, body)
        assert r.status_code == 401 and r.json()["error"]["code"] == code, body
    assert not AgentAttempt.objects.exists()  # not the agent: nothing to show the shopper
    r = agent_pay(payment, agent.request(m["id"], sid, 9999))  # signed, but not the order
    assert r.status_code == 400 and r.json()["error"]["code"] == "amount_mismatch"


def test_a_nonce_works_once(mandate, shop):
    _, agent, m = mandate
    first, _ = checkout(shop, amount=1000)
    body = agent.request(m["id"], first.checkout_session_id, 1000, nonce="n" * 20)
    assert agent_pay(first, body).status_code == 200
    second, _ = checkout(shop, amount=1000)
    r = agent_pay(second, agent.request(m["id"], second.checkout_session_id, 1000,
                                        nonce="n" * 20))
    assert r.status_code == 409 and r.json()["error"]["code"] == "agent_nonce_reused"


def test_a_revoked_or_ended_mandate_pays_nothing(mandate, shop):
    client, agent, m = mandate
    r = post(client, f"/customer/agents/{m['id']}/revoke")
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    payment, _ = checkout(shop)
    r = agent_pay(payment, agent.request(m["id"], payment.checkout_session_id, 4590))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mandate_revoked"

    from datetime import timedelta

    from django.utils import timezone
    Mandate.objects.filter(public_id=m["id"]).update(
        status="active", valid_until=timezone.now() - timedelta(minutes=1))
    assert client.get("/customer/agents").json()["data"][0]["status"] == "expired"
    r = agent_pay(payment, agent.request(m["id"], payment.checkout_session_id, 4590))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mandate_expired"


def test_removing_the_card_revokes_its_mandates(mandate, shop):
    client, _agent, m = mandate
    assert post(client, f"/customer/cards/{m['card']['id']}/remove").status_code == 204
    assert Mandate.objects.get(public_id=m["id"]).status == "revoked"


def test_a_mandate_is_for_one_shop_and_never_for_age_restricted_goods(mandate, shop,
                                                                     other_shop):
    from conftest import valid_body

    _, agent, m = mandate
    adult = Payment.objects.get(public_id=shop.create_payment(
        {**valid_body(amount=1000), "minimum_age": 18}).json()["id"])
    r = agent_pay(adult, agent.request(m["id"], adult.checkout_session_id, 1000))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mandate_age_restricted"
    payment, _ = checkout(other_shop, amount=1000)
    r = agent_pay(payment, agent.request(m["id"], payment.checkout_session_id, 1000))
    assert r.status_code == 403 and r.json()["error"]["code"] == "mandate_wrong_shop"


def test_terms_are_checked_and_approved_only_by_the_cards_passkey(shopper, shop):
    client, _authenticator, card = shopper
    agent = Agent()
    merchant = client.get("/customer/agents").json()["shops"][0]["id"]
    good = {"agent_name": "Bot", "agent_key": agent.public, "merchant": merchant,
            "saved_card": card["id"], "per_payment_limit": 5000, "total_limit": 5000,
            "days": 7}
    for change, code in [({"agent_key": "not-a-key"}, "invalid_agent_key"),
                         ({"merchant": "mer_nope"}, "invalid_shop"),
                         ({"per_payment_limit": 6000}, "invalid_amount"),
                         ({"total_limit": 100_001}, "invalid_amount"),
                         ({"days": 31}, "invalid_days"),
                         ({"agent_name": " "}, "invalid_agent_name")]:
        r = post(client, "/customer/agents/options", {**good, **change})
        assert r.status_code == 400 and r.json()["error"]["code"] == code, change
    pending = post(client, "/customer/agents/options", good).json()
    other = device()
    add_passkey(client, other)  # Jane's second passkey is not the card's
    r = post(client, "/customer/agents/approve", {
        "mandate": pending["mandate"]["id"], "credential": other.get(pending["options"])})
    assert r.status_code == 400 and r.json()["error"]["code"] == "passkey_failed"
    assert Mandate.objects.get(public_id=pending["mandate"]["id"]).status == "pending"
    assert client.get("/customer/agents").json()["data"] == []  # pending is not listed
    assert post(APIClient(), "/customer/agents/options", good).status_code == 401


def test_the_dashboard_shows_which_agent_paid(mandate, shop, staff_client):
    _, agent, m = mandate
    payment, _ = checkout(shop, amount=1000)
    assert agent_pay(payment, agent.request(m["id"], payment.checkout_session_id,
                                            1000)).status_code == 200
    detail = staff_client("administrator").get(f"/internal/payments/{payment.public_id}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["agent"]["name"] == "Shopping assistant"


def _agent_script():
    """agent/agent.py, the laptop script, loaded as a module: its requests must check here."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "agent" / "agent.py"
    spec = importlib.util.spec_from_file_location("securepay_demo_agent", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_agent_scripts_signed_request_pays(shopper, shop, fake_sim):
    script = _agent_script()
    client, authenticator, card = shopper
    key = Ed25519PrivateKey.generate()

    class ScriptAgent:
        public = script.public_key(key)

    m = give_mandate(client, authenticator, card, ScriptAgent, shop)
    payment, _ = checkout(shop, amount=3480)
    body = script.sign_request(key, m["id"], payment.checkout_session_id, 3480, "SGD")
    r = agent_pay(payment, body)
    assert r.status_code == 200 and r.json()["result"] == "approved", r.content
    catalogue = [{"sku": "SPK-01", "name": "Volt Go Speaker", "price": 8900, "in_stock": 3,
                  "age_restricted": False},
                 {"sku": "MOUSE-01", "name": "Wireless mouse", "price": 2990, "in_stock": 3,
                  "age_restricted": False},
                 {"sku": "GAME-M18", "name": "Night Circuit (M18 game code)", "price": 6990,
                  "in_stock": 3, "age_restricted": True}]
    assert script.choose(catalogue, "wireless mouse", None)["sku"] == "MOUSE-01"
    with pytest.raises(SystemExit):
        script.choose(catalogue, "night circuit", None)  # never age-restricted goods
