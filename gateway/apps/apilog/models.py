"""Merchant API request log (v2 developer upgrade, 24 Dec 2026).

One row per authenticated call to the merchant API (/v1/...), so a merchant's developer can
answer "did my request reach SecurePay, and what did it get back?" from the dashboard, and
quote the `SecurePay-Request-Id` to support. Only what the call was, never what it carried:
no request or response body, no Authorization header, no query string (it can hold an
email), no IP address. Kept 30 days (API_LOG_RETENTION_DAYS), then deleted by the worker.
"""
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.merchants.models import Merchant


class ApiRequest(models.Model):
    request_id = models.CharField(max_length=32, unique=True, editable=False)  # req_...
    merchant = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name="api_requests")
    livemode = models.BooleanField(default=False)
    key_hint = models.CharField(max_length=24, blank=True)  # sp_test_ab12..., never the key
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=200)
    status_code = models.PositiveSmallIntegerField()
    duration_ms = models.PositiveIntegerField()
    error_code = models.CharField(max_length=64, blank=True)
    idempotency_key = models.CharField(max_length=255, blank=True)
    replayed = models.BooleanField(default=False)  # answered from a stored Idempotency-Key reply
    user_agent = models.CharField(max_length=120, blank=True)  # e.g. securepaysg-node/0.2.0
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["merchant", "livemode", "-created_at"],
                                name="apireq_merchant_mode_time")]

    def __str__(self):
        return f"{self.request_id} {self.method} {self.path} {self.status_code}"

    @classmethod
    def purge_expired(cls) -> int:
        days = getattr(settings, "API_LOG_RETENTION_DAYS", 30)
        deleted, _ = cls.objects.filter(
            created_at__lt=timezone.now() - timedelta(days=days)).delete()
        return deleted
