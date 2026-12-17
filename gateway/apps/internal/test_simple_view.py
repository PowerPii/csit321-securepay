"""v2 simple seller view (small-merchant revision, 17 Dec 2026): a merchant operator's menu
leaves out the developer pages until they turn developer tools on."""
import pytest
from django.utils import timezone

from apps.accounts.models import StaffAccount

pytestmark = pytest.mark.django_db(databases=["default", "vault"])


def turn(client, on):
    return client.post("/internal/me/developer-tools", {"on": on},
                       content_type="application/json")


def test_a_new_seller_starts_in_the_simple_view(staff_client, shop):
    op = staff_client("merchant_operator", merchant=shop.merchant)
    assert op.get("/internal/me").json()["developer_tools"] is False


def test_a_merchant_that_already_uses_its_api_key_keeps_the_developer_pages(staff_client,
                                                                             shop):
    shop.api_key.last_used_at = timezone.now()
    shop.api_key.save(update_fields=["last_used_at"])
    op = staff_client("merchant_operator", merchant=shop.merchant)
    assert op.get("/internal/me").json()["developer_tools"] is True


def test_a_merchant_with_a_webhook_address_keeps_the_developer_pages(staff_client, shop):
    shop.merchant.webhook_url = "https://shop.example.com/hooks"
    shop.merchant.save(update_fields=["webhook_url"])
    op = staff_client("merchant_operator", merchant=shop.merchant)
    assert op.get("/internal/me").json()["developer_tools"] is True


def test_the_operator_turns_developer_tools_on_and_off(staff_client, shop):
    shop.merchant.webhook_url = "https://shop.example.com/hooks"
    shop.merchant.save(update_fields=["webhook_url"])
    op = staff_client("merchant_operator", merchant=shop.merchant)
    r = turn(op, False)
    assert r.status_code == 200 and r.json()["developer_tools"] is False
    # Their choice wins over what the merchant uses, and is kept for the next sign-in.
    assert op.get("/internal/me").json()["developer_tools"] is False
    assert StaffAccount.objects.get(pk=op.account.pk).developer_tools is False
    assert turn(op, True).json()["developer_tools"] is True
    assert op.get("/internal/me").json()["developer_tools"] is True


def test_the_choice_is_each_operators_own(staff_client, shop):
    owner = staff_client("merchant_operator", merchant=shop.merchant)
    developer = staff_client("merchant_operator", merchant=shop.merchant)
    turn(developer, True)
    assert owner.get("/internal/me").json()["developer_tools"] is False
    assert developer.get("/internal/me").json()["developer_tools"] is True


def test_hidden_pages_still_answer_in_the_simple_view(staff_client, shop):
    op = staff_client("merchant_operator", merchant=shop.merchant)
    turn(op, False)
    assert op.get("/internal/merchant").status_code == 200  # API keys and webhook address
    assert op.get("/internal/webhooks").status_code == 200


@pytest.mark.parametrize("body", [{}, {"on": "yes"}, {"on": 1}, {"on": None}])
def test_only_true_or_false_is_accepted(staff_client, shop, body):
    op = staff_client("merchant_operator", merchant=shop.merchant)
    r = op.post("/internal/me/developer-tools", body, content_type="application/json")
    assert r.status_code == 400 and r.json()["error"]["param"] == "on"
    assert StaffAccount.objects.get(pk=op.account.pk).developer_tools is None


@pytest.mark.parametrize("role", ["fraud_analyst", "administrator"])
def test_analysts_and_administrators_always_see_the_full_menu(staff_client, role):
    client = staff_client(role)
    assert client.get("/internal/me").json()["developer_tools"] is None
    assert turn(client, False).status_code == 403
