"""v2 bank sandbox, slice 1: payouts arrive in the merchant's SecurePay Bank account."""
import pytest

from apps.bank.models import BankAccount, BankTransaction
from apps.operations.tests import MER, signature_ok

PO = "po_" + "P" * 24


def send(gw, **extra):
    data = {"transfer_id": PO, "merchant_id": MER, "merchant_name": "Demo Shop",
            "amount": 12_000, "currency": "SGD", "livemode": False, **extra}
    return gw.post_json("/sim/bank/transfers", data)


def test_a_payout_is_credited_once_to_the_merchants_account(gw, settings):
    assert gw.get(f"/sim/bank/accounts/{MER}").json()["opened"] is False
    r = send(gw)
    assert r.status_code == 201 and signature_ok(r, settings.SIMULATOR_SIGNING_SECRET)
    credit = r.json()
    assert credit["status"] == "credited" and credit["reference"].startswith("SPB")
    assert credit["balance_after"] == 12_000 and credit["account_number"].startswith("•••• ")
    again = send(gw)  # a retry of the same payout is not a second credit
    assert again.status_code == 200 and again.json()["reference"] == credit["reference"]
    assert send(gw, amount=5).status_code == 409
    send(gw, transfer_id="po_" + "Q" * 24, amount=3_000)
    account = gw.get(f"/sim/bank/accounts/{MER}").json()
    assert (account["opened"], account["name"], account["balance"]) == (True, "Demo Shop", 15_000)
    assert [t["amount"] for t in account["transactions"]] == [3_000, 12_000]
    assert BankAccount.objects.count() == 1 and BankTransaction.objects.count() == 2
    assert "-" not in account["account_number"]  # only the last 4 digits leave the bank


@pytest.mark.parametrize("bad", [{"transfer_id": "nope"}, {"amount": 0}, {"currency": "USD"},
                                 {"livemode": "no"}, {"colour": "red"}])
def test_bad_transfers_are_refused(gw, bad):
    assert send(gw, **bad).status_code == 400
    assert not BankTransaction.objects.exists()


def test_the_bank_needs_the_gateway_key(client):
    assert client.post("/sim/bank/transfers", {}).status_code == 401
    assert client.get(f"/sim/bank/accounts/{MER}").status_code == 401
