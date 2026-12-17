"""v2 simulated PayNow at Kopi Bank (docs/v2/PAYNOW.md). Nothing here is real PayNow."""
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.bank.models import BankAccount, BankTransaction, PayNowRequest
from apps.bank.test_personal import HOST, post, sign_up
from apps.common.http import rfc3339
from apps.ledger.models import LedgerEntry
from apps.operations.models import Authorisation, OperationRecord

MER = "mer_" + "B" * 24
PAY = "pay_" + "C" * 24
AUTH = "op_" + "P" * 24
CAP = "op_" + "Q" * 24


def new_request(gw, amount=4590, payment=PAY, minutes=15, **extra):
    data = {"payment_id": payment, "merchant_id": MER, "merchant_name": "Kopi  Corner",
            "reference": "SP-AB12CD", "amount": amount, "currency": "SGD",
            "livemode": False,
            "expires_at": rfc3339(timezone.now() + timedelta(minutes=minutes))}
    data.update(extra)
    return gw.post_json("/sim/bank/paynow", data)


def authorise(gw, request_id, op=AUTH, amount=4590, payment=PAY):
    return gw.post_json("/sim/authorise", {
        "operation_id": op, "merchant_id": MER, "payment_id": payment, "amount": amount,
        "currency": "SGD", "paynow": {"request_id": request_id}})


@pytest.fixture
def shopper(db, settings):
    settings.ALLOWED_HOSTS = [HOST, "testserver"]
    client = Client(HTTP_HOST=HOST)
    assert sign_up(client).status_code == 201
    return client


@pytest.fixture
def paid(gw, shopper):
    request_id = new_request(gw).json()["request_id"]
    r = post(shopper, f"paynow/{request_id}/pay")
    assert r.status_code == 200, r.content
    return request_id


def balance():
    return BankAccount.objects.get(kind=BankAccount.Kind.PERSONAL).balance


# --- the gateway asks for a QR -------------------------------------------------------

def test_create_is_signed_and_one_live_request_per_payment(gw):
    r = new_request(gw)
    assert r.status_code == 201 and "Simulator-Signature" in r
    data = r.json()
    assert data["request_id"].startswith("pnr_") and data["status"] == "open"
    assert (data["amount"], data["currency"], data["used"]) == (4590, "SGD", False)
    assert "payer" not in data
    again = new_request(gw)
    assert again.status_code == 200 and again.json()["request_id"] == data["request_id"]
    assert new_request(gw, amount=100).status_code == 409  # same payment, other amount
    assert PayNowRequest.objects.get().merchant_name == "Kopi Corner"


@pytest.mark.parametrize("change, code", [
    ({"currency": "USD"}, "currency_not_supported"),
    ({"amount": 0}, "invalid_field"),
    ({"reference": "lower case"}, "invalid_field"),
    ({"livemode": "no"}, "invalid_field"),
    ({"extra": 1}, "invalid_field"),
])
def test_create_rejects_bad_requests(gw, change, code):
    r = new_request(gw, **change)
    assert r.status_code == 400 and r.json()["error"]["code"] == code


def test_create_needs_a_future_expiry_and_the_gateway_key(gw, db):
    assert new_request(gw, minutes=-1).status_code == 400
    r = Client().post("/sim/bank/paynow", "{}", content_type="application/json")
    assert r.status_code == 401


# --- the shopper scans and pays -------------------------------------------------------

def test_anyone_can_see_what_the_qr_asks_for_but_not_the_ids(gw, db, settings):
    settings.ALLOWED_HOSTS = [HOST, "testserver"]
    request_id = new_request(gw).json()["request_id"]
    r = Client(HTTP_HOST=HOST).get(f"/bank/api/paynow/{request_id}")
    assert r.status_code == 200
    data = r.json()
    assert (data["shop"], data["amount"], data["status"]) == ("Kopi Corner", 4590, "open")
    assert data["paid_by_you"] is False
    assert MER not in r.content.decode() and PAY not in r.content.decode()
    assert Client(HTTP_HOST=HOST).get("/bank/api/paynow/pnr_nope").status_code == 404


def test_paying_needs_a_sign_in(gw, db, settings):
    settings.ALLOWED_HOSTS = [HOST, "testserver"]
    request_id = new_request(gw).json()["request_id"]
    r = post(Client(HTTP_HOST=HOST), f"paynow/{request_id}/pay")
    assert r.status_code == 401
    assert PayNowRequest.objects.get().status == "open"


def test_paying_takes_the_money_once(gw, shopper):
    before = balance()
    request_id = new_request(gw).json()["request_id"]
    r = post(shopper, f"paynow/{request_id}/pay")
    assert r.status_code == 200
    data = r.json()
    assert data["paynow"]["status"] == "paid" and data["paynow"]["paid_by_you"] is True
    assert data["account"]["balance"] == before - 4590
    debit = BankTransaction.objects.get(kind=BankTransaction.Kind.PAYNOW_PAYMENT)
    assert (debit.amount, debit.description) == (-4590, "PayNow to Kopi Corner")
    # a double tap answers the same, and takes nothing more
    assert post(shopper, f"paynow/{request_id}/pay").status_code == 200
    assert balance() == before - 4590
    seen = gw.get(f"/sim/bank/paynow/{request_id}").json()
    assert seen["status"] == "paid" and seen["paid_at"]


def test_someone_else_cannot_pay_a_paid_qr(gw, paid, settings):
    other = Client(HTTP_HOST=HOST)
    sign_up(other, email="ben@example.com")
    r = post(other, f"paynow/{paid}/pay")
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_paid"


def test_not_enough_money_takes_nothing(gw, shopper):
    request_id = new_request(gw, amount=1_000_000).json()["request_id"]
    before = balance()
    r = post(shopper, f"paynow/{request_id}/pay")
    assert r.status_code == 400 and r.json()["error"]["code"] == "insufficient_funds"
    assert balance() == before and PayNowRequest.objects.get().status == "open"


def test_an_expired_or_cancelled_qr_cannot_be_paid(gw, shopper):
    expired = new_request(gw).json()["request_id"]
    PayNowRequest.objects.filter(request_id=expired).update(
        expires_at=timezone.now() - timedelta(seconds=1))
    r = post(shopper, f"paynow/{expired}/pay")
    assert r.json()["error"]["code"] == "request_expired"
    assert PayNowRequest.objects.get(request_id=expired).status == "expired"

    cancelled = new_request(gw, payment="pay_" + "D" * 24).json()["request_id"]
    assert gw.post_json(f"/sim/bank/paynow/{cancelled}/cancel", {}).json()["status"] == \
        "cancelled"
    r = post(shopper, f"paynow/{cancelled}/pay")
    assert r.json()["error"]["code"] == "request_cancelled"
    assert not BankTransaction.objects.filter(kind=BankTransaction.Kind.PAYNOW_PAYMENT).exists()


def test_cancel_after_paying_answers_paid(gw, paid):
    r = gw.post_json(f"/sim/bank/paynow/{paid}/cancel", {})
    assert r.status_code == 200 and r.json()["status"] == "paid"


def test_a_new_request_is_allowed_once_the_old_one_stopped(gw, db):
    first = new_request(gw).json()["request_id"]
    gw.post_json(f"/sim/bank/paynow/{first}/cancel", {})
    second = new_request(gw)
    assert second.status_code == 201 and second.json()["request_id"] != first


# --- the gateway takes the payment ------------------------------------------------------

def test_authorise_with_a_paid_request_approves_once(gw, paid, operation_schema):
    r = authorise(gw, paid)
    assert r.status_code == 200 and "Simulator-Signature" in r
    data = r.json()
    operation_schema.validate(data)
    assert data["status"] == "approved"
    assert (data["card"], data["network"]) == (None, None)
    assert Authorisation.objects.get().authorised_amount == 4590
    assert gw.get(f"/sim/bank/paynow/{paid}").json()["used"] is True
    # the same request again replays; another authorisation cannot use it
    assert authorise(gw, paid).json()["simulator_reference"] == data["simulator_reference"]
    other = authorise(gw, paid, op="op_" + "R" * 24).json()
    assert (other["status"], other["decline_reason"]) == ("declined", "paynow_not_paid")


def test_authorise_declines_an_unpaid_or_mismatched_request(gw, shopper, operation_schema):
    open_one = new_request(gw).json()["request_id"]
    data = authorise(gw, open_one).json()
    operation_schema.validate(data)
    assert (data["status"], data["decline_reason"]) == ("declined", "paynow_not_paid")
    assert not Authorisation.objects.exists()

    post(shopper, f"paynow/{open_one}/pay")
    wrong_amount = authorise(gw, open_one, op="op_" + "S" * 24, amount=4000).json()
    assert wrong_amount["decline_reason"] == "paynow_not_paid"
    wrong_payment = authorise(gw, open_one, op="op_" + "T" * 24,
                              payment="pay_" + "E" * 24).json()
    assert wrong_payment["decline_reason"] == "paynow_not_paid"
    assert authorise(gw, open_one, op="op_" + "U" * 24).json()["status"] == "approved"


@pytest.mark.parametrize("paynow", [{"request_id": "nope"}, {"request_id": "pnr_" + "A" * 24,
                                                               "x": 1}, "pnr_x"])
def test_authorise_rejects_a_bad_paynow_field(gw, db, paynow):
    r = gw.post_json("/sim/authorise", {
        "operation_id": AUTH, "merchant_id": MER, "payment_id": PAY, "amount": 4590,
        "currency": "SGD", "paynow": paynow})
    assert r.status_code == 400


def test_authorise_takes_a_card_or_paynow_not_both(gw, db):
    r = gw.post_json("/sim/authorise", {
        "operation_id": AUTH, "merchant_id": MER, "payment_id": PAY, "amount": 4590,
        "currency": "SGD", "paynow": {"request_id": "pnr_" + "A" * 24},
        "card": {"number": "4242424242424242", "expiry_month": 12, "expiry_year": 2030,
                 "cvc": "123"}})
    assert r.status_code == 400 and r.json()["error"]["param"] == "paynow"


def test_capture_then_refund_pays_the_shopper_back(gw, paid, operation_schema):
    authorise(gw, paid)
    after_paying = balance()
    r = gw.post_json("/sim/capture", {"operation_id": CAP, "authorisation_id": AUTH,
                                      "amount": 4590})
    assert r.json()["status"] == "approved"
    assert LedgerEntry.objects.filter(operation_id=CAP).exists()
    r = gw.post_json("/sim/refund", {"operation_id": "op_" + "V" * 24, "authorisation_id": AUTH,
                                     "refund_id": "rfd_" + "D" * 24, "amount": 1000})
    operation_schema.validate(r.json())
    assert r.json()["status"] == "approved"
    assert balance() == after_paying + 1000
    back = BankTransaction.objects.get(kind=BankTransaction.Kind.PAYNOW_REFUND)
    assert (back.amount, back.description) == (1000, "PayNow refund: Kopi Corner")
    assert back.original.kind == BankTransaction.Kind.PAYNOW_PAYMENT
    assert gw.get(f"/sim/bank/paynow/{paid}").json()["refunded_amount"] == 1000


def test_cancel_of_the_authorisation_pays_the_shopper_back(gw, paid):
    before_paying = balance() + 4590
    authorise(gw, paid)
    r = gw.post_json("/sim/cancel", {"operation_id": "op_" + "W" * 24,
                                     "authorisation_id": AUTH})
    assert r.json()["status"] == "approved"
    assert balance() == before_paying


def test_return_gives_back_a_paid_request_the_gateway_will_not_take(gw, paid):
    before_paying = balance() + 4590
    r = gw.post_json(f"/sim/bank/paynow/{paid}/return", {})
    assert r.status_code == 200 and r.json()["refunded_amount"] == 4590
    assert balance() == before_paying
    gw.post_json(f"/sim/bank/paynow/{paid}/return", {})  # once only
    assert balance() == before_paying
    assert authorise(gw, paid).json()["decline_reason"] == "paynow_not_paid"


def test_return_is_refused_once_a_payment_used_it(gw, paid):
    authorise(gw, paid)
    r = gw.post_json(f"/sim/bank/paynow/{paid}/return", {})
    assert r.status_code == 409 and r.json()["error"]["code"] == "paynow_used"


def test_a_paynow_operation_record_has_no_card(gw, paid):
    authorise(gw, paid)
    record = OperationRecord.objects.get(operation_id=AUTH)
    assert (record.card_last4, record.network) == ("", None)
