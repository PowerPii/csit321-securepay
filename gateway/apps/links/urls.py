"""Payment links' public pages (docs/v2/PAYMENT-LINKS.md), under /checkout/links/."""
from django.urls import path

from apps.links import views

urlpatterns = [
    path("<str:token>", views.LinkView.as_view(), name="payment-link"),
    path("<str:token>/start", views.LinkStartView.as_view(), name="payment-link-start"),
]
