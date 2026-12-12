"""Mandates for AI agents (v2 agentic payments), served under /customer/agents."""
from django.urls import path

from apps.mandates import views

urlpatterns = [
    path("agents", views.MandatesView.as_view(), name="customer-agents"),
    path("agents/options", views.CreateView.as_view(), name="customer-agent-options"),
    path("agents/approve", views.ApproveView.as_view(), name="customer-agent-approve"),
    path("agents/<str:mandate_id>/revoke", views.RevokeView.as_view(),
         name="customer-agent-revoke"),
]
