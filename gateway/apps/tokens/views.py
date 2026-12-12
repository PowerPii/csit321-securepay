"""Saved cards on the account pages, served under /customer/cards (v2 network tokens).

Same rules as the rest of /customer/ (apps/customers/views.py): same origin, JSON only, the
SameSite=Strict session cookie. Paying with a saved card is in apps/checkout/views.py.
"""
from typing import ClassVar

from rest_framework.response import Response

from apps.common.throttling import ScopedRateThrottle
from apps.customers.views import CustomerView
from apps.tokens import service


class CardsView(CustomerView):
    """GET -> this account's saved cards (and whether it has a passkey to save one)."""

    def get(self, request):
        return Response(service.list_cards(self.session(request).customer))


class SaveOptionsView(CustomerView):
    """POST {} -> {options} for navigator.credentials.get(): the passkey to bind to."""

    def post(self, request):
        return Response(service.save_options(self.session(request)))


class SaveView(CustomerView):
    """POST {number, expiry_month, expiry_year, cvc, credential} -> 201 and the saved card.
    The card goes once to the bank's token service; only the token's reference is kept."""

    throttle_classes: ClassVar = [*CustomerView.throttle_classes, ScopedRateThrottle]
    throttle_scope = "customer_auth"

    def post(self, request):
        return Response(service.save(self.session(request), request.data, request),
                        status=201)


class RemoveView(CustomerView):
    """POST {} -> 204: the token is deleted at the bank and the card can no longer pay."""

    def post(self, request, card_id):
        service.remove(self.session(request), card_id, request)
        return Response(status=204)
