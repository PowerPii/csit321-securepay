"""What an agent signs to ask for a payment (docs/v2/AGENTIC.md section "Signing").

The agent signs, with its Ed25519 private key, these lines joined by "\n" (UTF-8):

    securepay-agent-payment/v1
    <mandate id>          mdt_...
    <checkout session>    cs_...
    <amount>              in the payment currency's smallest unit, as the checkout shows
    <currency>            e.g. SGD
    <signed_at>           Unix seconds
    <nonce>               16 to 64 characters [A-Za-z0-9_-], new for every request

The signature (64 bytes) is sent base64url without padding. The gateway checks it with the
public key the shopper registered, so a stolen mandate ID alone pays nothing, and a signature
made for one checkout, amount or moment cannot be used for another.
"""
import base64
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PREFIX = "securepay-agent-payment/v1"
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
SIGNATURE_RE = re.compile(r"^[A-Za-z0-9_-]{86}$")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def valid_public_key(text) -> bool:
    if not isinstance(text, str) or not KEY_RE.match(text):
        return False
    try:
        Ed25519PublicKey.from_public_bytes(b64url_decode(text))
    except ValueError:
        return False
    return True


def message(mandate_id: str, session_id: str, amount: int, currency: str, signed_at: int,
            nonce: str) -> bytes:
    return "\n".join([PREFIX, mandate_id, session_id, str(amount), currency, str(signed_at),
                      nonce]).encode()


def verify(public_key: str, signature: str, payload: bytes) -> bool:
    if not isinstance(signature, str) or not SIGNATURE_RE.match(signature):
        return False
    try:
        Ed25519PublicKey.from_public_bytes(b64url_decode(public_key)).verify(
            b64url_decode(signature), payload)
    except (InvalidSignature, ValueError):
        return False
    return True
