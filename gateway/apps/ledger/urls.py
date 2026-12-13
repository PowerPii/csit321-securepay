"""Merchant API (API key): balance, payouts and settlement files. POST needs an Idempotency-Key."""
from django.urls import path

from apps.ledger.api import (
    BalanceView,
    PayoutDetailView,
    PayoutListView,
    SettlementFileCsvView,
    SettlementFileDetailView,
    SettlementFileListView,
)

urlpatterns = [
    path("balance", BalanceView.as_view(), name="balance"),
    path("payouts", PayoutListView.as_view(), name="payout-list"),
    path("payouts/<str:payout_id>", PayoutDetailView.as_view(), name="payout-detail"),
    # v2 settlement files (docs/v2/SETTLEMENT-FILES.md)
    path("settlement_files", SettlementFileListView.as_view(), name="settlement-file-list"),
    path("settlement_files/<str:file_id>", SettlementFileDetailView.as_view(),
         name="settlement-file-detail"),
    path("settlement_files/<str:file_id>/csv", SettlementFileCsvView.as_view(),
         name="settlement-file-csv"),
]
