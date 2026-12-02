"""The acquirer's dispute API, behind the simulator's /sim/disputes (docs/v2/CHARGEBACKS.md).

Uses the gateway's one simulator client and key. Only a signed reply is believed; anything
else is AcquirerUnavailable, and nothing changes here.
"""
import json
import logging

import httpx
from django.conf import settings

from apps.events import signing
from apps.payments import processor

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 8.0  # a respond call crosses the network to the bank and back


class AcquirerUnavailable(Exception):
    pass


def _call(method: str, path: str, ok=(200,), **kwargs) -> tuple[int, dict]:
    try:
        response = processor._client().request(method, path, timeout=TIMEOUT_SECONDS, **kwargs)
    except httpx.HTTPError as exc:
        logger.warning("Dispute call failed: %s", type(exc).__name__)
        raise AcquirerUnavailable from None
    signature = response.headers.get(processor.SIGNATURE_HEADER, "")
    tolerance = settings.GATEWAY_RULES["SIMULATOR_SIGNATURE_TOLERANCE_SECONDS"]
    if response.status_code not in ok or not signature or not signing.verify(
            response.content, signature, settings.SIMULATOR_SIGNING_SECRET, tolerance):
        logger.warning("Acquirer gave no usable dispute answer: http_%s", response.status_code)
        raise AcquirerUnavailable
    try:
        data = json.loads(response.content)
    except ValueError:
        raise AcquirerUnavailable from None
    if not isinstance(data, dict):
        raise AcquirerUnavailable
    return response.status_code, data


def events(after: int, limit: int = 100) -> dict:
    _, data = _call("GET", "/sim/disputes/events", params={"after": after, "limit": limit})
    if not isinstance(data.get("data"), list):
        raise AcquirerUnavailable
    return data


def respond(dispute_id: str, action: str, evidence: str = "") -> dict:
    """The dispute after the answer. A signed 409 (already answered) also carries it."""
    body = {"action": action, **({"evidence": evidence} if evidence else {})}
    status, data = _call("POST", f"/sim/disputes/{dispute_id}/respond", ok=(200, 409),
                         json=body)
    snapshot = data.get("dispute") if status == 409 else data
    if not isinstance(snapshot, dict) or snapshot.get("dispute_id") != dispute_id:
        raise AcquirerUnavailable
    return snapshot
