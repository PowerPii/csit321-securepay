"""Saved cards (v2 network tokens), served under /customer/cards (docs/v2/NETWORK-TOKENS.md)."""
from django.urls import path

from apps.tokens import views

urlpatterns = [
    path("cards", views.CardsView.as_view(), name="customer-cards"),
    path("cards/options", views.SaveOptionsView.as_view(), name="customer-card-options"),
    path("cards/save", views.SaveView.as_view(), name="customer-card-save"),
    path("cards/<str:card_id>/remove", views.RemoveView.as_view(), name="customer-card-remove"),
]
