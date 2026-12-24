"""Merchant API request log (v2 developer upgrade, 24 Dec 2026)."""
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.apilog.models import ApiRequest
from apps.common.middleware import REQUEST_ID_HEADER

pytestmark = pytest.mark.django_db(databases=["default", "vault"])


def test_each_authenticated_call_is_logged_with_its_request_id(shop):
    key = str(uuid.uuid4())
    r = shop.create_payment(key=key)
    assert r.status_code == 201
    row = ApiRequest.objects.get()
    assert row.request_id == r[REQUEST_ID_HEADER]
    assert (row.merchant_id, row.method, row.path, row.status_code) == (
        shop.merchant.pk, "POST", "/v1/payments", 201)
    assert row.idempotency_key == key and not row.replayed and row.livemode is False
    assert row.key_hint == shop.api_key.hint and shop.key not in str(vars(row))
    # The same key again is answered from the stored reply, and the log says so.
    shop.create_payment(key=key)
    assert ApiRequest.objects.latest("id").replayed is True


def test_errors_keep_their_code_but_never_the_body(shop):
    r = shop.post("/v1/payments", {"amount": -1, "customer_email": "secret@example.com"},
                  format="json", headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 400
    row = ApiRequest.objects.get()
    assert row.error_code == r.json()["error"]["code"]
    assert "secret@example.com" not in str(vars(row))


def test_query_strings_are_not_kept(shop):
    shop.get("/v1/payments?customer_email=secret@example.com")
    assert all("secret" not in r.path for r in ApiRequest.objects.all())


def test_calls_without_a_valid_key_and_other_paths_are_not_logged(shop, client):
    client.post("/v1/payments", {}, content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sp_test_" + "x" * 32)
    client.get("/healthz")
    assert not ApiRequest.objects.exists()


def test_purge_keeps_30_days(shop, settings):
    shop.create_payment()
    old = ApiRequest.objects.get()
    ApiRequest.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=31))
    shop.create_payment()
    assert ApiRequest.purge_expired() == 1 and ApiRequest.objects.count() == 1


# --- Dashboard: /internal/api-requests -------------------------------------------------------

def test_operators_see_their_own_calls_with_a_24_hour_summary(staff_client, shop, other_shop):
    shop.create_payment()
    shop.post("/v1/payments", {}, format="json", headers={"Idempotency-Key": "k-bad"})
    other_shop.create_payment()
    op = staff_client("merchant_operator", merchant=shop.merchant)
    d = op.get("/internal/api-requests?mode=test").json()
    assert d["count"] == 2 and "merchant" not in d["data"][0]
    s = d["summary"]
    assert (s["requests_24h"], s["errors_24h"], s["error_rate_24h"]) == (2, 1, 0.5)
    assert s["p95_ms"] is not None and s["retention_days"] == 30
    errors = op.get("/internal/api-requests?status=error").json()["data"]
    assert [e["status"] for e in errors] == [400] and errors[0]["idempotency_key"] == "k-bad"
    assert op.get("/internal/api-requests?q=k-bad").json()["count"] == 1
    rid = errors[0]["id"]
    assert op.get(f"/internal/api-requests?q={rid}").json()["data"][0]["id"] == rid
    assert op.get("/internal/api-requests?mode=live").json()["count"] == 0


def test_administrators_see_every_merchant_and_analysts_none(staff_client, shop, other_shop):
    shop.create_payment()
    other_shop.create_payment()
    d = staff_client("administrator").get("/internal/api-requests").json()
    assert d["count"] == 2 and {r["merchant"]["name"] for r in d["data"]} == {
        "Demo Shop", "Other Shop"}
    assert staff_client("fraud_analyst").get("/internal/api-requests").status_code == 403


def test_filters_are_checked(staff_client, shop):
    op = staff_client("merchant_operator", merchant=shop.merchant)
    assert op.get("/internal/api-requests?status=teapot").status_code == 400
    assert op.get("/internal/api-requests?method=BREW").status_code == 400
