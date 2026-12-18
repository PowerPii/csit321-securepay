"""Kopi Bank's API for SecurePay, behind the simulator's /sim/bank (docs/v2/BANK.md).

* `verify()`: before SecurePay pays anyone out, the bank confirms that the seller's account
  exists, is the right type (personal or business), and is in the name (and, for a business,
  under the UEN) the seller gave. The bank answers yes or no; it never tells us the name.
* `transfer()`: pays a payout into that account.

Uses the gateway's one simulator client and key; only a signed reply is believed. Anything
else is BankUnavailable: a payout stays pending and the worker tries again.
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


def transfer(payout, account_number: str) -> dict:
    data = _call("POST", "/sim/bank/transfers", json={
        "transfer_id": payout.public_id, "merchant_id": payout.merchant.public_id,
        "merchant_name": payout.merchant.name[:120], "account_number": account_number,
        "amount": payout.amount, "currency": payout.currency, "livemode": payout.livemode})
    if data.get("transfer_id") != payout.public_id or not isinstance(data.get("reference"), str):
        raise BankUnavailable
    return data


def verify(account_number: str, name: str, registration_number: str = "") -> dict:
    body = {"account_number": account_number, "name": name[:120]}
    if registration_number:
        body["registration_number"] = registration_number
    data = _call("POST", "/sim/bank/accounts/verify", json=body)
    if data.get("object") != "account_verification" or not isinstance(data.get("found"), bool):
        raise BankUnavailable
    return data
