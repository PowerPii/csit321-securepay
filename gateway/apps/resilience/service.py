"""v2 self-healing: the gateway's network watchdog (docs/v2/SELF-HEALING.md).

Every NETWORK_HEALTH_SECONDS the worker asks the acquirer for an echo test through the
network (GET /sim/network/health, signed; NETWORK-CONTRACT.md section 14). The test itself
helps the network heal: each node delivers what it holds for the next one on the way.

From the answers the watchdog keeps one incident per outage of a node:

* `open` when the node stops answering (the acquirer: the simulator itself does not answer);
* `recovering` when it answers again but something is still owed: messages held for it
  (by the switch for the issuer, by the acquirer for the switch), or, for the acquirer,
  payments whose answer was lost and that reconciliation is still settling;
* `resolved` when nothing is owed any more.

It changes no payment. What happened to payments during an incident (stand-in approvals,
held follow-ups, declines) is read from the simulator's signed replies already kept as
evidence on each operation.
"""
import json
import logging
import re
import time
from datetime import timedelta

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.models import record as audit
from apps.common.timefmt import rfc3339
from apps.events import signing
from apps.payments import processor
from apps.payments.models import Operation
from apps.resilience.models import NetworkCheck, NetworkIncident

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 8.0  # two hops of 3 s at most, and back
NODES = ("acquirer", "switch", "issuer")
STATES = ("up", "down", "unknown")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_last_check = 0.0


# --- the echo test --------------------------------------------------------------------------

def _count(value) -> int | None:
    return value if isinstance(value, int) and 0 <= value < 10**9 else None


def _clean(data) -> dict | None:
    """Only the known fields of the acquirer's answer, checked; None if it is not one."""
    if not isinstance(data, dict) or data.get("object") != "network_health":
        return None
    nodes = data.get("nodes")
    if not isinstance(nodes, dict):
        return None
    out = {}
    for name in NODES:
        node = nodes.get(name)
        if not isinstance(node, dict) or node.get("status") not in STATES:
            return None
        out[name] = {"status": node["status"]}
        if name != "issuer":
            out[name]["held"] = _count(node.get("held"))
            out[name]["oldest_held_seconds"] = _count(node.get("oldest_held_seconds"))
    return {"nodes": out,
            "stand_in_approvals_last_hour": _count(data.get("stand_in_approvals_last_hour"))
            or 0}


def fetch() -> dict | None:
    """The acquirer's signed echo-test answer, cleaned; None if it did not answer."""
    try:
        response = processor._client().request("GET", "/sim/network/health",
                                                timeout=TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        logger.warning("Network health check failed: %s", type(exc).__name__)
        return None
    signature = response.headers.get(processor.SIGNATURE_HEADER, "")
    tolerance = settings.GATEWAY_RULES["SIMULATOR_SIGNATURE_TOLERANCE_SECONDS"]
    if response.status_code != 200 or not signature or not signing.verify(
            response.content, signature, settings.SIMULATOR_SIGNING_SECRET, tolerance):
        logger.warning("Network health check: no usable answer (http_%s)",
                       response.status_code)
        return None
    try:
        return _clean(json.loads(response.content))
    except ValueError:
        return None


# --- incidents ------------------------------------------------------------------------------

def _owed(node: str, report: dict | None, incident: NetworkIncident) -> int | None:
    """What is still owed to `node` after an outage; None if the answer does not say."""
    if node == "acquirer":
        return Operation.objects.filter(status__in=Operation.OPEN_STATUSES,
                                        created_at__gte=incident.started_at
                                        - timedelta(minutes=1)).count()
    if report is None:
        return None
    upstream = "switch" if node == "issuer" else "acquirer"  # who holds messages for it
    return report["nodes"][upstream].get("held")


def _track(node: str, status: str, report: dict | None, now) -> None:
    incident = (NetworkIncident.objects.select_for_update()
                .filter(node=node).exclude(status=NetworkIncident.Status.RESOLVED).first())
    if status == "unknown":
        return
    if status == "down":
        if incident is None:
            incident = NetworkIncident.objects.create(node=node, started_at=now)
            audit("network.incident_opened", actor_type="system", actor_id="watchdog",
                  target_type="network_incident", target_id=incident.public_id,
                  details={"node": node})
            logger.warning("Network incident %s: %s is down", incident.public_id, node)
        elif incident.status == NetworkIncident.Status.RECOVERING:
            incident.status, incident.recovered_at = NetworkIncident.Status.OPEN, None
        held = _owed(node, report, incident)
        incident.peak_held = max(incident.peak_held, held or 0)
        incident.save()
        return
    if incident is None:
        return
    if incident.status == NetworkIncident.Status.OPEN:
        incident.status, incident.recovered_at = NetworkIncident.Status.RECOVERING, now
        audit("network.node_recovered", actor_type="system", actor_id="watchdog",
              target_type="network_incident", target_id=incident.public_id,
              details={"node": node})
    held = _owed(node, report, incident)
    if held is not None:
        incident.peak_held = max(incident.peak_held, held)
    if held == 0:
        incident.status, incident.resolved_at = NetworkIncident.Status.RESOLVED, now
        audit("network.incident_resolved", actor_type="system", actor_id="watchdog",
              target_type="network_incident", target_id=incident.public_id,
              details={"node": node, "seconds": int((now - incident.started_at)
                                                     .total_seconds())})
        logger.warning("Network incident %s resolved: %s healed", incident.public_id, node)
    incident.save()


def check() -> dict | None:
    """One echo test: record it and move the incidents on. Returns the cleaned answer."""
    report = fetch()
    now = timezone.now()
    if report is None:
        states = {"acquirer": "down", "switch": "unknown", "issuer": "unknown"}
    else:
        states = {name: report["nodes"][name]["status"] for name in NODES}
    with transaction.atomic():
        NetworkCheck.objects.update_or_create(
            name="network", defaults={"checked_at": now, "reachable": report is not None,
                                      "report": report or {}})
        for name in NODES:
            _track(name, states[name], report, now)
    return report


def run_due() -> None:
    """The worker's job, at most every NETWORK_HEALTH_SECONDS."""
    global _last_check
    now = time.monotonic()
    if now - _last_check < settings.GATEWAY_RULES["NETWORK_HEALTH_SECONDS"]:
        return
    _last_check = now
    check()


# --- what the dashboard shows ---------------------------------------------------------------

def _says(key: str, value: str) -> Q:
    """Evidence (a signed JSON reply) that has "key": value, compact or not."""
    return (Q(evidence_body__contains=f'"{key}":{value}')
            | Q(evidence_body__contains=f'"{key}": {value}'))


def _in_window(incident: NetworkIncident):
    end = incident.recovered_at or timezone.now()
    return Operation.objects.filter(created_at__gte=incident.started_at, created_at__lte=end)


def incident_dict(incident: NetworkIncident) -> dict:
    ops = _in_window(incident)
    end = incident.resolved_at or timezone.now()
    down_end = incident.recovered_at or timezone.now()
    return {
        "id": incident.public_id,
        "object": "network_incident",
        "node": incident.node,
        "status": incident.status,
        "started_at": rfc3339(incident.started_at),
        "recovered_at": rfc3339(incident.recovered_at) if incident.recovered_at else None,
        "resolved_at": rfc3339(incident.resolved_at) if incident.resolved_at else None,
        "down_seconds": int((down_end - incident.started_at).total_seconds()),
        "healed_in_seconds": (int((end - incident.started_at).total_seconds())
                              if incident.resolved_at else None),
        "peak_held": incident.peak_held,
        # From the simulator's signed replies kept as evidence on each operation.
        "stand_in_approvals": ops.filter(_says("stand_in", "true"),
                                         type=Operation.Type.AUTHORISE).count(),
        "held_follow_ups": ops.exclude(type=Operation.Type.AUTHORISE)
        .filter(_says("stored", "true")).count(),
        "declined_unavailable": ops.filter(_says("decline_reason", '"issuer_unavailable"'),
                                           status=Operation.Status.FAILED).count(),
        "payments_still_open": (ops.filter(status__in=Operation.OPEN_STATUSES).count()
                                if incident.node == "acquirer" else 0),
    }


def overview(limit: int = 20) -> dict:
    row = NetworkCheck.objects.filter(name="network").first()
    report = row.report if row and row.reachable else {}
    nodes = report.get("nodes") or {
        "acquirer": {"status": "down" if row else "unknown", "held": None,
                     "oldest_held_seconds": None},
        "switch": {"status": "unknown", "held": None, "oldest_held_seconds": None},
        "issuer": {"status": "unknown"}}
    return {
        "object": "network_overview",
        "checked_at": rfc3339(row.checked_at) if row and row.checked_at else None,
        "check_every_seconds": settings.GATEWAY_RULES["NETWORK_HEALTH_SECONDS"],
        "nodes": nodes,
        "stand_in_approvals_last_hour": report.get("stand_in_approvals_last_hour", 0),
        "incidents": [incident_dict(i) for i in NetworkIncident.objects.all()[:limit]],
    }
