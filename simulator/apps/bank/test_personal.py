"""v2 bank sandbox, slice 2: shoppers' online banking and their debit cards."""
import json
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.bank import cards, personal
from apps.bank.models import BankAccount, BankSession, BankTransaction
from apps.operations.tests import body

HOST = "bank.localhost"
ORIGIN = f"https://{HOST}"
PASSWORD = "correct horse battery"


def op(n: int) -> str:
    return "op_" + f"{n:024d}"


@pytest.fixture
def browser(db, settings):
    settings.ALLOWED_HOSTS = [HOST, "testserver"]
    return Client(HTTP_HOST=HOST)


def post(client, path, data=None, origin=ORIGIN, **extra):
    if origin:
        extra["HTTP_ORIGIN"] = origin
    return client.post(f"/bank/api/{path}", json.dumps(data or {}),
                       content_type="application/json", **extra)


def sign_up(client, email="ana@example.com", **extra):
    return post(client, "signup", {"name": "Ana Tan", "email": email, "password": PASSWORD,
                                   **extra})


def card_of(client):
    return post(client, "card/reveal", {"password": PASSWORD}).json()


def pay(gw, card, amount, n, **extra):
    return gw.post_json("/sim/authorise", body(card["number"], op=op(n), amount=amount,
                                               month=card["expiry_month"],
                                               year=card["expiry_year"], **extra)).json()


def test_signing_up_opens_an_account_with_money_and_a_card(browser):
    r = sign_up(browser)
    assert r.status_code == 201 and r["Cache-Control"] == "no-store"
    cookie = r.cookies[personal.COOKIE]
    assert cookie["httponly"] and cookie["samesite"] == "Strict"
    account = r.json()
    assert (account["balance"], account["available"], account["pending"]) == (100_000,) * 2 + (0,)
    assert account["card"]["last4"] and "number" not in account["card"]
    assert [t["kind"] for t in account["transactions"]] == ["deposit"]
    card = card_of(browser)
    assert card["number"].startswith("457130") and len(card["cvc"]) == 3
    stored = BankAccount.objects.get()
    assert card["number"] not in json.dumps(list(BankAccount.objects.values()), default=str)
    assert stored.card_pan_hash == cards.pan_hash(card["number"])
    assert BankSession.objects.get().token_hash != cookie.value  # only a hash is kept
    assert sign_up(Client(HTTP_HOST=HOST)).status_code == 409  # one account per email


@pytest.mark.parametrize("change, code", [({"password": "short"}, "weak_password"),
                                          ({"email": "not-an-email"}, "invalid_field"),
                                          ({"name": ""}, "missing_field")])
def test_bad_sign_ups_are_refused(browser, change, code):
    r = sign_up(browser, **change)
    assert r.status_code == 400 and r.json()["error"]["code"] == code


def test_posts_must_be_json_from_the_banks_own_page(browser):
    assert post(browser, "signup", {}, origin="https://evil.example").status_code == 403
    assert post(browser, "signup", {}, origin=None).status_code == 403
    r = browser.post("/bank/api/signup", {"name": "x"}, HTTP_ORIGIN=ORIGIN)  # a form post
    assert r.status_code == 415
    assert not BankAccount.objects.exists()


def test_sign_in_sign_out_and_the_lockout(browser):
    sign_up(browser)
    post(browser, "logout")
    assert browser.get("/bank/api/account").status_code == 401
    other = Client(HTTP_HOST=HOST)
    assert post(other, "login", {"email": "ANA@example.com", "password": PASSWORD}).status_code == 200
    assert other.get("/bank/api/account").json()["name"] == "Ana Tan"
    assert post(other, "login", {"email": "nobody@example.com",
                                 "password": PASSWORD}).status_code == 401
    for _ in range(personal.MAX_FAILED_LOGINS):
        r = post(other, "login", {"email": "ana@example.com", "password": "wrong password!"})
    assert r.status_code == 401
    r = post(other, "login", {"email": "ana@example.com", "password": PASSWORD})
    assert r.status_code == 423  # locked even with the right password
    BankAccount.objects.update(locked_until=timezone.now() - timedelta(seconds=1))
    assert post(other, "login", {"email": "ana@example.com", "password": PASSWORD}).status_code == 200


def test_an_idle_session_ends(browser):
    sign_up(browser)
    BankSession.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert browser.get("/bank/api/account").status_code == 401


def test_showing_the_card_number_needs_the_password(browser):
    sign_up(browser)
    r = post(browser, "card/reveal", {"password": "wrong password!"})
    assert r.status_code == 401 and "number" not in r.json()


def test_sign_ups_per_address_are_limited(browser):
    for n in range(personal.SIGNUPS_PER_HOUR):
        assert sign_up(Client(HTTP_HOST=HOST), email=f"s{n}@example.com").status_code == 201
    r = sign_up(Client(HTTP_HOST=HOST), email="one-more@example.com")
    assert r.status_code == 429


def test_top_up_adds_sandbox_money_up_to_the_cap(browser):
    sign_up(browser)
    r = post(browser, "top-up", {"amount": 50_000})
    assert r.json()["balance"] == 150_000
    assert post(browser, "top-up", {"amount": 0}).status_code == 400
    BankAccount.objects.update(balance=personal.BALANCE_CAP)
    assert post(browser, "top-up", {"amount": 100}).json()["error"]["code"] == "balance_cap"


def test_a_debit_card_payment_is_held_then_posted_then_refunded(gw, browser):
    sign_up(browser)
    card = card_of(browser)
    auth = pay(gw, card, 4_590, 1, merchant_name="Demo Shop")
    assert auth["status"] == "approved"
    account = browser.get("/bank/api/account").json()
    assert (account["balance"], account["pending"], account["available"]) == (
        100_000, 4_590, 95_410)
    held = account["transactions"][0]
    assert (held["kind"], held["status"], held["amount"], held["description"]) == (
        "card_payment", "pending", -4_590, "Demo Shop")

    gw.post_json("/sim/capture", {"operation_id": op(2), "authorisation_id": auth["operation_id"],
                                  "amount": 4_000})  # a partial capture releases the rest
    account = browser.get("/bank/api/account").json()
    assert (account["balance"], account["pending"]) == (96_000, 0)
    assert account["transactions"][0]["status"] == "posted"
    assert account["transactions"][0]["balance_after"] == 96_000

    gw.post_json("/sim/refund", {"operation_id": op(3), "authorisation_id": auth["operation_id"],
                                 "refund_id": "rfd_" + "R" * 24, "amount": 1_500})
    account = browser.get("/bank/api/account").json()
    refund = account["transactions"][0]
    assert account["balance"] == 97_500
    assert (refund["kind"], refund["amount"], refund["description"]) == (
        "card_refund", 1_500, "Refund: Demo Shop")


def test_a_cancel_releases_the_hold(gw, browser):
    sign_up(browser)
    auth = pay(gw, card_of(browser), 2_000, 1)
    gw.post_json("/sim/cancel", {"operation_id": op(2), "authorisation_id": auth["operation_id"]})
    account = browser.get("/bank/api/account").json()
    assert (account["balance"], account["pending"]) == (100_000, 0)
    assert account["transactions"][0]["status"] == "cancelled"


def test_the_bank_declines_what_the_account_cannot_pay(gw, browser):
    sign_up(browser)
    card = card_of(browser)
    assert pay(gw, card, 60_000, 1)["status"] == "approved"
    over = pay(gw, card, 50_000, 2)  # only 40,000 is still available
    assert (over["status"], over["decline_reason"]) == ("declined", "insufficient_funds")
    assert over["network"]["response_code"] == "51"
    wrong_expiry = pay(gw, {**card, "expiry_year": card["expiry_year"] + 1}, 100, 3)
    assert wrong_expiry["network"]["response_code"] == "54"
    unknown = cards.card_number("acct_" + "Z" * 24)
    assert pay(gw, {**card, "number": unknown}, 100, 4)["network"]["response_code"] == "14"
    assert BankTransaction.objects.filter(kind="card_payment").count() == 1


def test_merchant_name_is_checked_and_does_not_change_the_fingerprint(gw):
    r = gw.post_json("/sim/authorise", body(merchant_name=""))
    assert r.status_code == 400
    first = gw.post_json("/sim/authorise", body(merchant_name="Shop A"))
    again = gw.post_json("/sim/authorise", body(merchant_name="Shop B"))
    assert again.status_code == 200 and again.json()["operation_id"] == first.json()[
        "operation_id"]


# ---- slice 3: 3-D Secure texts arrive in the bank app's inbox ------------------------

def challenge(gw, card, amount=60_000, **extra):
    return gw.post_json("/sim/3ds/authenticate", {
        "payment_id": "pay_" + "T" * 24, "merchant_id": "mer_" + "B" * 24, "amount": amount,
        "card": {"number": card["number"], "expiry_month": card["expiry_month"],
                 "expiry_year": card["expiry_year"]}, **extra})


def test_a_debit_cards_3ds_code_arrives_in_the_bank_app(gw, browser):
    sign_up(browser)
    card = card_of(browser)
    started = challenge(gw, card, merchant_name="Demo Shop").json()
    assert (started["status"], started["delivery"], started["test_code"]) == (
        "pending", "bank_app", None)  # nothing for the checkout to show
    messages = browser.get("/bank/api/account").json()["messages"]
    assert len(messages) == 1
    text = messages[0]
    assert text["status"] == "pending" and text["from"] == "Kopi Bank"
    assert text["code"] in text["text"] and "S$600.00 at Demo Shop" in text["text"]
    assert card["number"][-4:] in text["text"] and card["number"] not in text["text"]
    done = gw.post_json(f"/sim/3ds/{started['three_ds_id']}/challenge",
                        {"code": text["code"]}).json()
    assert done["status"] == "authenticated"
    assert browser.get("/bank/api/account").json()["messages"][0]["status"] == "authenticated"


def test_a_card_payment_is_approved_or_declined_in_the_app(gw, browser):
    sign_up(browser)
    card = card_of(browser)
    started = challenge(gw, card, merchant_name="Demo Shop").json()
    text = browser.get("/bank/api/account").json()["messages"][0]
    assert text["can_approve"] and text["amount"] == 60_000
    assert text["merchant_name"] == "Demo Shop" and text["last4"] == card["number"][-4:]
    path = f"approvals/{started['three_ds_id']}"
    assert post(browser, path, {"decision": "maybe"}).status_code == 400
    assert post(browser, path, {"decision": "approve"}, origin="https://evil.example") \
        .status_code == 403
    other = Client(HTTP_HOST=HOST)
    sign_up(other, email="ben@example.com")
    assert post(other, path, {"decision": "approve"}).status_code == 404
    assert post(browser, path, {"decision": "approve"}).status_code == 200
    detail = gw.get(f"/sim/3ds/{started['three_ds_id']}").json()
    assert detail["status"] == "authenticated" and detail["cavv"]
    assert post(browser, path, {"decision": "decline"}).status_code == 409
    message = browser.get("/bank/api/account").json()["messages"][0]
    assert message["status"] == "authenticated" and not message["can_approve"]


def test_a_declined_card_payment_fails_its_challenge(gw, browser):
    sign_up(browser)
    started = challenge(gw, card_of(browser)).json()
    assert post(browser, f"approvals/{started['three_ds_id']}",
                {"decision": "decline"}).status_code == 200
    assert gw.get(f"/sim/3ds/{started['three_ds_id']}").json()["status"] == "failed"


def test_only_cards_with_an_account_are_enrolled_and_texts_stay_private(gw, browser):
    unknown = {"number": cards.card_number("acct_" + "Z" * 24), "expiry_month": 12,
               "expiry_year": 2030}
    assert challenge(gw, unknown).json()["status"] == "not_enrolled"
    sign_up(browser)
    challenge(gw, card_of(browser))
    other = Client(HTTP_HOST=HOST)
    sign_up(other, email="ben@example.com")
    assert other.get("/bank/api/account").json()["messages"] == []
    other_card = {"number": "4000000000003220", "expiry_month": 12, "expiry_year": 2030}
    started = gw.post_json("/sim/3ds/authenticate", {
        "payment_id": "pay_" + "U" * 24, "merchant_id": "mer_" + "B" * 24, "amount": 500,
        "card": other_card}).json()
    assert started["delivery"] == "simulated_text" and len(started["test_code"]) == 6
    assert challenge(gw, card_of(browser), merchant_name="").status_code == 400
