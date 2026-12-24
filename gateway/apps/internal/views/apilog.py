"""Developers: the merchant API request log (apps.apilog), v2 developer upgrade.

Merchant operators see their own merchant's calls, administrators every merchant's (for
support: a merchant quotes a SecurePay-Request-Id). One mode at a time, like the payments
list. Filters: status=ok|error|4xx|5xx, method, q = a request ID, an Idempotency-Key or part
of the path (e.g. a payment ID)."""
from datetime import timedelta

from django.db.models import Avg, Count, Q
from django.utils import timezone
from rest_framework.response import Response

from apps.apilog.models import ApiRequest
from apps.common.errors import invalid
from apps.common.timefmt import rfc3339
from apps.internal.access import ADMIN, OPERATOR, StaffAPIView
from apps.internal.query_params import bounded_int
from apps.internal.views.payments import mode_filter

STATUS = {"ok": Q(status_code__lt=400), "error": Q(status_code__gte=400),
          "4xx": Q(status_code__gte=400, status_code__lt=500), "5xx": Q(status_code__gte=500)}
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def _row(r: ApiRequest, with_merchant: bool) -> dict:
    row = {
        "id": r.request_id,
        "livemode": r.livemode,
        "method": r.method,
        "path": r.path,
        "status": r.status_code,
        "duration_ms": r.duration_ms,
        "error_code": r.error_code or None,
        "idempotency_key": r.idempotency_key or None,
        "replayed": r.replayed,
        "key_hint": r.key_hint,
        "user_agent": r.user_agent or None,
        "created_at": rfc3339(r.created_at),
    }
    if with_merchant:
        row["merchant"] = {"id": r.merchant.public_id, "name": r.merchant.name}
    return row


def _percentile(values: list[int], p: float) -> int | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, round(p * (len(values) - 1)))]


class ApiRequestListView(StaffAPIView):
    """GET /internal/api-requests?mode=&status=&method=&q=&page=&page_size="""

    roles = (*OPERATOR, *ADMIN)

    def get(self, request):
        params = request.query_params
        rows = ApiRequest.objects.select_related("merchant")
        if self.staff.is_operator:
            rows = rows.filter(merchant_id=self.staff.merchant_id)
        livemode = mode_filter(params)
        if livemode is not None:
            rows = rows.filter(livemode=livemode)
        day = rows.filter(created_at__gte=timezone.now() - timedelta(hours=24))
        status = params.get("status") or ""
        if status:
            if status not in STATUS:
                raise invalid("invalid_field", "'status' must be ok, error, 4xx or 5xx.",
                              param="status")
            rows = rows.filter(STATUS[status])
        method = (params.get("method") or "").upper()
        if method:
            if method not in METHODS:
                raise invalid("invalid_field", "Unknown method.", param="method")
            rows = rows.filter(method=method)
        q = (params.get("q") or "").strip()[:200]
        if q:
            rows = rows.filter(Q(request_id=q) | Q(idempotency_key=q) | Q(path__icontains=q))
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 50, 1, 100)
        count = rows.count()
        totals = day.aggregate(n=Count("id"), errors=Count("id", filter=Q(status_code__gte=400)),
                               server=Count("id", filter=Q(status_code__gte=500)),
                               avg=Avg("duration_ms"))
        # The newest 2,000 calls of the day are enough for a p95 the developer can act on.
        times = list(day.order_by("-created_at").values_list("duration_ms", flat=True)[:2000])
        return Response({
            "object": "list",
            "count": count,
            "page": page,
            "page_size": size,
            "data": [_row(r, not self.staff.is_operator)
                     for r in rows[(page - 1) * size: page * size]],
            "summary": {
                "requests_24h": totals["n"],
                "errors_24h": totals["errors"],
                "server_errors_24h": totals["server"],
                "error_rate_24h": round(totals["errors"] / totals["n"], 4) if totals["n"] else None,
                "p50_ms": _percentile(times, 0.5),
                "p95_ms": _percentile(times, 0.95),
                "retention_days": _retention(),
            },
        })


def _retention() -> int:
    from django.conf import settings

    return getattr(settings, "API_LOG_RETENTION_DAYS", 30)
