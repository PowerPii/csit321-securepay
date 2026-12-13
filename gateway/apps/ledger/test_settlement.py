"""v2 settlement files: each merchant's day as a CSV that ties to the ledger."""
import csv
import hashlib
import io
import json
import uuid
from datetime import datetime, timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from jsonschema import Draft202012Validator
from rest_framework.test import APIClient

from apps.events import signing
from apps.ledger import fees, jobs, settlement
from apps.ledger.models import SettlementFile
from apps.payments.models import Payment
from apps.refunds.tests import captured_payment, refund
from conftest import CONTRACTS

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

SPLIT = fees.split(4590)  # fee 163, reserve 459, net 3968


def today():
    return settlement.sgt_today()


def rows_of(f):
    return list(csv.DictReader(io.StringIO(f.content)))


def capture_with(shop, **body):
    from conftest import valid_body

    payment = Payment.objects.get(public_id=shop.create_payment(valid_body(**body)).json()["id"])
    browser = APIClient()
    base = f"/checkout/{payment.checkout_session_id}"
    browser.post(f"{base}/card", {"number": "4242424242424242", "expiry_month": 12,
                                  "expiry_year": 2030, "cvc": "123", "privacy_consent": True},
                 format="json")
    browser.post(f"{base}/submit", {}, format="json")
    r = shop.post(f"/v1/payments/{payment.public_id}/capture", {}, format="json",
                  headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 200, r.content
    payment.refresh_from_db()
    return payment


def test_capture_and_refund_tie_to_the_ledger(shop, fake_sim):
    payment = captured_payment(shop)
    refund(shop, payment, 500)
    f = settlement.generate(shop.merchant, today())
    assert f.public_id.startswith("stl_") and f.row_count == 2
    assert f.sha256 == hashlib.sha256(f.content.encode()).hexdigest()

    rows = rows_of(f)
    assert [r["type"] for r in rows] == ["capture", "refund", "total"]
    cap, ref, total = rows
    assert (cap["gross"], cap["fee"], cap["reserve"], cap["net"]) == (
        "45.90", "-1.63", "-4.59", "39.68")
    assert cap["payment_reference"] == payment.reference
    assert (cap["presentment_currency"], cap["presentment_amount"]) == ("SGD", "45.90")
    assert ref["refund_id"] and (ref["gross"], ref["net"]) == ("-5.00", "-5.00")
    assert total["net"] == "34.68" and total["description"] == "2 entries"

    s = f.summary
    assert s["balanced"] is True
    assert (s["opening_available"], s["closing_available"]) == (0, SPLIT.net - 500)
    assert (s["opening_reserve"], s["closing_reserve"]) == (0, SPLIT.reserve)
    assert s["counts"] == {"capture": 1, "refund": 1}
    assert s["gross"] + s["fees"] + s["reserve"] + s["payouts"] == s["net"]


def test_a_file_is_written_once_and_only_when_money_moved(shop, other_shop, fake_sim):
    assert settlement.generate(shop.merchant, today()) is None
    captured_payment(shop)
    first = settlement.generate(shop.merchant, today())
    captured_payment(shop)  # posted after the file: it is not added to it
    assert settlement.generate(shop.merchant, today()) == first
    assert SettlementFile.objects.get().row_count == 1
    with pytest.raises(PermissionError):
        first.save()
    # Another merchant with no entries gets no file.
    assert settlement.generate_day(today()) == [first]


def test_payout_release_and_fx_rows(shop, fake_sim, django_capture_on_commit_callbacks):
    call_command("publish_fx_rates", "--set", "THB=0.0385")
    thb = capture_with(shop, amount=119200, currency="THB")
    jobs.release_reserves(now=thb.captured_at + timedelta(days=8))
    with django_capture_on_commit_callbacks(execute=True):
        r = shop.post("/v1/payouts", {"amount": 1000}, format="json",
                      headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 201, r.content
    f = settlement.generate(shop.merchant, today())
    by_type = {row["type"]: row for row in rows_of(f)}
    cap = by_type["capture"]
    assert (cap["presentment_currency"], cap["presentment_amount"], cap["fx_rate"]) == (
        "THB", "1192.00", "0.0385")
    assert cap["gross"] == "45.89" and cap["fx_fee"] == "-0.46"
    rel = by_type["reserve_release"]
    assert rel["reserve"] == cap["reserve"].removeprefix("-")
    assert rel["net"] == rel["reserve"] and rel["gross"] == "0.00"
    po = by_type["payout"]
    assert (po["payout"], po["net"], po["gross"]) == ("-10.00", "-10.00", "0.00")
    assert po["payout_status"] == "paid" and po["bank_reference"].startswith("SPB")
    assert f.summary["balanced"] and f.summary["closing_reserve"] == 0


def test_days_follow_singapore_time_and_the_worker_waits_for_the_grace(shop, fake_sim):
    captured_payment(shop)
    day = today()
    midnight = datetime.combine(day + timedelta(days=1), datetime.min.time(),
                                tzinfo=settlement.SGT)
    assert settlement.run_due(now=midnight + timedelta(minutes=5)) == 0
    assert settlement.run_due(now=midnight + timedelta(minutes=20)) == 1
    assert SettlementFile.objects.get().business_date == day
    assert settlement.run_due(now=midnight + timedelta(minutes=40)) == 0


def test_the_worker_runs_the_job():
    from apps.events.management.commands import run_worker

    assert run_worker.write_settlement_files in run_worker.JOBS


def test_command(shop, fake_sim, capsys):
    captured_payment(shop)
    with pytest.raises(CommandError):
        call_command("settlement_files", "--date", today().isoformat())  # not over yet
    with pytest.raises(CommandError):
        call_command("settlement_files", "--date", "13-12-2026")
    # --print previews any day, today included, and saves nothing.
    call_command("settlement_files", "--date", today().isoformat(), "--merchant",
                 shop.merchant.public_id, "--print")
    out = capsys.readouterr()
    assert out.out.startswith("entry_id,type,") and "capture" in out.out
    assert "1 rows, balanced=True" in out.err
    assert not SettlementFile.objects.exists()
    call_command("settlement_files")  # due days only: today is not one
    assert not SettlementFile.objects.exists()


def test_merchant_api_lists_reads_and_downloads(shop, other_shop, fake_sim):
    captured_payment(shop)
    f = settlement.generate(shop.merchant, today())
    validator = Draft202012Validator(
        json.loads((CONTRACTS / "schemas" / "settlement-file.schema.json").read_text()))

    listed = shop.get("/v1/settlement_files")
    assert listed.status_code == 200 and listed.json()["has_more"] is False
    assert signing.verify(listed.content, listed["SecurePay-Signature"], shop.secret)
    one = shop.get(f"/v1/settlement_files/{f.public_id}").json()
    validator.validate(one)
    assert listed.json()["data"] == [one]
    assert one["csv_url"] == f"/v1/settlement_files/{f.public_id}/csv"

    r = shop.get(one["csv_url"])
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    assert r.content.decode() == f.content and r["SecurePay-File-SHA256"] == f.sha256
    assert signing.verify(r.content, r["SecurePay-Signature"], shop.secret)
    assert "attachment" in r["Content-Disposition"]

    # Another merchant: 404, as if it did not exist.
    assert other_shop.get(f"/v1/settlement_files/{f.public_id}").status_code == 404
    assert other_shop.get(f"/v1/settlement_files/{f.public_id}/csv").status_code == 404
    assert other_shop.get("/v1/settlement_files").json()["data"] == []


def test_staff_api_scopes_by_role(staff_client, shop, other_shop, fake_sim):
    captured_payment(shop)
    captured_payment(other_shop, amount=1000)
    mine, theirs = settlement.generate_day(today())[:2]
    if mine.merchant != shop.merchant:
        mine, theirs = theirs, mine

    operator = staff_client("merchant_operator", merchant=shop.merchant)
    r = operator.get("/internal/settlements").json()
    assert [d["id"] for d in r["data"]] == [mine.public_id]
    assert r["data"][0]["csv_url"] == f"/internal/settlements/{mine.public_id}/csv"
    assert operator.get(r["data"][0]["csv_url"]).content.decode() == mine.content
    assert operator.get(f"/internal/settlements/{theirs.public_id}/csv").status_code == 404
    assert operator.get("/internal/settlements?mode=live").json()["count"] == 0

    admin = staff_client("administrator")
    assert admin.get("/internal/settlements").json()["count"] == 2
    one = admin.get(f"/internal/settlements?merchant={other_shop.merchant.public_id}").json()
    assert [d["id"] for d in one["data"]] == [theirs.public_id]
    assert admin.get(f"/internal/settlements/{mine.public_id}/csv").status_code == 200

    assert staff_client("fraud_analyst").get("/internal/settlements").status_code == 403
