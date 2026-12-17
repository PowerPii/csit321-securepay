"""Kopi Bank's public online banking (/bank/api, docs/v2/BANK.md slice 2)."""
from django.urls import path

from apps.bank import public_views as views

urlpatterns = [
    path("signup", views.sign_up, name="bank-signup"),
    path("login", views.sign_in, name="bank-login"),
    path("logout", views.sign_out, name="bank-logout"),
    path("account", views.account, name="bank-account"),
    path("card/reveal", views.reveal_card, name="bank-card-reveal"),
    path("top-up", views.top_up, name="bank-top-up"),
    path("disputes", views.open_dispute, name="bank-disputes"),
    path("disputes/<str:case_id>/decide", views.decide_dispute, name="bank-dispute-decide"),
    # v2 ZK age proofs (docs/v2/ZK-AGE.md)
    path("birth-date", views.birth_date, name="bank-birth-date"),
    path("age-credential", views.age_credential, name="bank-age-credential"),
    # v2 simulated PayNow (docs/v2/PAYNOW.md)
    path("paynow/<str:request_id>", views.paynow_request, name="bank-paynow"),
    path("paynow/<str:request_id>/pay", views.paynow_pay, name="bank-paynow-pay"),
    # transfers and PayNow between account holders
    path("payees/lookup", views.payee_lookup, name="bank-payee-lookup"),
    path("transfers", views.transfer, name="bank-transfers"),
    path("paynow-mobile", views.paynow_mobile, name="bank-paynow-mobile"),
    path("scan", views.scan, name="bank-scan"),
    path("paynow-send", views.paynow_send, name="bank-paynow-send"),
    # card payments approved in the app (docs/v2/THREE-DS.md)
    path("approvals/<str:three_ds_id>", views.approve_card_payment, name="bank-approve"),
    # v2 monthly statements (docs/v2/STATEMENTS.md)
    path("statements", views.statement_list, name="bank-statements"),
    path("statements/<str:month>.pdf", views.statement_pdf, name="bank-statement-pdf"),
]
