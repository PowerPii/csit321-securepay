"""SecurePay Bank's token service, behind the simulator's /sim/tokens (v2 network tokens).

The acquirer passes each call over the network as a 0300 (NETWORK-CONTRACT.md section 13).
Uses the gateway's one simulator client and key; only a reply signed with the simulator
secret is believed. Anything else is BankUnavailable (503 issuer_unavailable to the shopper).
A refusal by the bank is BankDeclined with its response code.
"""
import json
import logging
import re
from dataclasses import dataclass

import httpx
from django.conf import settings

from apps.events import signing
from apps.payments import processor

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 3.0
TOKEN_REF = re.compile(r"^ntk_[0-9A-Za-z]{24}$")
CRYPTOGRAM = re.compile(r"^[A-Za-z0-9+/]{28}$")


class BankUnavailable(Exception):
    pass


class BankDeclined(Exception):
    def __init__(self, response_code: str):
        super().__init__(response_code)
        self.response_code = response_code


@dataclass(frozen=True)
class TokenCard:
    """What an authorisation sends for a saved card: the token, never the card."""

    number: str
    expiry_month: int
    expiry_year: int
    cryptogram: str

    def __repr__(self):  # never print a token or cryptogram, even by accident
        return f"TokenCard(****{self.number[-4:]})"


def _call(path: str, body: dict) -> dict:
    try:
        response = processor._client().request("POST", path, json=body,
                                                timeout=TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        logger.warning("Token service call failed: %s", type(exc).__name__)
        raise BankUnavailable from None
    signature = response.headers.get(processor.SIGNATURE_HEADER, "")
    tolerance = settings.GATEWAY_RULES["SIMULATOR_SIGNATURE_TOLERANCE_SECONDS"]
    if response.status_code != 200 or not signature or not signing.verify(
            response.content, signature, settings.SIMULATOR_SIGNING_SECRET, tolerance):
        logger.warning("Token service gave no usable answer: http_%s", response.status_code)
        raise BankUnavailable
    try:
        data = json.loads(response.content)
    except ValueError:
        raise BankUnavailable from None
    if not isinstance(data, dict):
        raise BankUnavailable
    if data.get("status") == "declined":
        code = str((data.get("network") or {}).get("response_code") or "05")[:2]
        raise BankDeclined(code)
    return data


def provision(card, device_id: str) -> dict:
    """A token for this card (vault.CardData), bound to the device. Raises BankDeclined or
    BankUnavailable."""
    data = _call("/sim/tokens", {"number": card.number, "expiry_month": card.expiry_month,
                                 "expiry_year": card.expiry_year, "device_id": device_id})
    month, year = data.get("token_expiry_month"), data.get("token_expiry_year")
    if (data.get("status") != "active" or not TOKEN_REF.match(str(data.get("token_ref")))
            or not re.fullmatch(r"[0-9]{4}", str(data.get("token_last4")))
            or type(month) is not int or type(year) is not int):
        raise BankUnavailable
    return data


def cryptogram(token_ref: str, device_id: str, amount: int, merchant_id: str) -> TokenCard:
    """The token and a one-time cryptogram for this payment (SGD cents, as authorised)."""
    data = _call(f"/sim/tokens/{token_ref}/cryptogram",
                 {"device_id": device_id, "amount": amount, "merchant_id": merchant_id})
    number, month, year = data.get("number"), data.get("expiry_month"), data.get("expiry_year")
    if (data.get("status") != "issued" or data.get("token_ref") != token_ref
            or not re.fullmatch(r"[0-9]{16}", str(number)) or type(month) is not int
            or type(year) is not int or not CRYPTOGRAM.match(str(data.get("cryptogram")))):
        raise BankUnavailable
    return TokenCard(number=number, expiry_month=month, expiry_year=year,
                     cryptogram=data["cryptogram"])


def delete(token_ref: str, device_id: str) -> None:
    """Delete the token at the bank. A token the bank no longer knows counts as deleted."""
    try:
        data = _call(f"/sim/tokens/{token_ref}/delete", {"device_id": device_id})
    except BankDeclined as exc:
        if exc.response_code in ("14", "62"):
            return
        raise
    if data.get("status") != "deleted":
        raise BankUnavailable
