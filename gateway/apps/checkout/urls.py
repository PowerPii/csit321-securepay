"""Hosted checkout API, used only by frontend/checkout. Session-bound; the browser never sets amount."""
from django.urls import path

from apps.checkout import views

urlpatterns = [
    path("<str:session_id>", views.SessionView.as_view(), name="checkout-session"),
    path("<str:session_id>/card", views.CardView.as_view(), name="checkout-card"),
    path("<str:session_id>/submit", views.SubmitView.as_view(), name="checkout-submit"),
    path("<str:session_id>/verify", views.VerifyView.as_view(), name="checkout-verify"),
    path("<str:session_id>/verify/resend", views.ResendView.as_view(),
         name="checkout-verify-resend"),
    path("<str:session_id>/verify/passkey/options", views.PasskeyOptionsView.as_view(),
         name="checkout-verify-passkey-options"),
    path("<str:session_id>/verify/check", views.VerifyCheckView.as_view(),
         name="checkout-verify-check"),
    path("<str:session_id>/verify/passkey", views.PasskeyVerifyView.as_view(),
         name="checkout-verify-passkey"),
    path("<str:session_id>/saved-cards", views.SavedCardsView.as_view(),
         name="checkout-saved-cards"),
    path("<str:session_id>/saved-card/options", views.SavedCardOptionsView.as_view(),
         name="checkout-saved-card-options"),
    path("<str:session_id>/saved-card/pay", views.SavedCardPayView.as_view(),
         name="checkout-saved-card-pay"),
    path("<str:session_id>/age-proof", views.AgeProofView.as_view(),
         name="checkout-age-proof"),  # v2 ZK age proofs (docs/v2/ZK-AGE.md)
    path("<str:session_id>/agent-pay", views.AgentPayView.as_view(),
         name="checkout-agent-pay"),  # v2 agentic payments (docs/v2/AGENTIC.md)
    path("<str:session_id>/paynow", views.PayNowView.as_view(),
         name="checkout-paynow"),  # v2 simulated PayNow (docs/v2/PAYNOW.md)
    path("<str:session_id>/paynow/check", views.PayNowCheckView.as_view(),
         name="checkout-paynow-check"),
    path("<str:session_id>/paynow/cancel", views.PayNowCancelView.as_view(),
         name="checkout-paynow-cancel"),
    path("<str:session_id>/result", views.ResultView.as_view(), name="checkout-result"),
]
