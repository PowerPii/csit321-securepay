"""Kopi Bank for the gateway: checking a seller's account, and payouts into it (v2)."""
import pytest

from apps.bank.models import BankAccount, BankTransaction
from apps.bank.test_personal import browser, sign_up  # noqa: F401 (fixture)
from apps.operations.tests import MER, signature_ok

PO = "po_" + "P" * 24
UEN = "201912345K"


@pytest.fixture
def shop(browser):  # noqa: F811
    """A business account the seller opened at the bank themselves."""
    r = sign_up(browser, email="shop@example.com", name="Kopi Corner Pte. Ltd.",
                kind="business", registration_number=UEN)
    assert r.status_code == 201, r.content
    return r.json()


def send(gw, account_number, **extra):
    data = {"transfer_id": PO, "merchant_id": MER, "merchant_name": "Kopi Corner",
            "account_number": account_number, "amount": 12_000, "currency": "SGD",
            "livemode": False, **extra}
    return gw.post_json("/sim/bank/transfers", data)


def verify(gw, **body):
    return gw.post_json("/sim/bank/accounts/verify", body)


def test_a_payout_is_credited_once_to_the_sellers_own_account(gw, settings, shop):
    r = send(gw, shop["account_number"])
    assert r.status_code == 201 and signature_ok(r, settings.SIMULATOR_SIGNING_SECRET)
    credit = r.json()
    assert credit["status"] == "credited" and credit["reference"].startswith("SPB")
    assert credit["balance_after"] == 12_000 and credit["account_number"].startswith("•••• ")
    assert credit["account_type"] == "business"
    again = send(gw, shop["account_number"])  # a retry of the same payout: no second credit
    assert again.status_code == 200 and again.json()["reference"] == credit["reference"]
    assert send(gw, shop["account_number"], amount=5).status_code == 409
    send(gw, shop["account_number"].replace("-", ""), transfer_id="po_" + "Q" * 24,
         amount=3_000)  # the number with or without dashes
    account = BankAccount.objects.get(account_number=shop["account_number"])
    assert account.balance == 15_000
    assert list(account.transactions.values_list("kind", flat=True)) == ["payout"] * 2
    assert account.transactions.first().description == "SecurePay payout: Kopi Corner"


def test_a_payout_to_an_unknown_account_is_refused(gw, shop):
    r = send(gw, "999-99999-9")
    assert r.status_code == 404 and r.json()["error"]["code"] == "account_not_found"
    assert not BankTransaction.objects.filter(kind="payout").exists()


def test_the_merchant_accounts_the_bank_opened_itself_take_no_payouts(gw, db):
    BankAccount.objects.create(account_id="acct_" + "L" * 24, merchant_id=MER,
                               name="Old Shop", account_number="111-22222-3")
    assert send(gw, "111-22222-3").status_code == 404
    assert verify(gw, account_number="111222223", name="Old Shop").json()["found"] is False


def test_verify_says_only_whether_the_details_match(gw, settings, shop):
    r = verify(gw, account_number=shop["account_number"], name="kopi corner pte ltd",
               registration_number=UEN.lower())
    assert r.status_code == 200 and signature_ok(r, settings.SIMULATOR_SIGNING_SECRET)
    answer = r.json()
    assert answer == {"object": "account_verification", "bank": "Kopi Bank", "found": True,
                      "account_type": "business", "name_matches": True,
                      "registration_number_matches": True,
                      "account_last4": shop["account_number"].replace("-", "")[-4:]}
    wrong = verify(gw, account_number=shop["account_number"], name="Someone Else",
                   registration_number="53312345X").json()
    assert (wrong["name_matches"], wrong["registration_number_matches"]) == (False, False)
    assert "name" not in wrong and "balance" not in wrong
    missing = verify(gw, account_number="999-99999-9", name="Kopi Corner").json()
    assert (missing["found"], missing["account_type"]) == (False, None)


@pytest.mark.parametrize("bad", [{"account_number": "12"}, {"name": ""},
                                 {"colour": "red"}, {"registration_number": 5}])
def test_bad_verifications_are_refused(gw, bad):
    body = {"account_number": "123-45678-9", "name": "Ana", **bad}
    assert verify(gw, **body).status_code == 400


@pytest.mark.parametrize("bad", [{"transfer_id": "nope"}, {"amount": 0}, {"currency": "USD"},
                                 {"livemode": "no"}, {"colour": "red"},
                                 {"account_number": "1-2"}])
def test_bad_transfers_are_refused(gw, bad, shop):
    bad = {"account_number": shop["account_number"], **bad}
    assert send(gw, **bad).status_code == 400
    assert not BankTransaction.objects.filter(kind="payout").exists()


def test_the_bank_needs_the_gateway_key(client):
    assert client.post("/sim/bank/transfers", {}).status_code == 401
    assert client.post("/sim/bank/accounts/verify", {}).status_code == 401
