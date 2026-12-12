"""The Stripe sandbox as a second acquirer (docs/v2/ROUTING.md).

Speaks Stripe's REST API with httpx (no SDK, so no new dependency) and turns each reply into
the same `Answer` the SecurePay simulator gives (apps/payments/processor.py), so checkout,
settlement, refunds and reconciliation settle a Stripe payment exactly like any other:

* authorise = a PaymentIntent with capture_method=manual, confirmed at once with the Stripe
  test payment method that stands in for the test card (apps/routing/cards.py);
* capture / cancel = capture or cancel that PaymentIntent;
* refund = a Refund on it.

Every request carries our operation ID as its Idempotency-Key, so a retry never charges
twice. That is also how a lost reply is recovered: reconciliation sends the identical
request again with the same key and Stripe answers with the result it saved the first time
(for 24 hours). Unlike the simulator's status query, a request Stripe never received is
carried out then, which is what the shopper asked for in the first place.

A Stripe reply is evidence the same way a signed simulator reply is: it came over TLS from
api.stripe.com in answer to our secret key. The record kept as evidence holds only IDs and
statuses, never card data (there is none: Stripe only ever saw a test payment method).
"""
import json
import logging
import threading
from datetime import timedelta

import httpx
from django.conf import settings
from django.utils import timezone

from apps.payments.models import Operation, Payment
from apps.payments.processor import Answer, AnswerKind
from apps.routing.cards import DECLINE_REASONS

logger = logging.getLogger(__name__)

# Tests replace this with an httpx.MockTransport; None means real network calls.
TRANSPORT: httpx.BaseTransport | None = None
API_VERSION = "2025-08-27.basil"  # pinned, so a change on Stripe's side cannot change replies
REPLAY_WINDOW = timedelta(hours=23)  # Stripe keeps idempotent results for 24 hours

_clients: dict[tuple, httpx.Client] = {}
_lock = threading.Lock()


def configured() -> bool:
    """True with a test-mode secret key only: a live key never moves money from here."""
    key = settings.STRIPE_SECRET_KEY or ""
    return key.startswith("sk_test_") and len(key) > 20


def _client() -> httpx.Client:
    rules = settings.GATEWAY_RULES
    key = (settings.STRIPE_API_URL, settings.STRIPE_SECRET_KEY,
           rules["STRIPE_TIMEOUT_SECONDS"], rules["STRIPE_CONNECT_TIMEOUT_SECONDS"], TRANSPORT)
    with _lock:
        client = _clients.get(key)
        if client is None:
            for old in _clients.values():
                old.close()
            _clients.clear()
            client = _clients[key] = httpx.Client(
                base_url=settings.STRIPE_API_URL,
                timeout=httpx.Timeout(rules["STRIPE_TIMEOUT_SECONDS"],
                                      connect=rules["STRIPE_CONNECT_TIMEOUT_SECONDS"]),
                follow_redirects=False,
                transport=TRANSPORT,
                auth=(settings.STRIPE_SECRET_KEY, ""),
                headers={"Stripe-Version": API_VERSION,
                         "User-Agent": "SecurePay-Gateway/2.0"},
            )
        return client


def _record(operation: Operation, status: str, reference: str = "", decline_reason=None,
            stripe: dict | None = None) -> dict:
    return {"object": "operation", "operation_id": operation.public_id,
            "payment_id": operation.payment.public_id, "type": operation.type,
            "status": status, "simulator_reference": reference[:32],
            "decline_reason": decline_reason, "acquirer": "stripe", "stripe": stripe or {}}


def _answer(record: dict) -> Answer:
    return Answer(AnswerKind.RECORDED, record=record, raw_body=json.dumps(record))


def _post(operation: Operation, path: str, data: dict):
    """(HTTP status, JSON body), or an Answer with no answer in it."""
    if not configured():
        return None, Answer(AnswerKind.NO_ANSWER, problem="stripe_not_configured")
    try:
        response = _client().post(path, data=data,
                                  headers={"Idempotency-Key": operation.public_id})
    except httpx.TimeoutException:
        return None, Answer(AnswerKind.NO_ANSWER, problem="stripe_timeout")
    except httpx.HTTPError as exc:
        return None, Answer(AnswerKind.NO_ANSWER, problem=f"stripe_{type(exc).__name__}")
    if response.status_code == 409 or response.status_code == 429 \
            or response.status_code >= 500:
        # Busy with the same key, rate limited, or Stripe's own trouble: ask again later.
        return None, Answer(AnswerKind.NO_ANSWER, problem=f"stripe_http_{response.status_code}")
    try:
        body = response.json()
    except ValueError:
        return None, Answer(AnswerKind.NO_ANSWER, problem="stripe_invalid_json")
    if not isinstance(body, dict):
        return None, Answer(AnswerKind.NO_ANSWER, problem="stripe_invalid_json")
    return response.status_code, body


def _error(body: dict) -> dict:
    error = body.get("error")
    return error if isinstance(error, dict) else {}


def _rejected(operation: Operation, status: int, body: dict) -> Answer:
    """Stripe refused the request itself (400-404): nothing happened there."""
    error = _error(body)
    # Never the message: it can quote parameters. The type and code are enough.
    logger.error("Stripe refused %s %s: %s %s %s", operation.type, operation.public_id, status,
                 error.get("type"), error.get("code"))
    if operation.type == Operation.Type.AUTHORISE or status in (401, 403):
        # Not processed: the shopper can pay again; a capture or refund can be tried again.
        return _answer(_record(operation, "no_record",
                               stripe={"error": str(error.get("code") or status)[:40]}))
    return _answer(_record(operation, "declined", decline_reason="processor_rejected",
                           stripe={"error": str(error.get("code") or status)[:40]}))


def _intent_id(operation: Operation) -> str:
    authorisation = Operation.objects.get(payment_id=operation.payment_id,
                                          type=Operation.Type.AUTHORISE)
    return authorisation.simulator_reference


# --- the four operations --------------------------------------------------------------------

def authorise(operation: Operation, payment: Payment) -> Answer:
    data = {
        "amount": operation.settlement_amount,
        "currency": "sgd",
        "payment_method": payment.acquirer_method,
        "payment_method_types[]": "card",
        "capture_method": "manual",
        "confirm": "true",
        "description": f"SecurePay {payment.reference}",
        "metadata[securepay_payment]": payment.public_id,
        "metadata[securepay_operation]": operation.public_id,
    }
    status, body = _post(operation, "/v1/payment_intents", data)
    if status is None:
        return body
    if status == 402:  # the card was declined (Stripe's card_error)
        error = _error(body)
        intent = error.get("payment_intent") if isinstance(error.get("payment_intent"),
                                                           dict) else {}
        code = error.get("decline_code") or error.get("code") or ""
        return _answer(_record(operation, "declined", str(intent.get("id") or ""),
                               DECLINE_REASONS.get(code, "card_declined"),
                               {"object": "payment_intent", "id": intent.get("id"),
                                "status": intent.get("status"), "decline_code": code[:40]}))
    if status != 200:
        return _rejected(operation, status, body)
    pi_status = body.get("status")
    stripe = {"object": "payment_intent", "id": body.get("id"), "status": pi_status}
    if pi_status == "requires_capture":
        return _answer(_record(operation, "approved", str(body.get("id") or ""), None, stripe))
    # requires_action (3-D Secure) or anything else: not an authorisation we can capture.
    # Never happens with the test methods in cards.py; Stripe expires the intent itself.
    return _answer(_record(operation, "declined", str(body.get("id") or ""), "card_declined",
                           stripe))


def capture(operation: Operation) -> Answer:
    intent = _intent_id(operation)
    status, body = _post(operation, f"/v1/payment_intents/{intent}/capture",
                         {"amount_to_capture": operation.settlement_amount})
    if status is None:
        return body
    if status != 200:
        return _rejected(operation, status, body)
    ok = body.get("status") == "succeeded"
    charge = body.get("latest_charge")
    reference = charge if isinstance(charge, str) else str(body.get("id") or "")
    return _answer(_record(operation, "approved" if ok else "declined", reference,
                           None if ok else "processor_rejected",
                           {"object": "payment_intent", "id": body.get("id"),
                            "status": body.get("status")}))


def cancel(operation: Operation) -> Answer:
    intent = _intent_id(operation)
    status, body = _post(operation, f"/v1/payment_intents/{intent}/cancel", {})
    if status is None:
        return body
    if status != 200:
        return _rejected(operation, status, body)
    ok = body.get("status") == "canceled"
    return _answer(_record(operation, "approved" if ok else "declined",
                           str(body.get("id") or ""), None if ok else "processor_rejected",
                           {"object": "payment_intent", "id": body.get("id"),
                            "status": body.get("status")}))


def refund(operation: Operation, refund_id: str) -> Answer:
    data = {"payment_intent": _intent_id(operation), "amount": operation.settlement_amount,
            "metadata[securepay_refund]": refund_id,
            "metadata[securepay_operation]": operation.public_id}
    status, body = _post(operation, "/v1/refunds", data)
    if status is None:
        return body
    if status != 200:
        return _rejected(operation, status, body)
    ok = body.get("status") in ("succeeded", "pending")
    return _answer(_record(operation, "approved" if ok else "declined",
                           str(body.get("id") or ""), None if ok else "processor_rejected",
                           {"object": "refund", "id": body.get("id"),
                            "status": body.get("status")}))


def status_query(operation: Operation) -> Answer:
    """Recover a lost reply: the identical request again, with the same Idempotency-Key."""
    if timezone.now() - operation.created_at > REPLAY_WINDOW:
        return Answer(AnswerKind.NO_ANSWER, problem="stripe_replay_window_passed")
    if operation.type == Operation.Type.AUTHORISE:
        return authorise(operation, operation.payment)
    if operation.type == Operation.Type.CAPTURE:
        return capture(operation)
    if operation.type == Operation.Type.CANCEL:
        return cancel(operation)
    return refund(operation, operation.refund.public_id)
