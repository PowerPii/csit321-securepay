"""v2 ZK age proofs: SecurePay Bank's date of birth and age credential (docs/v2/ZK-AGE.md)."""
import json
from pathlib import Path

from apps.bank import poseidon
from apps.bank.models import BankAccount
from apps.bank.test_personal import browser, post, sign_up  # noqa: F401 (fixture)
from apps.common.http import sign

VECTOR = Path(__file__).resolve().parents[3] / "gateway/apps/agecheck/test_vector.json"


def test_poseidon_matches_circomlib():
    # circomlibjs: poseidon([1, 2]), and the zk/build.sh test vector
    assert poseidon.poseidon2(1, 2) == \
        7853200120776062878684798364095072458815029376092732009249414926327459813530
    v = json.loads(VECTOR.read_text())
    assert poseidon.poseidon2(v["input"]["birth"], int(v["input"]["salt"])) == \
        int(v["commitment"])


def test_birth_date_at_sign_up_and_a_signed_credential(browser, settings):  # noqa: F811
    r = sign_up(browser, birth_date="1999-03-15")
    assert r.status_code == 201 and r.json()["birth_date_on_file"] is True
    assert "1999" not in r.content.decode()  # the overview never shows the date
    r = post(browser, "age-credential")
    assert r.status_code == 200 and r["Cache-Control"].startswith("no-store")
    data = r.json()
    assert data["birth"] == 19990315
    credential = json.loads(data["credential"])
    assert credential["object"] == "age_credential"
    assert int(credential["commitment"]) == poseidon.poseidon2(19990315, int(data["salt"]))
    ts = data["signature"].split(",")[0][2:]
    assert data["signature"] == sign(data["credential"].encode(),
                                     settings.SIMULATOR_SIGNING_SECRET, int(ts))
    # a fresh salt each time: two shops cannot link two proofs by the commitment
    again = post(browser, "age-credential").json()
    assert again["salt"] != data["salt"]
    assert json.loads(again["credential"])["commitment"] != credential["commitment"]


def test_birth_date_is_set_once_and_checked(browser):  # noqa: F811
    sign_up(browser)
    r = post(browser, "age-credential")
    assert r.status_code == 409 and r.json()["error"]["code"] == "birth_date_missing"
    for bad in ("15/03/1999", "1999-02-30", "1850-01-01", "2999-01-01", 19990315):
        r = post(browser, "birth-date", {"birth_date": bad})
        assert r.status_code == 400, bad
    r = post(browser, "birth-date", {"birth_date": "2010-06-01"})
    assert r.status_code == 200 and r.json()["birth_date_on_file"] is True
    assert BankAccount.objects.get().birth_date.isoformat() == "2010-06-01"
    r = post(browser, "birth-date", {"birth_date": "1990-01-01"})
    assert r.status_code == 409


def test_credential_needs_a_session_and_the_banks_page(browser):  # noqa: F811
    assert post(browser, "age-credential").status_code == 401
    sign_up(browser, birth_date="1999-03-15")
    assert post(browser, "age-credential", origin="https://shop.example").status_code == 403
