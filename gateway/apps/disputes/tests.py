"""v2 chargebacks, the gateway's side: the feed, the books, webhooks and the merchant's answer."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.disputes import service
from apps.disputes.models import Dispute, DisputeFeed
from apps.events.models import OutboxEvent
from apps.internal.tests import admin, analyst, operator  # noqa: F401
from apps.ledger import checks, fees, posting
from apps.ledger.models import JournalEntry, LedgerAccount
from apps.refunds.tests import captured_payment, refund

pytestmark = pytest.mark.django_db(databases=["default", "vault"])

SPLIT = fees.split(4590)
FEE = 1500
EVIDENCE = "Delivered on 3 Dec by courier, signed for by A. Tan (tracking SG123456)."


def lines(kind):
    entry = JournalEntry.objects.get(kind=kind)
    return sorted((line.account.kind, line.memo, line.amount) for line in entry.lines.all())


@pytest.fixture
def charged_back(shop, fake_sim):
    payment = captured_payment(shop)
    fake_sim.chargeback(payment)
    assert service.sync() == 1
    return Dispute.objects.get()


def test_a_chargeback_takes_the_money_and_the_fee(shop, fake_sim, charged_back, event_schema):
    d = charged_back
    assert (d.status, d.amount, d.fee, d.reason) == ("needs_response", 4590, FEE,
                                                     "product_not_received")
    assert d.respond_by > timezone.now() + timedelta(days=6)
    assert lines("dispute") == sorted([
        ("merchant_available", "dispute", 4590), ("network_clearing", "dispute", -4590),
        ("merchant_available", "dispute_fee", FEE), ("fee_revenue", "dispute_fee", -FEE)])
    assert posting.merchant_balances(shop.merchant)["available"] == SPLIT.net - 4590 - FEE
    event = OutboxEvent.objects.get(type="dispute.created")
    assert event.payload["data"]["object"]["id"] == d.public_id
    assert event.payload["data"]["object"]["status"] == "needs_response"
    event_schema(event.payload)
    assert checks.problems() == []
    assert DisputeFeed.objects.get().last_sequence == 1
    assert AuditEvent.objects.filter(action="dispute.created", target_id=d.public_id).exists()


def test_reading_the_feed_again_changes_nothing(shop, fake_sim, charged_back):
    DisputeFeed.objects.update(last_sequence=0)  # as if the cursor was lost
    service.sync()
    assert Dispute.objects.count() == 1 and JournalEntry.objects.filter(kind="dispute").count() == 1
    assert OutboxEvent.objects.filter(type="dispute.created").count() == 1


def test_a_disputed_payment_cannot_be_refunded(shop, fake_sim, charged_back):
    r = refund(shop, charged_back.payment, 1000)
    assert r.status_code == 409 and r.json()["error"]["code"] == "payment_disputed"
    r = shop.get(f"/v1/payments/{charged_back.payment.public_id}")
    assert r.json()["refundable_amount"] == 0


def test_the_merchant_accepts(shop, fake_sim, charged_back, operator):  # noqa: F811
    r = operator.post(f"/internal/disputes/{charged_back.public_id}/accept",
                      content_type="application/json")
    assert r.status_code == 200, r.content
    assert r.json()["status"] == "lost" and r.json()["closed_at"]
    d = Dispute.objects.get()
    assert d.responded_by == operator.account.public_id
    assert not JournalEntry.objects.filter(kind="dispute_won").exists()
    assert OutboxEvent.objects.filter(type="dispute.closed").count() == 1
    service.sync()  # the feed's own copy of the change does nothing more
    assert OutboxEvent.objects.filter(type="dispute.closed").count() == 1
    assert AuditEvent.objects.filter(action="dispute.accepted").exists()
    again = operator.post(f"/internal/disputes/{d.public_id}/accept")
    assert again.status_code == 409 and again.json()["error"]["code"] == "dispute_not_open"


def test_the_merchant_challenges_and_wins(shop, fake_sim, charged_back, operator,  # noqa: F811
                                         event_schema):
    r = operator.post(f"/internal/disputes/{charged_back.public_id}/challenge",
                      {"evidence": EVIDENCE}, content_type="application/json")
    assert r.status_code == 200, r.content
    assert (r.json()["status"], r.json()["evidence"]) == ("under_review", EVIDENCE)
    assert OutboxEvent.objects.filter(type="dispute.updated").count() == 1

    current = dict(fake_sim.latest_dispute(charged_back.public_id))
    current.update(status="won", closed_at="2026-12-03T09:00:00Z")
    fake_sim.dispute_event("dispute.closed", current)  # the cardholder sided with the shop
    service.sync()
    d = Dispute.objects.get()
    assert d.status == "won" and d.closed_at
    assert lines("dispute_won") == sorted([("network_clearing", "dispute_won", 4590),
                                           ("merchant_available", "dispute_won", -4590)])
    assert posting.merchant_balances(shop.merchant)["available"] == SPLIT.net - FEE
    closed = OutboxEvent.objects.get(type="dispute.closed").payload
    assert closed["data"]["object"]["status"] == "won"
    event_schema(closed)
    event_schema(OutboxEvent.objects.get(type="dispute.updated").payload)
    assert checks.problems() == []
    clearing = LedgerAccount.objects.get(kind="network_clearing").balance()
    assert clearing == SPLIT.gross


@pytest.mark.parametrize("body", [{}, {"evidence": "too short"}, {"evidence": "x" * 1001}])
def test_a_challenge_needs_evidence(shop, fake_sim, charged_back, operator, body):  # noqa: F811
    r = operator.post(f"/internal/disputes/{charged_back.public_id}/challenge", body,
                      content_type="application/json")
    assert r.status_code == 400 and r.json()["error"]["param"] == "evidence"
    assert Dispute.objects.get().status == "needs_response"


def test_who_sees_and_answers_disputes(shop, other_shop, fake_sim, charged_back, operator,  # noqa: F811
                                       admin, analyst, staff_client):  # noqa: F811
    listed = operator.get("/internal/disputes?mode=test").json()
    assert [row["id"] for row in listed["data"]] == [charged_back.public_id]
    assert listed["needs_response"] == 1
    assert operator.get("/internal/disputes?status=open").json()["count"] == 1
    assert operator.get("/internal/disputes?status=won").json()["count"] == 0
    assert admin.get("/internal/disputes").json()["count"] == 1
    assert admin.post(f"/internal/disputes/{charged_back.public_id}/accept").status_code == 403
    assert analyst.get("/internal/disputes").status_code == 403
    stranger = staff_client("merchant_operator", merchant=other_shop.merchant)
    assert stranger.get("/internal/disputes").json()["count"] == 0
    assert stranger.post(f"/internal/disputes/{charged_back.public_id}/accept"
                         ).status_code == 404
    detail = operator.get(f"/internal/payments/{charged_back.payment.public_id}").json()
    assert [d["id"] for d in detail["disputes"]] == [charged_back.public_id]
    assert detail["actions"]["refund"] is False


def test_nothing_changes_when_the_network_does_not_answer(shop, fake_sim, charged_back,
                                                          operator):  # noqa: F811
    fake_sim.disputes_mode = "hang"
    r = operator.post(f"/internal/disputes/{charged_back.public_id}/accept")
    assert r.status_code == 503 and r.json()["error"]["code"] == "acquirer_unavailable"
    assert Dispute.objects.get().status == "needs_response"
    assert service.sync() == 0  # the feed waits for the next pass


def test_an_unanswered_dispute_is_accepted_after_the_deadline(shop, fake_sim, charged_back):
    assert service.accept_overdue() == 0
    assert service.accept_overdue(now=timezone.now() + timedelta(days=8)) == 1
    d = Dispute.objects.get()
    assert (d.status, d.responded_by) == ("lost", "system")


def test_a_dispute_for_a_payment_we_do_not_have_is_skipped(shop, fake_sim):
    payment = captured_payment(shop)
    fake_sim.chargeback(payment, payment_id="pay_" + "Z" * 24)
    assert service.sync() == 1
    assert not Dispute.objects.exists()
    assert DisputeFeed.objects.get().last_sequence == 1


def test_an_unsigned_feed_is_not_believed(shop, fake_sim):
    fake_sim.chargeback(captured_payment(shop))
    fake_sim.mode = "unsigned"
    assert service.sync() == 0 and not Dispute.objects.exists()


def test_the_worker_reads_the_feed():
    from apps.events.management.commands import run_worker

    assert run_worker.sync_disputes in run_worker.JOBS
