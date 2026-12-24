"""Write one ApiRequest row per authenticated merchant API call (apps.apilog.models).

Runs after the view, outside it: a failure to log is itself logged and never changes the
merchant's reply. Requests that did not authenticate (no or a wrong key) cannot be tied to a
merchant, so they are not shown to anyone (the security log keeps abuse; FR-ADM-08).
"""
import json
import logging
import time

from apps.merchants.models import ApiKey
from apps.payments.idempotency import REPLAYED_HEADER

logger = logging.getLogger(__name__)

PREFIX = "/v1/"


def _error_code(response) -> str:
    """The `error.code` of an error reply. Replies stored for an Idempotency-Key come back
    as plain JSON, without DRF's `.data`, so small JSON bodies are read too."""
    data = getattr(response, "data", None)
    content = b"" if getattr(response, "streaming", False) else response.content
    if data is None and "json" in response.get("Content-Type", "") and len(content) <= 16_384:
        try:
            data = json.loads(content)
        except ValueError:
            return ""
    error = data.get("error") if isinstance(data, dict) else None
    return str(error.get("code") or "")[:64] if isinstance(error, dict) else ""


class ApiRequestLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith(PREFIX):
            return self.get_response(request)
        started = time.perf_counter()
        response = self.get_response(request)
        try:
            self._log(request, response, round((time.perf_counter() - started) * 1000))
        except Exception:
            logger.exception("Could not log merchant API request")
        return response

    @staticmethod
    def _log(request, response, duration_ms: int) -> None:
        from apps.apilog.models import ApiRequest

        key = getattr(request, "auth", None)
        if not isinstance(key, ApiKey):
            return
        error_code = _error_code(response) if response.status_code >= 400 else ""
        ApiRequest.objects.create(
            request_id=getattr(request, "request_id", "")[:32],
            merchant_id=key.merchant_id,
            livemode=key.livemode,
            key_hint=key.hint[:24],
            method=request.method[:8],
            path=request.path[:200],
            status_code=response.status_code,
            duration_ms=max(0, duration_ms),
            error_code=error_code,
            idempotency_key=request.headers.get("Idempotency-Key", "")[:255],
            replayed=response.get(REPLAYED_HEADER, "") == "true",
            user_agent=request.headers.get("User-Agent", "")[:120],
        )
