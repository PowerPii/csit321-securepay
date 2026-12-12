"""v2 network tokens: SecurePay Bank's token service (docs/v2/NETWORK-TOKENS.md)."""
import hashlib

from apps.issuing import service as issuing
from apps.issuing.models import IssuedCard
from apps.network import iso, nodes
from apps.operations.tests import MER, body, signature_ok
from apps.tokens import service
from apps.tokens.models import Cryptogram, NetworkToken

DEVICE = hashlib.sha256(b"passkey credential").hexdigest()
OTHER_DEVICE = hashlib.sha256(b"another phone").hexdigest()


def op(n: int) -> str:
    return "op_" + f"{n:024d}"


def provision(gw, number="4242424242424242", device=DEVICE, month=12, year=2030):
    return gw.post_json("/sim/tokens", {"number": number, "expiry_month": month,
                                        "expiry_year": year, "device_id": device})


def cryptogram(gw, token_ref, amount=4590, device=DEVICE, merchant=MER):
    return gw.post_json(f"/sim/tokens/{token_ref}/cryptogram",
                        {"device_id": device, "amount": amount, "merchant_id": merchant})


def pay(gw, issued, n=1, amount=4590):
    data = body(issued["number"], op=op(n), amount=amount, month=issued["expiry_month"],
                year=issued["expiry_year"])
    data["card"] = {**{k: v for k, v in data["card"].items() if k != "cvc"},
                    "cryptogram": issued["cryptogram"]}
    return gw.post_json("/sim/authorise", data)


def test_a_card_gets_a_device_bound_token_and_the_bank_keeps_no_number_in_clear(gw, settings):
    r = provision(gw)
    assert r.status_code == 200 and signature_ok(r, settings.SIMULATOR_SIGNING_SECRET)
    token = r.json()
    assert token["status"] == "active" and token["card_last4"] == "4242"
    assert token["brand"] == "visa" and token["token_ref"].startswith("ntk_")
    assert (token["token_expiry_month"], token["token_expiry_year"]) == (12, 2030)
    assert [h["node"] for h in token["network"]["trace"]] == ["acquirer", "switch", "issuer"]
    assert token["network"]["trace"][0]["mti_in"] == "0300"
    row = NetworkToken.objects.get(token_ref=token["token_ref"])
    assert "4242424242424242" not in str(row.__dict__)
    # The same card on the same device keeps its token; another device gets its own.
    assert provision(gw).json()["token_ref"] == token["token_ref"]
    assert provision(gw, device=OTHER_DEVICE).json()["token_ref"] != token["token_ref"]


def test_a_token_pays_once_per_cryptogram_and_the_issuer_decides_on_the_real_card(gw):
    token = provision(gw).json()
    issued = cryptogram(gw, token["token_ref"]).json()
    assert issued["status"] == "issued" and issued["number"].startswith("489537")
    assert issued["number"][-4:] == token["token_last4"] and len(issued["cryptogram"]) == 28
    first = pay(gw, issued).json()
    assert first["status"] == "approved"
    assert first["card"]["last4"] == token["token_last4"]  # the acquirer saw only the token
    assert first["network"]["network_token"] == {"token_last4": token["token_last4"]}
    assert issued["cryptogram"] not in str(first)
    again = pay(gw, issued, n=2).json()  # a cryptogram is used once
    assert again["status"] == "declined" and again["network"]["response_code"] == "05"


def test_a_cryptogram_is_for_one_amount_and_one_shop(gw):
    token = provision(gw).json()
    issued = cryptogram(gw, token["token_ref"], amount=1000).json()
    assert pay(gw, issued, amount=9999).json()["network"]["response_code"] == "05"
    other_shop = "mer_" + "Z" * 24
    issued = cryptogram(gw, token["token_ref"], merchant=other_shop).json()
    assert pay(gw, issued, n=2).json()["network"]["response_code"] == "05"


def test_a_token_without_a_cryptogram_or_from_another_device_is_refused(gw):
    token = provision(gw).json()
    assert cryptogram(gw, token["token_ref"], device=OTHER_DEVICE).json()["status"] == "declined"
    issued = cryptogram(gw, token["token_ref"]).json()
    data = body(issued["number"], op=op(5), month=issued["expiry_month"],
                year=issued["expiry_year"])  # typed in with a security code, no cryptogram
    r = gw.post_json("/sim/authorise", data).json()
    assert r["status"] == "declined" and r["network"]["response_code"] == "05"


def test_the_real_cards_rules_still_apply_through_the_token(gw):
    token = provision(gw, number="4000000000009995").json()  # insufficient funds
    issued = cryptogram(gw, token["token_ref"]).json()
    r = pay(gw, issued).json()
    assert r["status"] == "declined" and r["decline_reason"] == "insufficient_funds"


def test_a_deleted_token_stops_at_once(gw):
    token = provision(gw).json()
    issued = cryptogram(gw, token["token_ref"]).json()
    assert gw.post_json(f"/sim/tokens/{token['token_ref']}/delete",
                        {"device_id": OTHER_DEVICE}).json()["status"] == "declined"
    r = gw.post_json(f"/sim/tokens/{token['token_ref']}/delete", {"device_id": DEVICE})
    assert r.json()["status"] == "deleted"
    assert pay(gw, issued).json()["network"]["response_code"] == "62"
    assert cryptogram(gw, token["token_ref"]).json()["network"]["response_code"] == "62"


def test_cards_the_bank_refuses_get_no_token(gw):
    assert provision(gw, number="4000000000000002").json()["network"]["response_code"] == "05"
    assert provision(gw, year=2020).json()["network"]["response_code"] == "54"
    IssuedCard.objects.create(card_id="ic_" + "C" * 24, merchant_id=MER,
                              pan_hash=issuing.pan_hash("4571200000000007"), last4="0007",
                              expiry_month=12, expiry_year=2030, spending_limit=3000,
                              status=IssuedCard.Status.CANCELLED)
    r = provision(gw, number="4571200000000007").json()
    assert r["status"] == "declined" and r["network"]["response_code"] == "62"


def test_bad_requests_and_an_unreachable_bank(gw, monkeypatch):
    assert provision(gw, device="nope").status_code == 400
    assert provision(gw, number="4242424242424241").status_code == 400
    assert gw.post_json("/sim/tokens/ntk_bad/cryptogram", {}).status_code == 400

    def down(message, forward, forward_to_acquirer=None):
        return {"message": iso.response_to(message, iso.ISSUER_UNAVAILABLE), "trace": []}

    monkeypatch.setattr(nodes, "switch", down)
    r = provision(gw)
    assert r.status_code == 503 and r.json()["error"]["code"] == "issuer_unavailable"


def test_cryptograms_expire(gw):
    token = provision(gw).json()
    issued = cryptogram(gw, token["token_ref"]).json()
    Cryptogram.objects.update(expires_at="2020-01-01T00:00:00Z")
    assert pay(gw, issued).json()["network"]["response_code"] == "05"


def test_token_numbers_route_like_their_card():
    assert service.is_token("4895370000000000") and not service.is_token("4242424242424242")
    assert service._new_token_number("5555555555554444").startswith("522993")
