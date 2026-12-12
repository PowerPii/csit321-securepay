"""v2 self-healing: links that notice, stand-in, store and forward (docs/v2/SELF-HEALING.md)."""
from datetime import timedelta

import httpx
import pytest
from django.utils import timezone

from apps.bank.test_personal import browser, card_of, op, pay, sign_up  # noqa: F401
from apps.network import acquirer, iso, nodes, transport
from apps.operations.tests import body, signature_ok
from apps.resilience import service as resilience
from apps.resilience.models import Link, StoredMessage

ISSUER_URL = "http://network-issuer:8001/net/issuer"
CARD = "4242424242424242"


def request_for(number=CARD, amount=4590, **extra):
    return iso.authorisation_request(pan=number, expiry_month=12, expiry_year=2030,
                                     amount=amount, merchant_id="mer_" + "B" * 24, **extra)


@pytest.fixture
def issuer_down(settings, monkeypatch):
    """The issuer's container is gone: the switch cannot reach it. Calls are counted."""
    calls = []

    def refuse(request):
        calls.append(request.url.path)
        raise httpx.ConnectError("refused", request=request)

    settings.SIM_ISSUER_URL = ISSUER_URL
    monkeypatch.setattr(transport, "TRANSPORT", httpx.MockTransport(refuse))
    return calls


def issuer_back(settings, monkeypatch):
    settings.SIM_ISSUER_URL = ""  # in-process again
    monkeypatch.setattr(transport, "TRANSPORT", None)
    Link.objects.filter(name=resilience.SWITCH_ISSUER).update(next_probe_at=timezone.now())


def held_mtis(link=resilience.SWITCH_ISSUER):
    return list(StoredMessage.objects.filter(link=link, delivered_at=None)
                .values_list("mti", flat=True))


# --- stand-in -------------------------------------------------------------------------------

@pytest.mark.django_db
def test_switch_stands_in_for_a_plain_payment_and_keeps_an_advice(issuer_down):
    reply = nodes.switch(request_for(), transport.to_issuer)
    message, hop = reply["message"], reply["trace"][0]
    assert iso.response_code(message) == iso.APPROVED and len(message["fields"]["38"]) == 6
    assert hop["node"] == "switch" and hop["stand_in"] is True
    assert [h["node"] for h in reply["trace"]] == ["switch"]
    advice = StoredMessage.objects.get()
    assert (advice.kind, advice.mti, advice.link) == ("stand_in", "0120",
                                                      resilience.SWITCH_ISSUER)
    # Sealed: neither the card number nor its last four in the row, only a keyed hash.
    assert CARD not in advice.sealed and CARD[-4:] not in advice.card_hash
    opened = resilience._open(advice)
    assert opened["fields"]["2"] == CARD and opened["fields"]["38"] == message["fields"]["38"]
    assert Link.objects.get(name=resilience.SWITCH_ISSUER).status == "down"


@pytest.mark.django_db
@pytest.mark.parametrize(("request_kwargs", "code"), [
    ({"amount": 10_001}, iso.ISSUER_UNAVAILABLE),  # over S$100
    ({"cryptogram": "A" * 28}, iso.ISSUER_UNAVAILABLE),  # a network token: bank only
    ({"number": "4242424242424241"}, iso.INVALID_CARD_NUMBER),
])
def test_switch_does_not_stand_in_for_what_only_the_bank_can_judge(issuer_down,
                                                                    request_kwargs, code):
    reply = nodes.switch(request_for(**request_kwargs), transport.to_issuer)
    assert iso.response_code(reply["message"]) == code
    assert "stand_in" not in reply["trace"][0]
    assert not StoredMessage.objects.exists()


@pytest.mark.django_db
def test_stand_in_is_limited_per_card_and_refuses_an_expired_card(issuer_down):
    codes = [iso.response_code(nodes.switch(request_for(), transport.to_issuer)["message"])
             for _ in range(3)]
    assert codes == ["00", "00", "91"]  # SIM_STANDIN_PER_CARD = 2
    other = nodes.switch(request_for("5555555555554444"), transport.to_issuer)
    assert iso.response_code(other["message"]) == "00"
    expired = iso.authorisation_request(pan="4000056655665556", expiry_month=1,
                                        expiry_year=2024, amount=100,
                                        merchant_id="mer_" + "B" * 24)
    assert iso.response_code(nodes.switch(expired, transport.to_issuer)["message"]) == "54"


# --- links ----------------------------------------------------------------------------------

@pytest.mark.django_db
def test_a_down_issuer_is_not_waited_for_on_every_payment(issuer_down, settings):
    for _ in range(3):
        nodes.switch(request_for("5555555555554444", amount=50_000), transport.to_issuer)
    assert len(issuer_down) == 1  # one timeout, then answered at once until the next probe
    Link.objects.filter(name=resilience.SWITCH_ISSUER).update(
        next_probe_at=timezone.now() - timedelta(seconds=1))
    nodes.switch(request_for("5555555555554444", amount=50_000), transport.to_issuer)
    assert len(issuer_down) == 2  # the probe
    link = Link.objects.get(name=resilience.SWITCH_ISSUER)
    assert link.status == "down" and link.failures == 2 and link.down_since is not None


# --- store and forward, in order ------------------------------------------------------------

@pytest.mark.django_db
def test_the_bank_gets_the_stand_in_and_its_capture_in_order_once_back(
        gw, browser, settings, monkeypatch, issuer_down):  # noqa: F811
    sign_up(browser)
    card = card_of(browser)
    auth = pay(gw, card, 4_590, 1, merchant_name="Demo Shop")
    assert auth["status"] == "approved" and auth["network"]["stand_in"] is True
    assert [h["node"] for h in auth["network"]["trace"]] == ["acquirer", "switch"]
    # The bank knows nothing yet: no hold on the account.
    assert browser.get("/bank/api/account").json()["pending"] == 0

    captured = gw.post_json("/sim/capture", {"operation_id": op(2), "amount": 4_590,
                                             "authorisation_id": auth["operation_id"]}).json()
    assert captured["status"] == "approved" and captured["network"]["stored"] is True
    assert held_mtis() == ["0120", "0220"]

    issuer_back(settings, monkeypatch)
    report = acquirer.health()
    assert report["nodes"]["issuer"]["status"] == "up"
    assert report["nodes"]["switch"]["held"] == 0
    assert report["stand_in_approvals_last_hour"] == 1
    delivered = StoredMessage.objects.order_by("delivered_at", "id")
    assert [(m.mti, m.response_code) for m in delivered] == [("0120", "00"), ("0220", "00")]
    account = browser.get("/bank/api/account").json()
    assert (account["balance"], account["pending"]) == (95_410, 0)
    assert account["transactions"][0]["status"] == "posted"


@pytest.mark.django_db
def test_while_messages_are_held_new_follow_ups_queue_behind_them(settings, monkeypatch,
                                                                  issuer_down):
    nodes.switch(request_for(), transport.to_issuer)  # stand-in: an advice is held
    issuer_back(settings, monkeypatch)
    Link.objects.filter(name=resilience.SWITCH_ISSUER).update(
        next_probe_at=timezone.now() + timedelta(minutes=1))  # not probed yet
    original = {"stan": "123456", "rrn": "ABCDEFGHIJKL"}
    capture = iso.follow_up(mti=iso.ADVICE, amount=100, merchant_id="mer_" + "B" * 24,
                            original=original)
    reply = nodes.switch(capture, transport.to_issuer)
    assert reply["trace"][0]["stored"] is True and iso.response_code(reply["message"]) == "00"
    assert held_mtis() == ["0120", "0220"]


@pytest.mark.django_db
def test_a_stand_in_advice_counts_once_even_if_delivered_twice(gw, browser):  # noqa: F811
    sign_up(browser)
    card = card_of(browser)
    request = iso.authorisation_request(pan=card["number"],
                                        expiry_month=card["expiry_month"],
                                        expiry_year=card["expiry_year"], amount=150_000,
                                        merchant_id="mer_" + "B" * 24)
    advice = iso.stand_in_advice(request, "ABC123")
    for _ in range(2):  # the reply to the first was lost, so the switch sends it again
        assert iso.response_code(nodes.issuer(advice)["message"]) == "00"
    account = browser.get("/bank/api/account").json()
    # Over the S$1,000 available: the payment went through, so the money is owed.
    assert (account["pending"], account["available"]) == (150_000, -50_000)


# --- the echo test the gateway runs ----------------------------------------------------------

@pytest.mark.django_db
def test_health_is_signed_and_says_which_node_is_down(gw, settings, issuer_down):
    nodes.switch(request_for(), transport.to_issuer)
    response = gw.get("/sim/network/health")
    assert response.status_code == 200
    assert signature_ok(response, settings.SIMULATOR_SIGNING_SECRET)
    data = response.json()
    assert data["object"] == "network_health"
    assert {n: v["status"] for n, v in data["nodes"].items()} == {
        "acquirer": "up", "switch": "up", "issuer": "down"}
    assert data["nodes"]["switch"]["held"] == 1
    assert CARD not in response.content.decode()


@pytest.mark.django_db
def test_health_when_the_switch_is_down(settings, monkeypatch):
    settings.SIM_SWITCH_URL = "http://network-switch:8001/net/switch"

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(transport, "TRANSPORT", httpx.MockTransport(refuse))
    data = acquirer.health()
    assert {n: v["status"] for n, v in data["nodes"].items()} == {
        "acquirer": "up", "switch": "down", "issuer": "unknown"}
    assert data["nodes"]["switch"]["held"] is None
    # And a payment meanwhile is answered 91 without waiting for the switch again.
    declined = acquirer.authorise(body())
    assert not declined.approved and declined.decline_reason == "issuer_unavailable"


def test_queue_report_parsing():
    assert resilience.parse_queue("SF000003000042") == (3, 42)
    assert resilience.parse_queue("SF12") is None and resilience.parse_queue(None) is None
