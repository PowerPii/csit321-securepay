"""v2 automatic payouts: the worker pays each seller's balance out once a day."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.common.errors import ApiError
from apps.ledger import auto_payouts, checks, fees, payouts, posting
from apps.ledger.models import LedgerAccount, Payout
from apps.merchants.models import ApiKey, Merchant
from apps.refunds.tests import captured_payment, refund
from conftest import MerchantClient

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

SGT = ZoneInfo("Asia/Singapore")
SPLIT = fees.split(4590)  # the default test payment: fee 163, reserve 459, net 3968


def sgt(hour, day=None, minute=0):
    """A time today (or on `day`) in Singapore, as an aware datetime."""
    day = day or timezone.now().astimezone(SGT).date()
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=SGT)


def available(merchant, livemode=False):
    return posting.merchant_balances(merchant, livemode=livemode)["available"]


def test_nothing_is_paid_before_the_payout_hour(shop, fake_sim, settings):
    captured_payment(shop)
    hour = settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]
    assert auto_payouts.due_day(sgt(hour - 1, minute=59)) is None
    assert auto_payouts.pay_due(now=sgt(hour - 1, minute=59)) == 0
    assert not Payout.objects.exists()
    assert available(shop.merchant) == SPLIT.net


def test_the_whole_available_balance_goes_out_once_a_day(shop, fake_sim, settings,
                                                        django_capture_on_commit_callbacks):
    captured_payment(shop)
    captured_payment(shop)
    run_at = sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"], minute=5)
    with django_capture_on_commit_callbacks(execute=True):
        assert auto_payouts.pay_due(now=run_at) == 1
    payout = Payout.objects.get()
    assert payout.automatic and payout.scheduled_for == run_at.date()
    assert payout.amount == 2 * SPLIT.net and payout.requested_by == "auto_payout"
    assert payout.status == "paid" and payout.bank_reference.startswith("SPB")
    assert available(shop.merchant) == 0
    # The reserve is not touched: it is not available yet.
    assert posting.merchant_balances(shop.merchant)["reserve"] == 2 * SPLIT.reserve
    assert AuditEvent.objects.filter(action="payout.requested", actor_id="auto_payout",
                                     details__automatic=True,
                                     details__scheduled_for=run_at.date().isoformat()).exists()
    assert checks.problems() == []

    # More money later the same day waits for tomorrow's run.
    captured_payment(shop)
    assert auto_payouts.pay_due(now=run_at + timedelta(hours=3)) == 0
    assert Payout.objects.count() == 1
    assert auto_payouts.pay_due(now=run_at + timedelta(days=1)) == 1
    assert Payout.objects.filter(scheduled_for=run_at.date() + timedelta(days=1),
                                 amount=SPLIT.net).exists()


def test_the_database_allows_one_automatic_payout_per_day(shop, fake_sim):
    captured_payment(shop)
    day = timezone.now().astimezone(SGT).date()
    payouts.create(shop.merchant, 1000, actor_type="system", actor_id="auto_payout",
                   scheduled_for=day)
    with pytest.raises(IntegrityError), transaction.atomic():
        payouts.create(shop.merchant, 1000, actor_type="system", actor_id="auto_payout",
                       scheduled_for=day)
    # A payout someone asks for is never limited by it.
    payouts.create(shop.merchant, 1000, actor_type="staff", actor_id="stf_x")
    payouts.create(shop.merchant, 1000, actor_type="staff", actor_id="stf_x")
    assert Payout.objects.count() == 3


def test_an_early_payout_leaves_the_rest_for_the_automatic_one(shop, fake_sim, settings):
    captured_payment(shop)
    early = payouts.create(shop.merchant, 1000, actor_type="staff", actor_id="stf_x")
    assert not early.automatic
    auto_payouts.pay_due(now=sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]))
    assert Payout.objects.get(scheduled_for__isnull=False).amount == SPLIT.net - 1000
    assert available(shop.merchant) == 0


def test_below_the_minimum_nothing_is_paid_and_the_next_check_tries_again(shop, fake_sim,
                                                                         settings):
    captured_payment(shop)
    payouts.create(shop.merchant, SPLIT.net - 50, actor_type="staff", actor_id="stf_x")
    run_at = sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"])
    assert auto_payouts.pay_due(now=run_at) == 0  # 50 cents is under S$1.00
    assert not Payout.objects.filter(scheduled_for__isnull=False).exists()
    # Not marked done for the day: once there is enough, the same day's run pays it.
    captured_payment(shop)
    assert auto_payouts.pay_due(now=run_at + timedelta(minutes=5)) == 1
    assert Payout.objects.get(scheduled_for=run_at.date()).amount == SPLIT.net + 50


def test_a_refund_after_the_payout_cannot_pay_out_twice(shop, fake_sim, settings):
    payment = captured_payment(shop)
    run_at = sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"])
    auto_payouts.pay_due(now=run_at)
    refund(shop, payment, 1000)
    assert available(shop.merchant) == -1000
    assert auto_payouts.pay_due(now=run_at + timedelta(days=1)) == 0
    assert Payout.objects.count() == 1


def test_stopped_merchants_are_not_paid_and_others_are(shop, other_shop, fake_sim, settings):
    captured_payment(shop)
    captured_payment(other_shop)
    Merchant.objects.filter(pk=other_shop.merchant.pk).update(
        status=Merchant.Status.SUSPENDED)
    auto_payouts.pay_due(now=sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]))
    assert list(Payout.objects.values_list("merchant_id", flat=True)) == [shop.merchant.pk]
    assert available(other_shop.merchant) == SPLIT.net


def test_live_money_goes_out_only_for_an_active_merchant(shop, fake_sim, settings):
    api_key, plaintext = ApiKey.issue(shop.merchant, livemode=True)
    live = MerchantClient(shop.merchant, api_key, plaintext, shop.secret)
    captured_payment(shop)
    captured_payment(live)
    # A merchant waiting for approval (instant test-mode sign-up) still gets its test money.
    Merchant.objects.filter(pk=shop.merchant.pk).update(status=Merchant.Status.PENDING)
    run_at = sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"])
    assert auto_payouts.pay_due(now=run_at) == 1
    assert Payout.objects.get().livemode is False
    assert available(shop.merchant, livemode=True) == SPLIT.net

    Merchant.objects.filter(pk=shop.merchant.pk).update(status=Merchant.Status.ACTIVE)
    assert auto_payouts.pay_due(now=run_at + timedelta(minutes=5)) == 1
    live_payout = Payout.objects.get(livemode=True)
    assert live_payout.amount == SPLIT.net and live_payout.automatic
    assert checks.problems() == []


def test_a_seller_tier_with_a_wait_holds_back_its_newest_money(shop, fake_sim, settings,
                                                              monkeypatch):
    settings.GATEWAY_RULES = {**settings.GATEWAY_RULES,
                              "PAYOUT_WAIT_DAYS": {"business": 0, "personal": 3}}
    captured_payment(shop)
    assert payouts.seller_tier(shop.merchant) == "business"
    assert payouts.wait_days(shop.merchant) == 0

    monkeypatch.setattr(Merchant, "seller_tier", "personal", raising=False)
    shop.merchant.refresh_from_db()
    assert payouts.wait_days(shop.merchant) == 3
    acc = posting.account(LedgerAccount.Kind.MERCHANT_AVAILABLE, shop.merchant)
    assert payouts.held_for_wait(acc, shop.merchant) == SPLIT.net
    assert payouts.payable(acc, shop.merchant) == 0

    # Nothing goes out automatically, and an early payout is refused in plain words.
    run_at = sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"])
    assert auto_payouts.pay_due(now=run_at) == 0
    with pytest.raises(ApiError, match="Only S\\$0.00 can be paid out now") as err:
        payouts.create(shop.merchant, 1000, actor_type="staff", actor_id="stf_x")
    assert err.value.code == "insufficient_balance"

    # Once the wait has passed, the money goes out.
    assert auto_payouts.pay_due(now=run_at + timedelta(days=4)) == 1
    assert Payout.objects.get().amount == SPLIT.net


def test_next_run_is_today_before_the_hour_and_tomorrow_after(settings):
    hour = settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]
    before = sgt(hour - 1)
    assert auto_payouts.next_run(before) == sgt(hour)
    after = sgt(hour, minute=1)
    assert auto_payouts.next_run(after) == sgt(hour, day=after.date() + timedelta(days=1))


def test_the_worker_runs_automatic_payouts():
    from apps.events.management.commands import run_worker

    jobs = run_worker.JOBS
    assert run_worker.pay_out_automatically in jobs
    # Before the retry job, so a payout the bank misses is retried in the same pass.
    assert jobs.index(run_worker.pay_out_automatically) < jobs.index(
        run_worker.send_pending_payouts)


def test_the_command_pays_today_even_before_the_hour(shop, fake_sim, capsys):
    captured_payment(shop)
    call_command("auto_payouts", "--any-hour")
    assert "1 automatic payout(s) made" in capsys.readouterr().out
    assert Payout.objects.get().scheduled_for == timezone.now().astimezone(SGT).date()
    call_command("auto_payouts", "--any-hour")  # safe to run again
    assert Payout.objects.count() == 1


def test_staff_payout_list_marks_automatic_payouts(shop, other_shop, fake_sim, staff_client,
                                                  settings):
    from apps.accounts.models import Role

    captured_payment(shop)
    payouts.create(shop.merchant, 1000, actor_type="staff", actor_id="stf_x")
    auto_payouts.pay_due(now=sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]))
    client = staff_client(Role.MERCHANT_OPERATOR, merchant=shop.merchant)
    rows = client.get("/internal/payouts").json()["data"]
    assert sorted(r["automatic"] for r in rows) == [False, True]
    balance = client.get("/internal/balance").json()
    assert balance["auto_payout"]["hour_sgt"] == settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"]
    assert balance["auto_payout"]["next_run_at"]
    assert balance["auto_payout"]["wait_days"] == 0
    # Another merchant's operator sees none of them.
    other = staff_client(Role.MERCHANT_OPERATOR, merchant=other_shop.merchant)
    assert other.get("/internal/payouts").json()["data"] == []


def test_merchants_with_no_account_do_not_hold_up_the_rest(make_merchant, fake_sim, settings):
    # Review, 23 Dec 2026: accounts that can never be paid (no Kopi Bank account yet) used to
    # take the whole batch on every run, so the merchants after them were never paid.
    for i in range(4):
        waiting = make_merchant(name=f"No Account {i}", payout_account=False)
        captured_payment(waiting)
    paid_shop = make_merchant(name="Has Account")
    captured_payment(paid_shop)
    run_at = sgt(settings.GATEWAY_RULES["AUTO_PAYOUT_HOUR_SGT"])
    assert auto_payouts.pay_due(now=run_at, limit=2) == 1
    assert list(Payout.objects.values_list("merchant_id", flat=True)) == [paid_shop.merchant.pk]


def test_a_double_tap_on_pay_out_pays_out_once(shop, fake_sim, staff_client):
    captured_payment(shop)
    operator = staff_client("merchant_operator", merchant=shop.merchant)

    def send(key="dash-payout-0001"):
        return operator.post("/internal/payouts", {"amount": 1000},
                             content_type="application/json", headers={"Idempotency-Key": key})

    first, second = send(), send()
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert Payout.objects.count() == 1
    assert send("dash-payout-0002").status_code == 201
    assert Payout.objects.count() == 2
