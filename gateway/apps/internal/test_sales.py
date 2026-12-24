"""v2 seller upgrade (24 Dec 2026): Sales insights, Customers and the payments CSV."""
import csv
import io
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.internal.tests import pay
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

ITEMS = [{"name": "Kaya toast set", "quantity": 2, "unit_amount": 450},
         {"name": "Kopi O", "quantity": 1, "unit_amount": 180}]


@pytest.fixture
def operator(staff_client, shop):
    return staff_client("merchant_operator", merchant=shop.merchant)


@pytest.fixture
def sales(shop, other_shop, fake_sim):
    """Two paid orders from Alex (one with line items), one from Bea, one declined try,
    one unpaid checkout, and another shop's order that must never show."""
    a1 = pay(shop, customer_email="alex@example.com", amount=1080, line_items=ITEMS)
    a2 = pay(shop, customer_email="Alex@Example.com", amount=2000)
    b1 = pay(shop, customer_email="bea@example.com", amount=3000)
    declined = pay(shop, customer_email="cy@example.com", card="4000000000000002")
    open_checkout = Payment.objects.get(public_id=shop.create_payment().json()["id"])
    theirs = pay(other_shop, customer_email="alex@example.com", amount=9999)
    assert {a1.status, a2.status, b1.status, theirs.status} == {"authorised"}
    assert declined.status == "declined" and open_checkout.status == "created"
    return a1, a2, b1


# --- Sales -----------------------------------------------------------------------------------

def test_sales_totals_count_only_paid_orders_of_this_shop(operator, sales):
    d = operator.get("/internal/sales?range=7d&mode=test").json()
    t = d["totals"]
    assert (t["orders"], t["revenue"], t["average_order"]) == (3, 6080, 2027)
    assert t["customers"] == 2  # Alex's two spellings are one shopper
    assert (t["repeat_customers"], t["repeat_rate"]) == (1, 0.5)
    assert t["refunded"] == 0 and t["net"] == 6080
    assert len(d["daily"]) == 7 and d["daily"][-1] == {
        "date": d["daily"][-1]["date"], "orders": 3, "revenue": 6080}
    assert d["best_day"]["revenue"] == 6080
    assert d["change"]["revenue"] is None  # nothing in the week before to compare with


def test_sales_funnel_items_methods_and_hours(operator, sales):
    d = operator.get("/internal/sales?range=30d").json()
    f = d["funnel"]
    assert (f["started"], f["paid"], f["declined"]) == (5, 3, 1)
    assert f["conversion"] == 0.6
    items = {i["name"]: i for i in d["top_items"]}
    assert items["Kaya toast set"] == {"name": "Kaya toast set", "quantity": 2,
                                       "revenue": 900, "orders": 1}
    assert items["Kopi O"]["revenue"] == 180
    methods = {m["method"]: m for m in d["methods"]}
    assert methods["card"]["orders"] == 3 and methods["paynow"]["orders"] == 0
    assert len(d["hours"]) == 7 and all(len(h) == 24 for h in d["hours"])
    assert sum(map(sum, d["hours"])) == 3


def test_sales_compares_with_the_period_before(operator, sales):
    a1, _, _ = sales
    Payment.objects.filter(pk=a1.pk).update(created_at=timezone.now() - timedelta(days=10))
    d = operator.get("/internal/sales?range=7d").json()
    assert d["totals"]["revenue"] == 5000 and d["previous"]["revenue"] == 1080
    assert d["change"]["revenue"] == round((5000 - 1080) / 1080, 4)


def test_sales_follows_the_mode_switch(operator, sales):
    assert operator.get("/internal/sales?mode=live").json()["totals"]["orders"] == 0


def test_sales_range_is_checked(operator):
    r = operator.get("/internal/sales?range=1y")
    assert r.status_code == 400 and r.json()["error"]["param"] == "range"


def test_administrators_see_every_shop_and_analysts_do_not_see_sales(staff_client, sales):
    assert staff_client("administrator").get("/internal/sales").json()["totals"]["orders"] == 4
    assert staff_client("fraud_analyst").get("/internal/sales").status_code == 403


# --- Customers -------------------------------------------------------------------------------

def test_customers_are_grouped_by_email_and_masked(operator, sales):
    d = operator.get("/internal/customers?mode=test").json()
    assert d["count"] == 2 and d["summary"] == {"customers": 2, "returning": 1}
    alex, bea = d["data"]  # most spent first: Alex 30.80, Bea 30.00
    assert bea["email"] == "b•••@example.com" and bea["orders"] == 1
    assert alex["email"] == "a•••@example.com" and alex["orders"] == 2
    assert alex["spent"] == 3080 and alex["average_order"] == 1540
    assert "alex@" not in str(d).lower()
    assert alex["id"].startswith("cus_") and len(alex["id"]) == 24


def test_customer_detail_lists_their_payments_only(operator, sales, shop):
    alex = next(c for c in operator.get("/internal/customers").json()["data"]
                if c["orders"] == 2)
    d = operator.get(f"/internal/customers/{alex['id']}").json()
    # Every status shows, so the unpaid checkout (the fixture's default email) is listed too.
    assert d["orders"] == 2 and len(d["payments"]) == 3
    assert sorted(p["status"] for p in d["payments"]) == ["authorised", "authorised", "created"]
    assert {p["customer"] for p in d["payments"]} == {"a•••@example.com", "A•••@Example.com"}


def test_customer_keys_differ_per_shop_and_do_not_open_elsewhere(staff_client, sales,
                                                                 other_shop, operator):
    mine = {c["id"] for c in operator.get("/internal/customers").json()["data"]}
    theirs_op = staff_client("merchant_operator", merchant=other_shop.merchant)
    theirs = {c["id"] for c in theirs_op.get("/internal/customers").json()["data"]}
    assert len(theirs) == 1 and not mine & theirs
    for key in mine:
        assert theirs_op.get(f"/internal/customers/{key}").status_code == 404
    assert operator.get("/internal/customers/cus_nothere").status_code == 404


def test_customer_search_needs_the_whole_address(operator, sales):
    assert operator.get("/internal/customers?q=bea@example.com").json()["count"] == 1
    assert operator.get("/internal/customers?q=bea").json()["count"] == 0


def test_customers_is_for_shops_only(staff_client):
    assert staff_client("administrator").get("/internal/customers").status_code == 403


# --- Payments CSV ----------------------------------------------------------------------------

def read_csv(response):
    text = response.content.decode("utf-8")
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:])))


def test_csv_has_the_lists_rows_masked_and_is_audited(operator, sales, shop):
    r = operator.get("/internal/payments/export.csv?mode=test&status=authorised")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    assert "attachment" in r["Content-Disposition"] and r["Cache-Control"] == "no-store"
    rows = read_csv(r)
    assert len(rows) == 3 and {row["status"] for row in rows} == {"authorised"}
    bea = next(row for row in rows if row["amount"] == "30.00")
    assert bea["customer"] == "b•••@example.com" and bea["amount_sgd"] == "30.00"
    assert bea["payment_method"] == "card" and bea["mode"] == "test"
    event = AuditEvent.objects.get(action="payments.exported")
    assert event.details["rows"] == 3 and event.details["filters"]["status"] == "authorised"


def test_csv_cells_cannot_run_as_formulas(operator, shop, fake_sim):
    pay(shop, order_reference="=HYPERLINK(1)")
    rows = read_csv(operator.get("/internal/payments/export.csv"))
    assert rows[0]["order_reference"] == "'=HYPERLINK(1)"


def test_csv_shows_only_this_shops_payments(operator, sales):
    rows = read_csv(operator.get("/internal/payments/export.csv"))
    assert all(row["merchant"] == "Demo Shop" for row in rows) and len(rows) == 5
