"""v2 monthly statements: a seller's month as a PDF that ties to the ledger."""
import re
import uuid
from datetime import datetime, timedelta

import pytest

from apps.common import pdf
from apps.ledger import fees, jobs, settlement, statements
from apps.refunds.tests import captured_payment, refund

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

SPLIT = fees.split(4590)  # fee 163, reserve 459, net 3968


def this_month():
    d = settlement.sgt_today()
    return d.year, d.month


def text_of(raw: bytes) -> str:
    return raw.decode("latin-1")


def test_month_ties_to_the_ledger(shop, fake_sim, django_capture_on_commit_callbacks):
    first = captured_payment(shop)
    captured_payment(shop)
    refund(shop, first, 500)
    jobs.release_reserves(now=first.captured_at + timedelta(days=8))
    with django_capture_on_commit_callbacks(execute=True):
        r = shop.post("/v1/payouts", {"amount": 1000}, format="json",
                      headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 201, r.content

    s = statements.build(shop.merchant, *this_month())
    t, c = s["totals"], s["counts"]
    assert s["balanced"] and not s["complete"] and s["opening"] == 0
    assert c == {"payments": 2, "refunds": 1, "chargebacks": 0, "payouts": 1}
    assert t["payments"] == 2 * 4590 and t["refunds"] == -500 and t["payouts"] == -1000
    assert t["fees"] == -2 * SPLIT.fee
    assert t["reserve_held"] == -2 * SPLIT.reserve and t["reserve_released"] == 2 * SPLIT.reserve
    assert s["closing"] == 2 * SPLIT.net + 2 * SPLIT.reserve - 500 - 1000
    assert s["closing_reserve"] == 0
    assert s["rows"][-1]["balance"] == s["closing"]
    for row in s["rows"]:
        assert row["amount"] + row["fees"] + row["reserve"] == row["net"]
    kinds = [row["what"] for row in s["rows"]]
    assert kinds.count("Payment received") == 2 and "Payout to your bank" in kinds
    assert "Refund to customer" in kinds and kinds.count("Reserve released") == 2


def test_pdf_shows_the_month_and_no_test_wording(shop, fake_sim):
    payment = captured_payment(shop)
    year, month = this_month()
    raw = statements.render(statements.build(shop.merchant, year, month))
    text = text_of(raw)
    assert text.startswith("%PDF-1.4") and text.rstrip().endswith("%%EOF")
    for fact in ("Monthly statement", "Payment received", payment.reference,
                 shop.merchant.public_id, "Page 1 of 1", "Balance to date",
                 statements.money(SPLIT.net)):
        assert fact in text, fact
    for word in ("test", "Test", "TEST", "sandbox", "simulated"):
        assert word not in text


def test_long_month_runs_over_several_pages():
    page_count = re.compile(rb"/Type /Pages /Kids \[[^\]]*\] /Count (\d+)")
    pages = [pdf.Page() for _ in range(3)]
    raw = pdf.render_pages(pages, title="x")
    assert int(page_count.search(raw).group(1)) == 3
    assert raw.count(b"/Type /Page ") == 3
    with pytest.raises(ValueError):
        pdf.render_pages([])


def test_many_rows_paginate(shop, fake_sim):
    captured_payment(shop)
    s = statements.build(shop.merchant, *this_month())
    s["rows"] = s["rows"] * 60
    text = text_of(statements.render(s))
    assert "Page 1 of 4" in text and "Page 4 of 4" in text and "Page 5 of" not in text


def test_months_go_back_to_the_first_entry(shop, fake_sim):
    year, month = this_month()
    assert statements.available_months(shop.merchant, False) == [(year, month)]
    captured_payment(shop)
    later = datetime(year + 1, 3, 2, 12, tzinfo=statements.SGT)
    months = statements.available_months(shop.merchant, False, now=later)
    assert months[0] == (year + 1, 3) and months[-1] == (year, month)
    assert len(months) == 3 + (12 - month) + 1
    s = statements.build(shop.merchant, year, month, now=later)
    assert s["complete"] and s["balanced"]
    assert "Closing balance" in text_of(statements.render(s))
    # A month with nothing in it still shows the balance carried over.
    empty = statements.build(shop.merchant, year + 1, 2, now=later)
    assert empty["rows"] == [] and empty["opening"] == empty["closing"] == s["closing"]


def test_staff_api(staff_client, shop, other_shop, fake_sim):
    payment = captured_payment(shop)
    captured_payment(other_shop, amount=1000)
    year, month = this_month()
    key = f"{year:04d}-{month:02d}"

    operator = staff_client("merchant_operator", merchant=shop.merchant)
    listed = operator.get("/internal/statements").json()
    assert listed["count"] == 1
    one = listed["data"][0]
    assert one["month"] == key and one["complete"] is False
    assert one["pdf_url"] == f"/internal/statements/{key}/pdf"

    r = operator.get(one["pdf_url"])
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
    assert r["Content-Disposition"] == f'attachment; filename="{one["filename"]}"'
    assert r["Cache-Control"] == "no-store"
    text = text_of(r.content)
    assert payment.reference in text and other_shop.merchant.name not in text

    assert operator.get("/internal/statements/2019-01/pdf").status_code == 400
    assert operator.get("/internal/statements/latest/pdf").status_code == 400
    assert staff_client("administrator").get("/internal/statements").status_code == 403
    assert staff_client("fraud_analyst").get("/internal/statements").status_code == 403
