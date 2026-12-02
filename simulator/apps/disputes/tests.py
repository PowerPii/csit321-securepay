"""v2 chargebacks: a shopper disputes a payment at SecurePay Bank, the bank charges it back
over the network, and the acquirer records it for the gateway (docs/v2/CHARGEBACKS.md)."""
import json

import pytest
from django.test import Client

from apps.bank.models import BankDispute, BankTransaction
from apps.bank.test_personal import HOST, browser, card_of, op, pay, post, sign_up  # noqa: F401
from apps.disputes.models import Dispute, DisputeEvent
from apps.ledger.models import LedgerEntry
from apps.network import iso, nodes, signing


def paid(gw, browser, amount=4_590, n=1, capture=None, **extra):  # noqa: F811
    """A signed-up shopper's card payment, captured: (the bank's statement line, auth)."""
    sign_up(browser)
    auth = pay(gw, card_of(browser), amount, n, merchant_name="Demo Shop", **extra)
    assert auth["status"] == "approved", auth
    r = gw.post_json("/sim/capture", {"operation_id": op(n + 100),
                                      "authorisation_id": auth["operation_id"],
                                      "amount": capture or amount})
    assert r.json()["status"] == "approved"
    line = BankTransaction.objects.get(kind="card_payment")
    return line, auth


def dispute(browser, line, reason="product_not_received", **extra):  # noqa: F811
    return post(browser, "disputes", {"reference": line.reference, "reason": reason, **extra})


def respond(gw, dispute_id, action, evidence=None):
    data = {"action": action, **({"evidence": evidence} if evidence else {})}
    return gw.post_json(f"/sim/disputes/{dispute_id}/respond", data)


def events(gw, after=0):
    return gw.get(f"/sim/disputes/events?after={after}").json()


def test_a_dispute_gives_the_money_back_and_charges_back_the_shop(gw, browser):  # noqa: F811
    line, auth = paid(gw, browser)
    r = dispute(browser, line, details="Never arrived")
    assert r.status_code == 201, r.json()
    account = r.json()
    assert account["balance"] == 100_000  # paid 45.90, credited 45.90 back
    credit = account["transactions"][0]
    assert (credit["kind"], credit["amount"], credit["description"]) == (
        "dispute_credit", 4_590, "Dispute credit: Demo Shop")
    case = account["disputes"][0]
    assert (case["status"], case["amount"], case["reason"]) == ("open", 4_590,
                                                               "product_not_received")
    assert not [t for t in account["transactions"] if t["disputable"]]

    d = Dispute.objects.get()
    assert (d.case_id, d.payment_id, d.amount, d.reason_code, d.status) == (
        case["case_id"], auth["payment_id"], 4_590, "1301", "needs_response")
    feed = events(gw)
    assert [e["type"] for e in feed["data"]] == ["dispute.created"] and not feed["has_more"]
    assert feed["data"][0]["dispute"]["reason"] == "product_not_received"
    assert sum(e.amount for e in LedgerEntry.objects.filter(kind="chargeback")) == 0
    assert dispute(browser, line).status_code == 409  # once per payment


def test_the_shop_accepts(gw, browser):  # noqa: F811
    line, _ = paid(gw, browser)
    dispute(browser, line)
    d = Dispute.objects.get()
    r = respond(gw, d.dispute_id, "accept")
    assert r.status_code == 200 and r.json()["status"] == "lost"
    assert BankDispute.objects.get().status == "resolved_for_you"
    again = respond(gw, d.dispute_id, "accept")
    assert again.status_code == 409 and again.json()["dispute"]["status"] == "lost"
    assert [e["type"] for e in events(gw)["data"]] == ["dispute.created", "dispute.closed"]


@pytest.mark.parametrize("decision, shop_wins", [("shop_is_right", True),
                                                 ("keep_dispute", False)])
def test_the_shop_challenges_and_the_holder_decides(gw, browser, decision, shop_wins):  # noqa: F811
    line, _ = paid(gw, browser)
    dispute(browser, line)
    d = Dispute.objects.get()
    r = respond(gw, d.dispute_id, "challenge", "Delivered 3 Dec, signed for by A. Tan.")
    assert r.json()["status"] == "under_review"
    case = browser.get("/bank/api/account").json()["disputes"][0]
    assert case["status"] == "shop_answered"
    assert case["shop_answer"] == "Delivered 3 Dec, signed for by A. Tan."

    r = post(browser, f"disputes/{case['case_id']}/decide", {"decision": decision})
    assert r.status_code == 200, r.json()
    account = r.json()
    d.refresh_from_db()
    assert d.status == ("won" if shop_wins else "lost")
    assert account["disputes"][0]["status"] == ("resolved_for_shop" if shop_wins
                                                else "resolved_for_you")
    assert account["balance"] == (100_000 - 4_590 if shop_wins else 100_000)
    if shop_wins:
        assert account["transactions"][0]["kind"] == "dispute_reversal"
        assert LedgerEntry.objects.filter(kind="represent").count() == 2
    assert [e["type"] for e in events(gw)["data"]][-1] == "dispute.closed"
    assert post(browser, f"disputes/{case['case_id']}/decide",
                {"decision": decision}).status_code == 409


def test_a_payment_approved_with_the_banks_code_cannot_be_disputed_as_fraud(gw, browser):  # noqa: F811
    line, _ = paid(gw, browser)
    BankTransaction.objects.filter(pk=line.pk).update(three_ds=True)  # as if 3-D Secure
    r = dispute(browser, line, reason="fraudulent")
    assert r.status_code == 400 and r.json()["error"]["code"] == "approved_with_code"
    assert dispute(browser, line, reason="product_unacceptable").status_code == 201


def test_the_amount_leaves_out_refunds_and_a_refund_after_it_is_declined(gw, browser):  # noqa: F811
    line, auth = paid(gw, browser)
    gw.post_json("/sim/refund", {"operation_id": op(201), "authorisation_id":
                                 auth["operation_id"], "refund_id": "rfd_" + "R" * 24,
                                 "amount": 1_000})
    assert dispute(browser, line).status_code == 201
    assert Dispute.objects.get().amount == 3_590
    r = gw.post_json("/sim/refund", {"operation_id": op(202), "authorisation_id":
                                     auth["operation_id"], "refund_id": "rfd_" + "S" * 24,
                                     "amount": 500})
    assert (r.json()["status"], r.json()["decline_reason"]) == ("declined",
                                                                "authorisation_disputed")


def test_a_payment_on_hold_cannot_be_disputed(gw, browser):  # noqa: F811
    sign_up(browser)
    pay(gw, card_of(browser), 1_000, 1, merchant_name="Demo Shop")
    line = BankTransaction.objects.get(kind="card_payment")
    r = dispute(browser, line)
    assert r.status_code == 400 and r.json()["error"]["code"] == "not_posted"


def test_a_network_failure_leaves_nothing_behind(gw, browser, monkeypatch):  # noqa: F811
    line, _ = paid(gw, browser)

    def down(message):
        raise nodes.NetworkError("switch down")

    monkeypatch.setattr("apps.network.transport.to_switch", down)
    r = dispute(browser, line)
    assert r.status_code == 503
    assert not BankDispute.objects.exists() and not Dispute.objects.exists()
    assert not BankTransaction.objects.filter(kind="dispute_credit").exists()


def test_the_switch_sends_issuer_messages_to_the_acquirer():
    seen = []
    message = iso.dispute_message(mti=iso.CHARGEBACK, original="0100123456ABCDEF123456",
                                  case="CB0123456789", amount=100, reason_code="1301")

    def to_acquirer(m):
        seen.append(m)
        return {"message": iso.response_to(m, iso.APPROVED), "trace": []}

    def to_issuer(m):
        raise AssertionError("a chargeback never goes to the issuer")

    reply = nodes.switch(message, to_issuer, to_acquirer)
    assert seen == [message] and reply["message"]["mti"] == "0432"
    assert reply["message"]["fields"]["48"] == "CB0123456789"


@pytest.mark.django_db
def test_the_acquirer_endpoint_needs_a_signed_message(settings):
    client = Client()
    message = iso.dispute_message(mti=iso.CHARGEBACK, original="0100123456ABCDEF123456",
                                  case="CB0123456789", amount=100, reason_code="1301")
    body = json.dumps(message).encode()
    assert client.post("/net/acquirer", body, content_type="application/json").status_code == 401
    r = client.post("/net/acquirer", body, content_type="application/json",
                    HTTP_NETWORK_SIGNATURE=signing.sign(body))
    assert r.status_code == 200
    assert json.loads(r.content)["message"]["fields"]["39"] == iso.NO_RECORD
    assert not DisputeEvent.objects.exists()
