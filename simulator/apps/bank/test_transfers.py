"""Kopi Bank v2: business accounts, transfers, PayNow and Scan and Pay (docs/v2/BANK.md)."""
from datetime import date, timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.bank import sgqr, transfers
from apps.bank.models import BankAccount, BankTransaction, PayNowRequest
from apps.bank.test_paynow import new_request
from apps.bank.test_personal import HOST, post, sign_up

UEN = "201912345K"


@pytest.fixture
def clients(db, settings):
    settings.ALLOWED_HOSTS = [HOST, "testserver"]
    return lambda: Client(HTTP_HOST=HOST)


@pytest.fixture
def ana(clients):
    client = clients()
    assert sign_up(client).status_code == 201
    return client


@pytest.fixture
def shop(clients):
    client = clients()
    r = sign_up(client, email="shop@example.com", name="Kopi Corner Pte. Ltd.",
                kind="business", registration_number=UEN)
    assert r.status_code == 201, r.content
    return client


def me(client):
    return client.get("/bank/api/account").json()


# ---- SGQR ------------------------------------------------------------------------------

def test_the_crc_is_emvco_crc16_ccitt():
    assert sgqr.crc16("123456789") == "29B1"


def test_a_payload_reads_back_as_it_was_made():
    payload = sgqr.build(sgqr.UEN, UEN, "Kopi Corner", amount=4590, reference="SP-AB12CD",
                         editable=False, expires=date(2027, 1, 2))
    assert payload.startswith("000201010212") and payload[-8:-4] == "6304"
    code = sgqr.parse(payload)
    assert (code.proxy_type, code.proxy, code.amount, code.editable) == ("2", UEN, 4590, False)
    assert (code.reference, code.expires, code.name) == ("SP-AB12CD", date(2027, 1, 2),
                                                         "Kopi Corner")
    static = sgqr.parse(sgqr.build(sgqr.MOBILE, "91234567", "Ana Tan"))
    assert (static.amount, static.editable, static.proxy) == (None, True, "91234567")


@pytest.mark.parametrize("payload", ["", "hello", "https://example.com/pay",
                                     sgqr.build(sgqr.MOBILE, "91234567", "Ana")[:-1] + "0"])
def test_anything_else_is_not_paynow(payload):
    with pytest.raises(sgqr.NotPayNow):
        sgqr.parse(payload)


# ---- personal or business ----------------------------------------------------------------

def test_a_business_account_has_its_uen_a_card_and_opens_empty(shop):
    account = me(shop)
    assert (account["kind"], account["registration_number"], account["balance"]) == (
        "business", UEN, 0)
    assert account["card"]["last4"] and account["transactions"] == []
    assert account["paynow"]["proxy_type"] == "uen" and account["paynow"]["proxy"] == UEN
    assert sgqr.parse(account["paynow"]["qr_payload"]).proxy == UEN
    assert account["paynow"]["qr_svg"].startswith("data:image/svg+xml")


@pytest.mark.parametrize("extra, code", [
    ({"kind": "business"}, "invalid_field"),  # no UEN
    ({"kind": "business", "registration_number": "12345"}, "invalid_field"),
    ({"kind": "joint"}, "invalid_field"),
])
def test_account_types_are_checked(clients, extra, code):
    r = sign_up(clients(), **extra)
    assert r.status_code == 400 and r.json()["error"]["code"] == code


def test_one_account_per_business(clients, shop):
    r = sign_up(clients(), email="other@example.com", kind="business",
                registration_number=UEN.lower())
    assert r.status_code == 409 and r.json()["error"]["code"] == "registration_taken"


def test_a_personal_account_opens_with_a_deposit(ana):
    account = me(ana)
    assert account["kind"] == "personal" and account["registration_number"] is None
    assert account["transactions"][0]["description"] == "Welcome credit"
    assert account["paynow"] is None  # until a mobile number is registered


# ---- by account number -------------------------------------------------------------------

def test_send_money_by_account_number(ana, shop):
    number = me(shop)["account_number"]
    look = post(ana, "payees/lookup", {"account_number": number.replace("-", "")})
    assert look.status_code == 200 and look.json()["name"] == "Kopi Corner Pte. Ltd."
    r = post(ana, "transfers", {"account_number": number, "amount": 2_500, "note": "Lunch"})
    assert r.status_code == 201, r.content
    assert r.json()["account"]["balance"] == 97_500
    assert me(shop)["balance"] == 2_500
    out = BankTransaction.objects.get(kind="transfer_out")
    into = BankTransaction.objects.get(kind="transfer_in")
    assert out.description == "Transfer to Kopi Corner Pte. Ltd.: Lunch"
    assert into.description == "Transfer from Ana Tan: Lunch" and into.original == out


@pytest.mark.parametrize("body, code", [
    ({"account_number": "999-99999-9", "amount": 100}, "account_not_found"),
    ({"account_number": "12", "amount": 100}, "invalid_field"),
    ({"amount": 0}, "invalid_field"),
    ({"amount": 100_001}, "insufficient_funds"),
    ({"amount": 100, "note": "<script>"}, "invalid_field"),
])
def test_bad_transfers_move_nothing(ana, shop, body, code):
    body = {"account_number": me(shop)["account_number"], **body}
    r = post(ana, "transfers", body)
    assert r.json()["error"]["code"] == code
    assert me(ana)["balance"] == 100_000 and me(shop)["balance"] == 0


def test_not_to_your_own_account(ana):
    r = post(ana, "transfers", {"account_number": me(ana)["account_number"], "amount": 100})
    assert r.json()["error"]["code"] == "same_account"


def test_a_daily_limit_on_money_out(ana, shop, monkeypatch):
    monkeypatch.setattr(transfers, "DAILY_LIMIT", 3_000)
    number = me(shop)["account_number"]
    assert post(ana, "transfers", {"account_number": number, "amount": 2_000}).status_code == 201
    r = post(ana, "transfers", {"account_number": number, "amount": 1_500})
    assert r.json()["error"]["code"] == "daily_limit"
    assert me(ana)["transfer_limit"]["left_today"] == 1_000


def test_signing_in_needed(clients):
    r = post(clients(), "transfers", {"account_number": "123-45678-9", "amount": 1})
    assert r.status_code == 401


# ---- PayNow between account holders ------------------------------------------------------

def test_register_a_mobile_number_for_paynow(ana, clients):
    r = post(ana, "paynow-mobile", {"mobile": "+65 9123 4567"})
    assert r.status_code == 200 and r.json()["paynow"]["proxy"] == "+65 9123 4567"
    other = clients()
    sign_up(other, email="ben@example.com", name="Ben Lim")
    taken = post(other, "paynow-mobile", {"mobile": "91234567"})
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "mobile_taken"
    assert post(other, "paynow-mobile", {"mobile": "61234567"}).status_code == 400
    assert post(ana, "paynow-mobile", {"mobile": None}).json()["paynow"] is None


def test_a_business_receives_paynow_by_its_uen_only(shop):
    r = post(shop, "paynow-mobile", {"mobile": "91234567"})
    assert r.json()["error"]["code"] == "business_account"


def test_scan_a_persons_paynow_qr_and_pay_it(ana, clients):
    ben = clients()
    sign_up(ben, email="ben@example.com", name="Ben Lim Wei")
    qr = post(ben, "paynow-mobile", {"mobile": "98765432"}).json()["paynow"]["qr_payload"]
    scanned = post(ana, "scan", {"payload": qr})
    assert scanned.status_code == 200, scanned.content
    data = scanned.json()
    assert (data["type"], data["name"], data["amount"], data["amount_editable"]) == (
        "payee", "Ben L** W**", None, True)
    r = post(ana, "paynow-send", {"payload": qr, "amount": 1_234, "note": "Movie"})
    assert r.status_code == 201, r.content
    assert me(ben)["balance"] == 101_234 and me(ana)["balance"] == 98_766
    assert BankTransaction.objects.get(kind="paynow_in").description == "PayNow from Ana Tan: Movie"


def test_pay_a_business_by_typing_its_uen(ana, shop):
    scanned = post(ana, "scan", {"proxy": UEN})
    assert scanned.json()["name"] == "Kopi Corner Pte. Ltd."
    r = post(ana, "paynow-send", {"payload": scanned.json()["payload"], "amount": 500})
    assert r.status_code == 201 and me(shop)["balance"] == 500


def test_a_fixed_amount_qr_pays_that_amount(ana, shop):
    qr = sgqr.build(sgqr.UEN, UEN, "Kopi Corner", amount=650, editable=False)
    assert post(ana, "paynow-send", {"payload": qr, "amount": 1}).status_code == 400
    assert post(ana, "paynow-send", {"payload": qr}).status_code == 201
    assert me(shop)["balance"] == 650


@pytest.mark.parametrize("payload, code", [
    ("not a qr", "not_paynow"),
    (sgqr.build(sgqr.MOBILE, "81111111", "Nobody"), "payee_not_found"),
    (sgqr.build(sgqr.UEN, UEN, "Kopi", amount=100, expires=date(2020, 1, 1)), "code_expired"),
])
def test_codes_that_pay_no_one(ana, shop, payload, code):
    r = post(ana, "scan", {"payload": payload})
    assert r.json()["error"]["code"] == code


# ---- Scan and Pay at a SecurePay checkout ------------------------------------------------

def test_scan_a_checkout_qr_then_pay_the_request(gw, ana, settings):
    created = new_request(gw).json()
    qr = created["qr_payload"]
    code = sgqr.parse(qr)
    assert (code.proxy, code.amount, code.reference) == (settings.PAYNOW_COLLECTING_UEN, 4590,
                                                         "SP-AB12CD")
    assert code.editable is False and code.expires == (
        timezone.now() + timedelta(minutes=15)).astimezone(transfers.SINGAPORE).date()
    scanned = post(ana, "scan", {"payload": qr}).json()
    assert scanned["type"] == "checkout" and scanned["request_id"] == created["request_id"]
    assert scanned["paynow"]["shop"] == "Kopi Corner" and scanned["paynow"]["amount"] == 4590
    assert post(ana, f"paynow/{created['request_id']}/pay").status_code == 200
    assert PayNowRequest.objects.get().status == "paid"
    # a checkout's code is paid as a checkout, never as a plain PayNow transfer
    assert post(ana, "paynow-send", {"payload": qr}).json()["error"]["code"] == "checkout_code"


def test_a_closed_checkout_code_pays_nothing(gw, ana):
    created = new_request(gw).json()
    gw.post_json(f"/sim/bank/paynow/{created['request_id']}/cancel", {})
    r = post(ana, "scan", {"payload": created["qr_payload"]})
    assert r.json()["error"]["code"] == "payee_not_found"


def test_a_business_account_pays_a_checkout_too(gw, shop):
    shop_account = BankAccount.objects.get(kind="business")
    shop_account.balance = 10_000
    shop_account.save()
    created = new_request(gw).json()
    assert post(shop, f"paynow/{created['request_id']}/pay").status_code == 200
