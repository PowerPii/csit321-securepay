# ruff: noqa: F811 (pytest fixtures imported from apps.passkeys.tests)
"""v2 network tokens: save a card with a passkey, pay with its token (docs/v2/NETWORK-TOKENS.md).

The authenticator is apps/passkeys/testing.py (real WebAuthn checks); the bank's token
service is the FakeSimulator in conftest.py.
"""
import pytest
from django.core import mail
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.events.emails import send_due
from apps.passkeys.tests import BIG, add_passkey, device, jane, post, signed_in  # noqa: F401
from apps.payments.models import Payment
from apps.tokens.models import SavedCard
from apps.vault.models import StoredCard

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

CARD = {"number": "4242424242424242", "expiry_month": 12, "expiry_year": 2030, "cvc": "123"}


def save_card(client, authenticator, **card):
    options = post(client, "/customer/cards/options").json()["options"]
    return post(client, "/customer/cards/save",
                {**CARD, **card, "credential": authenticator.get(options)})


def checkout(shop, amount=4590):
    from conftest import valid_body

    payment = Payment.objects.get(public_id=shop.create_payment(
        valid_body(amount=amount)).json()["id"])
    return payment, f"/checkout/{payment.checkout_session_id}"


def pay_saved(client, base, authenticator, card_id, **extra):
    options = post(client, f"{base}/saved-card/options", {"saved_card": card_id})
    assert options.status_code == 200, options.content
    return post(client, f"{base}/saved-card/pay", {
        "saved_card": card_id, "privacy_consent": True,
        "credential": authenticator.get(options.json()["options"]), **extra})


@pytest.fixture
def saved(jane, fake_sim):
    client, authenticator = jane
    r = save_card(client, authenticator)
    assert r.status_code == 201, r.content
    return client, authenticator, r.json()


# --- saving a card -----------------------------------------------------------------------------

def test_a_card_is_saved_as_a_device_bound_token_and_no_number_is_kept(saved, fake_sim):
    client, _, card = saved
    assert card["brand"] == "visa" and card["last4"] == "4242"
    assert card["network_token"]["last4"] != "4242" and card["device"] == "Jane's phone"
    row = SavedCard.objects.get(public_id=card["id"])
    assert "4242424242424242" not in str(row.__dict__)
    assert not StoredCard.objects.using("vault").exists()  # the vault is not used at all
    sent = next(b for _, p, b in fake_sim.requests if p == "/sim/tokens")
    assert "cvc" not in sent and len(sent["device_id"]) == 64
    listed = client.get("/customer/cards").json()
    assert [c["id"] for c in listed["data"]] == [card["id"]] and listed["has_passkey"]
    send_due()
    assert any("card was saved" in m.subject for m in mail.outbox)
    assert AuditEvent.objects.filter(action="customer.card_saved").count() == 1


def test_saving_needs_a_passkey_and_a_good_card(fake_sim):
    client = signed_in()
    r = post(client, "/customer/cards/options")
    assert r.status_code == 409 and r.json()["error"]["code"] == "passkey_required"
    assert post(APIClient(), "/customer/cards/options").status_code == 401
    authenticator = device()
    add_passkey(client, authenticator)
    r = save_card(client, authenticator, number="4242424242424241")
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_card_number"
    r = save_card(client, authenticator, number="4000000000000002")  # the bank refuses
    assert r.status_code == 400 and r.json()["error"]["code"] == "card_not_saved"
    assert not SavedCard.objects.exists()


def test_another_accounts_passkey_cannot_save_to_this_account(jane, fake_sim):
    client, _ = jane
    stranger = device()
    add_passkey(signed_in("ali@example.com"), stranger)
    r = save_card(client, stranger)
    assert r.status_code == 400 and r.json()["error"]["code"] == "passkey_failed"


def test_a_bank_that_does_not_answer_saves_nothing(jane, fake_sim):
    client, authenticator = jane
    fake_sim.tokens_mode = "hang"
    r = save_card(client, authenticator)
    assert r.status_code == 503 and r.json()["error"]["code"] == "issuer_unavailable"
    assert not SavedCard.objects.exists()


# --- paying with it ----------------------------------------------------------------------------

def test_a_saved_card_pays_with_its_token_and_cryptogram(saved, shop, fake_sim):
    client, authenticator, card = saved
    payment, base = checkout(shop)
    offered = client.get(f"{base}/saved-cards").json()
    assert [c["id"] for c in offered["data"]] == [card["id"]]
    r = pay_saved(client, base, authenticator, card["id"])
    assert r.status_code == 200, r.content
    data = r.json()
    assert (data["status"], data["result"]) == ("authorised", "approved")
    assert data["card"] == {"brand": "visa", "last4": "4242",
                            "network_token_last4": card["network_token"]["last4"]}
    sent = next(b for _, p, b in fake_sim.requests if p == "/sim/authorise")
    assert set(sent["card"]) == {"number", "expiry_month", "expiry_year", "cryptogram"}
    assert sent["card"]["number"].startswith("489537")  # the token, never the card
    payment.refresh_from_db()
    assert payment.customer.email == "jane@example.com" and payment.card_token.startswith("tok_")
    assert not StoredCard.objects.using("vault").exists()
    assert payment.network_token_last4 == card["network_token"]["last4"]
    assert payment.card_fingerprint == SavedCard.objects.get().fingerprint
    assert SavedCard.objects.get().last_used_at is not None


def test_only_the_cards_own_passkey_can_pay(saved, shop, fake_sim):
    client, _, card = saved
    other_device = device()
    assert add_passkey(client, other_device).status_code == 201  # same shopper, new phone
    _, base = checkout(shop)
    options = post(client, f"{base}/saved-card/options", {"saved_card": card["id"]}).json()
    assert len(options["options"]["allowCredentials"]) == 1  # the bound device only
    r = post(client, f"{base}/saved-card/pay", {
        "saved_card": card["id"], "privacy_consent": True,
        "credential": other_device.get(options["options"])})
    assert r.status_code == 400 and r.json()["error"]["code"] == "passkey_failed"
    assert "/sim/authorise" not in [p for _, p, _ in fake_sim.requests]


def test_a_risky_payment_with_a_saved_card_is_already_verified(saved, shop, fake_sim):
    client, authenticator, card = saved
    payment, base = checkout(shop, amount=BIG)  # over the S$500 verification rule
    data = pay_saved(client, base, authenticator, card["id"]).json()
    assert data["status"] == "authorised"
    verified = AuditEvent.objects.get(target_id=payment.public_id, action="payment.verified")
    assert verified.details["method"] == "passkey_saved_card"
    assert not [m for m in mail.outbox if "verification code" in m.subject]


def test_a_stranger_with_the_checkout_link_sees_no_saved_cards(saved, shop, fake_sim):
    _, _, card = saved
    _, base = checkout(shop)
    stranger = APIClient()
    assert stranger.get(f"{base}/saved-cards").json()["data"] == []
    r = post(stranger, f"{base}/saved-card/options", {"saved_card": card["id"]})
    assert r.status_code == 401


def test_a_removed_card_can_no_longer_pay_and_its_token_is_deleted(saved, shop, fake_sim):
    client, _, card = saved
    assert post(client, f"/customer/cards/{card['id']}/remove").status_code == 204
    assert client.get("/customer/cards").json()["data"] == []
    assert next(iter(fake_sim.tokens.values()))["status"] == "deleted"
    _, base = checkout(shop)
    r = post(client, f"{base}/saved-card/options", {"saved_card": card["id"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "saved_card_not_found"


def test_removing_the_passkey_removes_its_cards(saved, fake_sim):
    client, _, card = saved
    passkey_id = client.get("/customer/passkeys").json()["data"][0]["id"]
    assert post(client, f"/customer/passkeys/{passkey_id}/remove").status_code == 204
    assert SavedCard.objects.get(public_id=card["id"]).status == "removed"
    assert next(iter(fake_sim.tokens.values()))["status"] == "deleted"


def test_a_bank_that_does_not_answer_at_payment_changes_nothing(saved, shop, fake_sim):
    client, authenticator, card = saved
    payment, base = checkout(shop)
    fake_sim.tokens_mode = "hang"
    r = pay_saved(client, base, authenticator, card["id"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "issuer_unavailable"
    payment.refresh_from_db()
    assert payment.status == "created"
