"""v2 ZK age proofs: the gateway's side (docs/v2/ZK-AGE.md).

The proof in test_vector.json was made by zk/build.sh with the committed keys, for birth
date 1999-03-15, cutoff 20081212 and challenge 12345678901234567890. The tests pin the
payment's challenge and the cutoff to those values, and sign the credential as the bank does.
"""
import copy
import json
from datetime import date
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from apps.agecheck import groth16, service
from apps.audit.models import AuditEvent
from apps.events import signing
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db(databases=["default", "vault"])
VECTOR = json.loads((Path(__file__).with_name("test_vector.json")).read_text())
CHALLENGE = VECTOR["publicSignals"][2]
CUTOFF = int(VECTOR["publicSignals"][1])


def credential(settings, commitment=None, obj="age_credential"):
    text = json.dumps({"object": obj, "issuer": "SecurePay Bank",
                       "commitment": commitment or VECTOR["commitment"],
                       "issued_at": "2026-12-12T00:00:00Z"}, separators=(",", ":"))
    return text, signing.sign(text.encode(), settings.SIMULATOR_SIGNING_SECRET)


def body(settings, **changes):
    text, sig = credential(settings)
    data = {"proof": copy.deepcopy(VECTOR["proof"]),
            "public_signals": list(VECTOR["publicSignals"]),
            "credential": text, "signature": sig}
    data.update(changes)
    return data


@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(service, "challenge", lambda payment: CHALLENGE)
    monkeypatch.setattr(service, "cutoff", lambda minimum_age, today=None: CUTOFF)


def create(shop, **extra):
    from conftest import valid_body

    r = shop.create_payment(valid_body(**extra))
    assert r.status_code == 201, r.content
    return r


def url(payment, suffix=""):
    return f"/checkout/{payment.checkout_session_id}{suffix}"


# --- the proof check itself -------------------------------------------------------------------

def test_the_vector_proof_checks_and_a_changed_signal_does_not():
    assert groth16.verify(VECTOR["proof"], VECTOR["publicSignals"])
    for i in range(3):
        signals = list(VECTOR["publicSignals"])
        signals[i] = str(int(signals[i]) + 1)
        assert not groth16.verify(VECTOR["proof"], signals)


@pytest.mark.parametrize("change", [
    lambda p: p.update(pi_a=["1", "3", "1"]),  # not on the curve
    lambda p: p.update(pi_a=["x", "2", "1"]),
    lambda p: p.update(pi_b=[["1", "2"], ["3", "4"], ["1", "0"]]),
    lambda p: p.update(pi_c=[str(2**300), "1", "1"]),
    lambda p: p.update(protocol="plonk"),
])
def test_malformed_proofs_are_refused_before_any_maths(change):
    proof = copy.deepcopy(VECTOR["proof"])
    change(proof)
    with pytest.raises(groth16.BadProof):
        groth16.verify(proof, VECTOR["publicSignals"])


def test_cutoff_and_challenge():
    assert service.cutoff(18, date(2026, 12, 12)) == 20081212
    assert service.cutoff(18, date(2028, 2, 29)) == 20100228  # leap day
    payment = Payment(public_id="pay_" + "a" * 24)
    other = Payment(public_id="pay_" + "b" * 24)
    assert service.challenge(payment) == service.challenge(payment) != service.challenge(other)
    assert int(service.challenge(payment)) < groth16.curve_order


# --- the merchant API and checkout --------------------------------------------------------------

def test_minimum_age_on_create_and_in_the_payment(shop, payment_schema):
    r = create(shop, minimum_age=18)
    data = r.json()
    payment_schema.validate(data)
    assert data["age_check"] == {"minimum_age": 18, "status": "required", "verified_at": None}
    for bad in (12, 31, "18", True):
        from conftest import valid_body

        r = shop.create_payment(valid_body(minimum_age=bad))
        assert r.status_code == 400 and r.json()["error"]["param"] == "minimum_age"
    assert create(shop).json()["age_check"] is None


def test_checkout_asks_for_the_proof_and_links_to_the_bank(shop, settings):
    settings.BANK_APP_URL = "https://bank.example.test"
    payment = Payment.objects.get(public_id=create(shop, minimum_age=18).json()["id"])
    data = APIClient().get(url(payment)).json()["age_check"]
    assert data["minimum_age"] == 18 and data["verified"] is False
    assert data["prove_url"].startswith("https://bank.example.test/prove-age#")
    import base64

    packed = data["prove_url"].split("#", 1)[1]
    request = json.loads(base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)))
    assert request["challenge"] == service.challenge(payment)
    assert request["minimum_age"] == 18 and request["return"] == payment.checkout_url


def test_no_submit_before_the_proof_then_a_good_proof_lets_it_through(
        shop, settings, pinned, fake_sim, payment_schema):
    payment = Payment.objects.get(public_id=create(shop, minimum_age=18).json()["id"])
    browser = APIClient()
    card = {"number": "4242424242424242", "expiry_month": 12, "expiry_year": 2030,
            "cvc": "123", "privacy_consent": True}
    assert browser.post(url(payment, "/card"), card, format="json").status_code == 200
    r = browser.post(url(payment, "/submit"), {}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "age_check_required"

    r = browser.post(url(payment, "/age-proof"), body(settings), format="json")
    assert r.status_code == 200, r.content
    assert r.json()["age_check"]["verified"] is True
    event = AuditEvent.objects.get(action="payment.age_verified")
    assert "1999" not in json.dumps(event.details)
    r = browser.post(url(payment, "/submit"), {}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "authorised"
    data = shop.get(f"/v1/payments/{payment.public_id}").json()
    payment_schema.validate(data)
    assert data["age_check"]["status"] == "verified"


@pytest.mark.parametrize(("change", "reason"), [
    (lambda s: {"signature": "t=1,v1=00"}, "bad_bank_signature"),
    (lambda s: dict(zip(("credential", "signature"),
                        credential(s, obj="something_else"), strict=True)),
     "not_an_age_credential"),
    (lambda s: dict(zip(("credential", "signature"), credential(s, commitment="7"),
                        strict=True)), "commitment_mismatch"),
    (lambda s: {"public_signals": [VECTOR["publicSignals"][0], VECTOR["publicSignals"][1],
                                   "999"]}, "wrong_challenge"),
    (lambda s: {"proof": {**VECTOR["proof"], "pi_c": VECTOR["proof"]["pi_a"]}},
     "proof_failed"),
])
def test_bad_proofs_are_refused_and_logged(shop, settings, pinned, change, reason):
    payment = Payment.objects.get(public_id=create(shop, minimum_age=18).json()["id"])
    r = APIClient().post(url(payment, "/age-proof"), body(settings, **change(settings)),
                         format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "age_proof_invalid"
    assert AuditEvent.objects.get(action="payment.age_proof_rejected").details == \
        {"reason": reason}
    payment.refresh_from_db()
    assert payment.age_verified_at is None


def test_a_proof_for_a_younger_cutoff_is_not_enough(shop, settings, monkeypatch):
    monkeypatch.setattr(service, "challenge", lambda payment: CHALLENGE)
    monkeypatch.setattr(service, "cutoff", lambda minimum_age, today=None: CUTOFF - 1)
    payment = Payment.objects.get(public_id=create(shop, minimum_age=21).json()["id"])
    r = APIClient().post(url(payment, "/age-proof"), body(settings), format="json")
    assert r.status_code == 422
    assert AuditEvent.objects.get(action="payment.age_proof_rejected").details == \
        {"reason": "cutoff_too_late"}


def test_tries_are_limited(shop, settings, pinned):
    payment = Payment.objects.get(public_id=create(shop, minimum_age=18).json()["id"])
    browser = APIClient()
    for _ in range(service.ATTEMPTS):
        assert browser.post(url(payment, "/age-proof"), body(settings, signature="t=1,v1=0"),
                            format="json").status_code == 422
    r = browser.post(url(payment, "/age-proof"), body(settings), format="json")
    assert r.status_code == 429


def test_no_age_check_needed(shop, settings):
    payment = Payment.objects.get(public_id=create(shop).json()["id"])
    r = APIClient().post(url(payment, "/age-proof"), body(settings), format="json")
    assert r.status_code == 409
