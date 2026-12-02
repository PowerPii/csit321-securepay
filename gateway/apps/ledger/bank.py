"""SecurePay Bank's account API, behind the simulator's /sim/bank (docs/v2/BANK.md).

Uses the gateway's one simulator client and key; only a signed reply is believed. Anything
else is BankUnavailable: the payout stays pending and the worker tries again.
"""
import json
import logging

import httpx
from django.conf import settings

from apps.events import signing
from apps.payments import processor

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 5.0


class BankUnavailable(Exception):
    pass


def _call(method: str, path: str, **kwargs) -> dict:
    try:
        response = processor._client().request(method, path, timeout=TIMEOUT_SECONDS, **kwargs)
    except httpx.HTTPError as exc:
        logger.warning("Bank call failed: %s", type(exc).__name__)
        raise BankUnavailable from None
    signature = response.headers.get(processor.SIGNATURE_HEADER, "")
    tolerance = settings.GATEWAY_RULES["SIMULATOR_SIGNATURE_TOLERANCE_SECONDS"]
    if response.status_code not in (200, 201) or not signature or not signing.verify(
            response.content, signature, settings.SIMULATOR_SIGNING_SECRET, tolerance):
        logger.warning("Bank gave no usable answer: http_%s", response.status_code)
        raise BankUnavailable
    try:
        data = json.loads(response.content)
    except ValueError:
        raise BankUnavailable from None
    if not isinstance(data, dict):
        raise BankUnavailable
    return data


def transfer(payout) -> dict:
    data = _call("POST", "/sim/bank/transfers", json={
        "transfer_id": payout.public_id, "merchant_id": payout.merchant.public_id,
        "merchant_name": payout.merchant.name[:120], "amount": payout.amount,
        "currency": payout.currency, "livemode": payout.livemode})
    if data.get("transfer_id") != payout.public_id or not isinstance(data.get("reference"), str):
        raise BankUnavailable
    return data


def account(merchant) -> dict:
    data = _call("GET", f"/sim/bank/accounts/{merchant.public_id}")
    if data.get("merchant_id") != merchant.public_id:
        raise BankUnavailable
    return data
