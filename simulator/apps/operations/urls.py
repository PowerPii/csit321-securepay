"""Simulator API, called only by the gateway (authenticated, internal network).

Every call carries the gateway's operation ID; the simulator enforces uniqueness on it,
so a retry or status query never makes a second financial effect. `/sim/faults` is the
test-control API (SIMULATOR-CONTRACT.md section 8), present only with SIM_TEST_CONTROLS=1.
"""
from django.urls import path

from apps.bank import views as bank_views
from apps.disputes import views as dispute_views
from apps.faults import views as fault_views
from apps.issuing import views as issuing_views
from apps.operations import views
from apps.resilience import views as resilience_views
from apps.threeds import views as threeds_views
from apps.tokens import views as token_views

urlpatterns = [
    path("authorise", views.authorise, name="sim-authorise"),
    path("operations", views.operation_list, name="sim-operations"),
    path("operations/<str:operation_id>", views.operation_status, name="sim-operation"),
    path("capture", views.capture, name="sim-capture"),
    path("cancel", views.cancel, name="sim-cancel"),
    path("refund", views.refund, name="sim-refund"),
    path("issuing/cards", issuing_views.create, name="sim-issuing-create"),
    path("issuing/cards/<str:card_id>", issuing_views.detail, name="sim-issuing-card"),
    path("issuing/cards/<str:card_id>/cancel", issuing_views.cancel,
         name="sim-issuing-cancel"),
    path("3ds/authenticate", threeds_views.authenticate, name="sim-3ds-authenticate"),
    path("3ds/<str:three_ds_id>", threeds_views.detail, name="sim-3ds"),
    path("3ds/<str:three_ds_id>/challenge", threeds_views.challenge, name="sim-3ds-challenge"),
    path("bank/transfers", bank_views.transfer, name="sim-bank-transfer"),
    path("bank/accounts/<str:merchant_id>", bank_views.account, name="sim-bank-account"),
    # v2 simulated PayNow (docs/v2/PAYNOW.md)
    path("bank/paynow", bank_views.paynow_create, name="sim-bank-paynow"),
    path("bank/paynow/<str:request_id>", bank_views.paynow_detail,
         name="sim-bank-paynow-detail"),
    path("bank/paynow/<str:request_id>/cancel", bank_views.paynow_cancel,
         name="sim-bank-paynow-cancel"),
    path("bank/paynow/<str:request_id>/return", bank_views.paynow_return,
         name="sim-bank-paynow-return"),
    path("disputes/events", dispute_views.events, name="sim-dispute-events"),
    path("disputes/<str:dispute_id>", dispute_views.detail, name="sim-dispute"),
    path("disputes/<str:dispute_id>/respond", dispute_views.respond, name="sim-dispute-respond"),
    path("tokens", token_views.provision, name="sim-tokens"),
    path("tokens/<str:token_ref>/cryptogram", token_views.cryptogram,
         name="sim-token-cryptogram"),
    path("tokens/<str:token_ref>/delete", token_views.delete, name="sim-token-delete"),
    path("network/health", resilience_views.health, name="sim-network-health"),
    path("faults", fault_views.faults, name="sim-faults"),
    path("faults/<str:fault_id>", fault_views.fault, name="sim-fault"),
]
