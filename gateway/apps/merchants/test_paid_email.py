"""v2 small-merchant revision: the "You got paid" email to the seller."""
import pytest

from apps.accounts.models import Role
from apps.common import crypto
from apps.events.models import OutboundEmail
from apps.ledger.models import JournalEntry
from apps.merchants import paid_email
from apps.merchants.models import ApiKey, Merchant
from apps.payments.models import Operation
from apps.payments.settlement import apply_settlement_answer
from apps.refunds.tests import captured_payment
from conftest import MerchantClient, make_staff_user

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

Kind = OutboundEmail.Kind


def body_of(email) -> str:
    return crypto.decrypt(email.body_encrypted)  # bodies are kept encrypted until sent


def paid_emails():
    return OutboundEmail.objects.filter(kind=Kind.PAYMENT_RECEIVED).order_by("to")


def test_one_email_per_seller_address_when_a_payment_is_captured(shop, other_shop, fake_sim):
    Merchant.objects.filter(pk=shop.merchant.pk).update(contact_email="Owner@Tote.sg")
    make_staff_user("owner@tote.sg", Role.MERCHANT_OPERATOR, merchant=shop.merchant)
    make_staff_user("helper@tote.sg", Role.MERCHANT_OPERATOR, merchant=shop.merchant)
    make_staff_user("someone@else.sg", Role.MERCHANT_OPERATOR, merchant=other_shop.merchant)
    payment = captured_payment(shop)
    emails = list(paid_emails())
    assert [e.to for e in emails] == ["helper@tote.sg", "owner@tote.sg"]
    assert all(e.payment_id == payment.pk for e in emails)
    assert emails[0].subject == "[Test] You got paid S$45.90 for order ORD-10042"


def test_the_body_says_what_reached_the_balance_and_never_the_shopper(shop, fake_sim,
                                                                     settings):
    Merchant.objects.filter(pk=shop.merchant.pk).update(contact_email="owner@tote.sg")
    payment = captured_payment(shop)
    body = body_of(paid_emails().get())
    assert "You got paid S$45.90 for order ORD-10042." in body
    assert "S$39.68 is now in your balance, after our fee of S$1.63." in body
    assert "S$4.59 is held for" in body
    assert "next automatic payout, each day after 9 AM" in body
    assert f"Reference:  {payment.reference}" in body
    assert f"{settings.DASHBOARD_URL}/payments/{payment.public_id}/refund" in body
    assert "ending 4242" in body and "4242424242424242" not in body
    assert "alex@example.com" not in body  # the shopper's address is theirs, not the seller's
    assert "This was a test payment" in body


def test_no_email_before_capture_and_none_without_an_address(shop, fake_sim):
    captured_payment(shop)  # no contact email, no operators
    assert not paid_emails().exists()


def test_a_repeated_capture_answer_sends_nothing_twice(shop, fake_sim):
    Merchant.objects.filter(pk=shop.merchant.pk).update(contact_email="owner@tote.sg")
    payment = captured_payment(shop)
    operation = Operation.objects.get(payment=payment, type=Operation.Type.CAPTURE)
    apply_settlement_answer(operation.pk, answer=None)  # already settled: returns at once
    assert paid_emails().count() == 1


def test_live_payments_have_no_test_label(shop, fake_sim):
    api_key, plaintext = ApiKey.issue(shop.merchant, livemode=True)
    live = MerchantClient(shop.merchant, api_key, plaintext, shop.secret)
    Merchant.objects.filter(pk=shop.merchant.pk).update(contact_email="owner@tote.sg")
    captured_payment(live)
    email = paid_emails().get()
    assert email.subject == "You got paid S$45.90 for order ORD-10042"
    assert "test payment" not in body_of(email)


def _payment(**fields):
    from apps.payments.models import Payment

    defaults = {"line_items": [], "description": "", "order_reference": "", "reference": "R1"}
    return Payment(**{**defaults, **fields})


@pytest.mark.parametrize("fields, expected", [
    ({"line_items": [{"name": "Tote bag", "quantity": 1}]}, "Tote bag"),
    ({"line_items": [{"name": "Tote bag", "quantity": 2}]}, "Tote bag x 2"),
    ({"line_items": [{"name": "Tote bag"}, {"name": "Mug"}, {"name": "Pin"}]},
     "Tote bag and 2 more items"),
    ({"line_items": [{"name": "Tote bag"}, {"name": "Mug"}]}, "Tote bag and 1 more item"),
    ({"description": "Commission: cat portrait"}, "Commission: cat portrait"),
    ({"order_reference": "ORD-7"}, "order ORD-7"),
    ({}, "R1"),
])
def test_what_the_payment_was_for(fields, expected):
    assert paid_email.what_for(_payment(**fields)) == expected


def test_a_long_item_name_is_cut_in_the_subject():
    payment = _payment(line_items=[{"name": "A very long item name " * 5}], amount=500,
                       currency="SGD", livemode=True)
    subject = paid_email.subject_for(payment)
    assert subject.startswith("You got paid S$5.00 for A very long")
    assert subject.endswith("...") and len(subject) < 100


def test_a_seller_with_a_payout_wait_is_told_when_the_money_goes_out(shop, fake_sim,
                                                                    settings, monkeypatch):
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "PAYOUT_WAIT_DAYS": {"business": 0, "personal": 7}}
    monkeypatch.setattr(Merchant, "seller_tier", "personal", raising=False)
    Merchant.objects.filter(pk=shop.merchant.pk).update(contact_email="owner@tote.sg")
    payment = captured_payment(shop)
    body = body_of(paid_emails().get())
    assert "first automatic payout after" in body
    entry = JournalEntry.objects.get(payment=payment, kind=JournalEntry.Kind.CAPTURE)
    assert paid_email.body_for(payment, entry) == body
