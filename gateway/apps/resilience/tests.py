"""v2 self-healing: the network watchdog and its incidents (docs/v2/SELF-HEALING.md)."""
import json
from datetime import timedelta

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.checkout.tests import make_payment, pay  # noqa: F401 (fixture)
from apps.payments.models import Operation, Payment
from apps.resilience import service
from apps.resilience.models import NetworkCheck, NetworkIncident

pytestmark = pytest.mark.django_db(databases=["default", "vault"])


def incident(node):
    return NetworkIncident.objects.filter(node=node).first()


def test_an_issuer_outage_opens_recovers_and_resolves_by_itself(fake_sim):
    service.check()
    assert not NetworkIncident.objects.exists()
    assert NetworkCheck.objects.get().reachable

    fake_sim.health["issuer"] = "down"
    fake_sim.held["switch"] = 3  # stand-in advices and captures held for the bank
    service.check()
    inc = incident("issuer")
    assert inc.status == "open" and inc.peak_held == 3
    assert AuditEvent.objects.filter(action="network.incident_opened",
                                     target_id=inc.public_id).exists()

    fake_sim.health["issuer"] = "up"  # the bank is back, the switch is still delivering
    fake_sim.held["switch"] = 1
    service.check()
    inc.refresh_from_db()
    assert inc.status == "recovering" and inc.recovered_at is not None

    fake_sim.held["switch"] = 0  # everything delivered
    service.check()
    inc.refresh_from_db()
    assert inc.status == "resolved" and inc.resolved_at is not None
    data = service.incident_dict(inc)
    assert data["healed_in_seconds"] is not None and data["peak_held"] == 3
    assert [e.action for e in AuditEvent.objects.filter(target_id=inc.public_id)
            .order_by("id")] == ["network.incident_opened", "network.node_recovered",
                                 "network.incident_resolved"]


def test_a_flapping_node_reopens_the_same_incident(fake_sim):
    fake_sim.health["switch"] = "down"
    service.check()
    fake_sim.health["switch"] = "up"
    fake_sim.held["acquirer"] = 2
    service.check()
    fake_sim.health["switch"] = "down"
    service.check()
    assert NetworkIncident.objects.count() == 1
    assert incident("switch").status == "open"
    # The issuer behind a down switch is unknown, not down: no incident for it.
    assert incident("issuer") is None


def test_a_silent_simulator_is_an_acquirer_incident_until_reconciliation_is_done(
        fake_sim, make_payment):  # noqa: F811
    fake_sim.health["acquirer"] = "down"
    service.check()
    inc = incident("acquirer")
    assert inc.status == "open" and not NetworkCheck.objects.get().reachable
    overview = service.overview()
    assert overview["nodes"]["acquirer"]["status"] == "down"

    # A payment whose answer was lost in the outage is still open...
    payment = make_payment()
    pay(APIClient(), payment, "4000000000000119")  # the reply never comes
    assert Operation.objects.get(payment=payment).status == "unresolved"
    fake_sim.health["acquirer"] = "up"
    service.check()
    inc.refresh_from_db()
    assert inc.status == "recovering"
    assert service.incident_dict(inc)["payments_still_open"] == 1

    # ...until reconciliation settles it with the same operation ID.
    Operation.objects.filter(payment=payment).update(status="succeeded")
    service.check()
    inc.refresh_from_db()
    assert inc.status == "resolved"


def test_an_incident_counts_stand_ins_holds_and_declines_from_the_evidence(
        fake_sim, make_payment):  # noqa: F811
    fake_sim.health["issuer"] = "down"
    service.check()
    inc = incident("issuer")
    payment = make_payment()
    pay(APIClient(), payment)
    op = Operation.objects.get(payment=payment)
    evidence = json.loads(op.evidence_body)
    evidence["network"] = {"stand_in": True}
    op.evidence_body = json.dumps(evidence, separators=(",", ":"))  # as the simulator signs
    op.save()
    Operation.objects.create(payment=payment, type="capture", status="succeeded", amount=4590,
                             evidence_body='{"network": {"stored": true}}')
    declined, earlier = make_payment(), make_payment()
    Operation.objects.create(payment=declined, type="authorise", status="failed", amount=100,
                             evidence_body='{"decline_reason":"issuer_unavailable"}')
    before = Operation.objects.create(payment=earlier, type="authorise", status="failed",
                                      amount=100,
                                      evidence_body='{"decline_reason":"issuer_unavailable"}')
    Operation.objects.filter(pk=before.pk).update(
        created_at=inc.started_at - timedelta(minutes=5))  # before the outage: not counted
    data = service.incident_dict(inc)
    assert (data["stand_in_approvals"], data["held_follow_ups"],
            data["declined_unavailable"]) == (1, 1, 1)


def test_the_watchdog_runs_at_most_every_few_seconds(fake_sim, settings, monkeypatch):
    monkeypatch.setattr(service, "_last_check", 0.0)
    service.run_due()
    service.run_due()
    calls = [p for _m, p, _b in fake_sim.requests if p == "/sim/network/health"]
    assert len(calls) == 1


def test_an_unsigned_answer_counts_as_no_answer(fake_sim):
    fake_sim.mode = "bad_signature"
    assert service.check() is None
    assert incident("acquirer").status == "open"


def test_only_administrators_see_the_network(fake_sim, staff_client, shop):
    fake_sim.health["issuer"] = "down"
    service.check()
    admin = staff_client("administrator")
    data = admin.get("/internal/network").json()
    assert data["nodes"]["issuer"]["status"] == "down"
    assert data["incidents"][0]["node"] == "issuer"
    assert data["check_every_seconds"] == 10
    for role in ("fraud_analyst",):
        assert staff_client(role).get("/internal/network").status_code == 403
    operator = staff_client("merchant_operator", merchant=shop.merchant)
    assert operator.get("/internal/network").status_code == 403


def test_payment_detail_shows_a_stand_in_approval(fake_sim, staff_client,
                                                  make_payment):  # noqa: F811
    payment = make_payment()
    pay(APIClient(), payment)
    op = Operation.objects.get(payment=payment)
    evidence = json.loads(op.evidence_body)
    evidence["network"] = {
        "stan": "123456", "rrn": "ABCDEFGHIJKL", "auth_code": "X1Y2Z3",
        "response_code": "00", "response_text": "Approved", "stand_in": True,
        "trace": [{"node": "acquirer", "mti_in": "0100", "mti_out": "0110",
                   "response_code": "00", "elapsed_ms": 4},
                  {"node": "switch", "mti_in": "0100", "mti_out": "0110",
                   "response_code": "00", "elapsed_ms": 2, "stand_in": True}]}
    op.evidence_body = json.dumps(evidence)
    op.save()
    admin = staff_client("administrator")
    detail = admin.get(f"/internal/payments/{Payment.objects.get().public_id}").json()
    network = detail["operations"][0]["network"]
    assert network["stand_in"] is True and network["stored"] is False
    assert network["trace"][1]["stand_in"] is True
