"""v2: SecurePay takes the cards Kopi Bank issued, checked before a card is vaulted."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.payments.models import Payment
from apps.redteam.models import RedTeamPayment, RedTeamRun
from apps.vault import accepted
from apps.vault.models import StoredCard
from conftest import valid_body

pytestmark = pytest.mark.django_db(databases=["default", "vault"])



def luhn(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return body + str((10 - total % 10) % 10)


@pytest.fixture
def payment(shop):
    def make(livemode=False):
        r = shop.create_payment(valid_body())
        assert r.status_code == 201, r.content
        Payment.objects.filter(public_id=r.json()["id"]).update(livemode=livemode)
        return Payment.objects.get(public_id=r.json()["id"])
    return make


def add_card(payment, number):
    return APIClient().post(f"/checkout/{payment.checkout_session_id}/card",
                            {"number": number, "expiry_month": 12, "expiry_year": 2030,
                             "cvc": "123", "privacy_consent": True}, format="json")


def test_the_rule():
    debit, virtual = luhn("457130000000000"), luhn("457120000000000")
    shopper = luhn("511234000000000")
    for number in (debit, virtual):
        assert accepted.accepted(number, livemode=True)
    assert not accepted.accepted("4242424242424242", livemode=True)
    assert accepted.accepted("4242 4242 4242 4242", livemode=False)
    assert accepted.accepted(luhn("424242000000000"), livemode=False)  # a demo range
    assert not accepted.accepted(luhn("411111111111111"), livemode=False)
    assert not accepted.accepted(shopper, livemode=False)
    assert accepted.accepted(shopper, livemode=False, red_team_drill=True)
    assert not accepted.accepted(shopper, livemode=True, red_team_drill=True)


def test_a_card_from_another_bank_is_never_vaulted(payment):
    p = payment()
    r = add_card(p, luhn("411111111111111"))
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "card_not_accepted"
    assert r.json()["error"]["param"] == "number"
    assert "Kopi Bank" in r.json()["error"]["message"]
    assert StoredCard.objects.using("vault").count() == 0
    event = AuditEvent.objects.get(action="checkout.card_not_accepted")
    assert event.details == {"bin": "411111", "last4": "1111"}


def test_live_payments_take_kopi_bank_cards_only(payment):
    live = payment(livemode=True)
    assert add_card(live, "4242424242424242").json()["error"]["code"] == "card_not_accepted"
    assert StoredCard.objects.using("vault").count() == 0
    assert add_card(live, luhn("457130000000000")).status_code == 200
    assert add_card(payment(), "4242424242424242").status_code == 200  # test mode


def test_shopper_bank_cards_only_on_a_red_team_drill(payment, shop):
    shopper = luhn("511234000000000")
    assert add_card(payment(), shopper).json()["error"]["code"] == "card_not_accepted"
    p = payment()
    run = RedTeamRun.objects.create(merchant=shop.merchant, api_key=shop.api_key,
                                    scenario="bin_attack", token_hash="x" * 64,
                                    expires_at=timezone.now() + timedelta(hours=1))
    RedTeamPayment.objects.create(run=run, payment=p, kind="legit", scenario="bin_attack")
    assert add_card(p, shopper).status_code == 200


def test_a_badly_typed_number_gets_the_usual_answer(payment):
    r = add_card(payment(), "4111 1111 1111 1112")
    assert r.json()["error"]["code"] == "invalid_card_number"
