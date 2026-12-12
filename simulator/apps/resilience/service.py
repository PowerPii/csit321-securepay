"""v2 self-healing on the SecurePay Network (docs/v2/SELF-HEALING.md, NETWORK-CONTRACT.md 14).

Three things keep payments moving while a node is down, and heal by themselves when it is
back. None of them needs a person:

1. **Links that notice.** `call()` sends to the next node through a watched `Link`. The
   first failure marks the link down; until `next_probe_at` the node does not even try, so a
   payment is answered at once instead of after a timeout. The next message after that is
   the probe: if it gets through, the link is up again.
2. **Store and forward.** A capture, cancel or refund that cannot reach the next node is
   accepted, sealed and stored, and delivered in order once the link is back (`drain()`).
   While anything is still held for a link, new follow-ups queue behind it, so the issuer
   always sees an authorisation before its capture.
3. **Stand-in processing** (switch only). While the issuer is down the switch approves a
   plain card payment up to SIM_STANDIN_LIMIT, at most SIM_STANDIN_PER_CARD times a card a
   day, the way card networks do (Visa calls it STIP). It keeps a 0120 advice so the bank
   learns about the payment, and puts the hold on the account, once it is back. A payment
   with a 3-D Secure proof or a network-token cryptogram is not stood in for: only the bank
   can check those.

A drain runs inside the request that finds the link up (and the gateway's health check,
`health()`, every few seconds), so the queue empties even with no other traffic.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import string
from collections.abc import Callable
from datetime import timedelta

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.network import iso
from apps.network.nodes import NetworkError
from apps.operations.test_cards import luhn_ok
from apps.resilience.models import Link, StoredMessage

logger = logging.getLogger(__name__)

ACQUIRER_SWITCH = "acquirer>switch"
SWITCH_ISSUER = "switch>issuer"
NONCE_BYTES = 12
DRAIN_BATCH = 50
_AUTH_CODE = string.digits + string.ascii_uppercase

Forward = Callable[[dict], dict]


# --- links --------------------------------------------------------------------------------

def link(name: str) -> Link:
    return Link.objects.get_or_create(name=name)[0]


def _probe_due(row: Link) -> bool:
    return (row.status == Link.Status.UP or row.next_probe_at is None
            or timezone.now() >= row.next_probe_at)


def _mark_down(name: str, error: str) -> None:
    now = timezone.now()
    with transaction.atomic():
        row = Link.objects.select_for_update().get_or_create(name=name)[0]
        if row.status == Link.Status.UP:
            row.status, row.down_since, row.failures = Link.Status.DOWN, now, 0
            logger.warning("Link %s is down: %s", name, error[:120])
        row.failures += 1
        row.next_probe_at = now + timedelta(seconds=settings.SIM_PROBE_SECONDS)
        row.last_error = error[:120]
        row.save()


def _mark_up(name: str) -> None:
    changed = (Link.objects.filter(name=name, status=Link.Status.DOWN)
               .update(status=Link.Status.UP, down_since=None, next_probe_at=None, failures=0,
                       last_error="", updated_at=timezone.now()))
    if changed:
        logger.warning("Link %s is back up", name)


def call(name: str, message: dict, forward: Forward) -> dict | None:
    """Send over a watched link: the reply, or None if the next node is down."""
    if not _probe_due(link(name)):
        return None  # known down, not time to try again: answer at once
    return probe(name, message, forward)


def probe(name: str, message: dict, forward: Forward) -> dict | None:
    """Send even if the link is marked down (an echo test), and mark it by the result."""
    link(name)
    try:
        reply = forward(message)
    except NetworkError as exc:
        _mark_down(name, str(exc))
        return None
    _mark_up(name)
    return reply


# --- store and forward ----------------------------------------------------------------------

def _secret() -> str:
    secret = settings.SIMULATOR_SIGNING_SECRET
    if not secret:
        raise RuntimeError("SIMULATOR_SIGNING_SECRET is not set; stored messages have no key.")
    return secret


def _data_key() -> bytes:
    return hashlib.sha256(f"saf-vault|{_secret()}".encode()).digest()


def card_hash(pan: str) -> str:
    key = hashlib.sha256(f"saf-hash|{_secret()}".encode()).digest()
    return hmac.new(key, pan.encode(), hashlib.sha256).hexdigest()


def _aad(name: str, stan: str, rrn: str) -> bytes:
    return f"{name}|{stan}|{rrn}".encode()


def _seal(name: str, message: dict) -> str:
    fields = message.get("fields", {})
    nonce = os.urandom(NONCE_BYTES)
    plain = json.dumps(message, separators=(",", ":")).encode()
    sealed = AESGCM(_data_key()).encrypt(
        nonce, plain, _aad(name, fields.get("11", ""), fields.get("37", "")))
    return base64.b64encode(nonce + sealed).decode()


def _open(row: StoredMessage) -> dict:
    raw = base64.b64decode(row.sealed)
    plain = AESGCM(_data_key()).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:],
                                        _aad(row.link, row.stan, row.rrn))
    return json.loads(plain)


def _amount(fields: dict) -> int | None:
    try:
        amount = int(fields.get("4", ""))
    except (TypeError, ValueError):
        return None
    return amount if amount > 0 else None


def store(name: str, message: dict, kind: str, card: str = "") -> StoredMessage:
    fields = message.get("fields", {})
    return StoredMessage.objects.create(
        link=name, kind=kind, mti=message.get("mti", ""), stan=fields.get("11", ""),
        rrn=fields.get("37", ""), amount=_amount(fields) or 0, card_hash=card,
        sealed=_seal(name, message))


def held(name: str) -> int:
    return StoredMessage.objects.filter(link=name, delivered_at=None).count()


def oldest_held_seconds(name: str) -> int:
    oldest = (StoredMessage.objects.filter(link=name, delivered_at=None)
              .values_list("created_at", flat=True).first())
    if oldest is None:
        return 0
    return max(0, int((timezone.now() - oldest).total_seconds()))


def _lock_key(name: str) -> int:
    return int.from_bytes(hashlib.sha256(f"saf|{name}".encode()).digest()[:8], "big",
                          signed=True)


def drain(name: str, forward: Forward, limit: int = DRAIN_BATCH) -> int:
    """Deliver what is held for `name`, oldest first. Stops at the first failure.

    One drainer per link at a time (a transaction-scoped advisory lock): another worker that
    finds it taken leaves the queue to it, so messages never overtake each other.
    """
    if not _probe_due(link(name)) or not held(name):
        return 0
    delivered = 0
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [_lock_key(name)])
            if not cursor.fetchone()[0]:
                return 0
        rows = list(StoredMessage.objects.filter(link=name, delivered_at=None)
                    .order_by("id")[:limit])
        for row in rows:
            row.attempts += 1
            try:
                reply = forward(_open(row))
            except NetworkError as exc:
                row.save(update_fields=["attempts"])
                _mark_down(name, str(exc))
                break
            row.delivered_at = timezone.now()
            row.response_code = iso.response_code(reply.get("message"))
            row.save(update_fields=["attempts", "delivered_at", "response_code"])
            delivered += 1
    if delivered:
        _mark_up(name)
        logger.info("Delivered %d held message(s) over %s", delivered, name)
    return delivered


# --- stand-in (the switch) ------------------------------------------------------------------

def _expired(yymm: str, today: tuple[int, int]) -> bool:
    try:
        year, month = 2000 + int(yymm[:2]), int(yymm[2:])
    except (TypeError, ValueError):
        return True
    return (year, month) < today


def stand_in(request: dict, today: tuple[int, int] | None = None) -> tuple[str, str | None]:
    """The switch's own answer to a 0100 while the issuer is down: (code, auth code)."""
    fields = request.get("fields", {})
    pan = str(fields.get("2", ""))
    amount = _amount(fields)
    if today is None:
        now = timezone.now().date()
        today = (now.year, now.month)
    if fields.get("48"):
        return iso.ISSUER_UNAVAILABLE, None  # a 3-D Secure proof or token: only the bank can tell
    if amount is None or amount > settings.SIM_STANDIN_LIMIT:
        return iso.ISSUER_UNAVAILABLE, None
    if not luhn_ok(pan):
        return iso.INVALID_CARD_NUMBER, None
    if _expired(str(fields.get("14", "")), today):
        return iso.EXPIRED_CARD, None
    card = card_hash(pan)
    since = timezone.now() - timedelta(days=1)
    with transaction.atomic():
        with connection.cursor() as cursor:  # one stand-in decision per card at a time
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_lock_key(card)])
        used = StoredMessage.objects.filter(kind=StoredMessage.Kind.STAND_IN, card_hash=card,
                                            created_at__gte=since).count()
        if used >= settings.SIM_STANDIN_PER_CARD:
            return iso.ISSUER_UNAVAILABLE, None
        auth_code = "".join(secrets.choice(_AUTH_CODE) for _ in range(6))
        store(SWITCH_ISSUER, iso.stand_in_advice(request, auth_code),
              StoredMessage.Kind.STAND_IN, card)
    logger.warning("Switch stood in for the issuer: %s/%s approved",
                   fields.get("11"), fields.get("37"))
    return iso.APPROVED, auth_code


def switch_to_issuer(request: dict, forward: Forward) -> tuple[dict, list, dict]:
    """The switch sends an issuer-bound message: (response, downstream hops, hop flags)."""
    mti = request.get("mti")
    follow_up = mti in iso.FOLLOW_UPS
    if follow_up and held(SWITCH_ISSUER):
        # Something is still held: queue behind it so the order is kept, then try to deliver.
        store(SWITCH_ISSUER, request, StoredMessage.Kind.FOLLOW_UP)
        drain(SWITCH_ISSUER, forward)
        return iso.response_to(request, iso.APPROVED), [], {"stored": True}
    reply = call(SWITCH_ISSUER, request, forward)
    if reply is not None:
        drain(SWITCH_ISSUER, forward)
        return reply["message"], list(reply.get("trace", [])), {}
    if follow_up:
        store(SWITCH_ISSUER, request, StoredMessage.Kind.FOLLOW_UP)
        return iso.response_to(request, iso.APPROVED), [], {"stored": True}
    if mti == iso.AUTH_REQUEST:
        code, auth_code = stand_in(request)
        flags = {"stand_in": True} if code == iso.APPROVED else {}
        return iso.response_to(request, code, auth_code), [], flags
    return iso.response_to(request, iso.ISSUER_UNAVAILABLE), [], {}


def switch_echo(request: dict, forward: Forward) -> tuple[dict, list]:
    """A 0800 at the switch: probe the issuer, deliver what is held, report the queue."""
    reply = probe(SWITCH_ISSUER, request, forward)
    if reply is not None:
        drain(SWITCH_ISSUER, forward)
    code = iso.APPROVED if reply is not None else iso.ISSUER_UNAVAILABLE
    response = iso.response_to(request, code)
    queued = min(held(SWITCH_ISSUER), 999_999)
    age = min(oldest_held_seconds(SWITCH_ISSUER), 999_999)
    response["fields"]["48"] = f"SF{queued:06d}{age:06d}"
    return response, list(reply.get("trace", [])) if reply else []


def parse_queue(data) -> tuple[int, int] | None:
    """The switch's DE 48 on an 0810: (messages held, age of the oldest in seconds)."""
    if not isinstance(data, str) or len(data) != 14 or not data.startswith("SF") \
            or not data[2:].isdigit():
        return None
    return int(data[2:8]), int(data[8:])


# --- the bank's side (issuer) ---------------------------------------------------------------

def receive_stand_in(fields: dict) -> str:
    """A 0120 at the bank: put the hold on its card, as if it had approved it (once)."""
    from apps.bank import cards as bank_cards
    from apps.issuing import service as issuing

    pan = str(fields.get("2", ""))
    if not pan or fields.get("39") != iso.APPROVED:
        return iso.SYSTEM_MALFUNCTION
    if issuing.is_issued(pan):
        issuing.record_stand_in(fields)
    elif bank_cards.is_debit(pan):
        bank_cards.record_stand_in(fields)
    return iso.APPROVED
