"""The public side of a payment link, for the hosted checkout's /pay/l/<token> page.

Same rules as the rest of the hosted checkout API: no login, JSON only, never cached.

* GET  checkout/links/<token>        what the link is for, and whether it takes payments now;
                                     ?payment_id=pay_... adds whether that payment went through
* POST checkout/links/<token>/start  a new payment for this shopper; answers its session_id,
                                     and the page then opens the ordinary checkout
"""
from typing import ClassVar

from rest_framework import status
from rest_framework.response import Response

from apps.common.throttling import AnonRateThrottle, SimpleRateThrottle
from apps.common.views import PublicJSONView
from apps.links import service


class LinkStartThrottle(SimpleRateThrottle):
    """Counts starts per link token, on top of the per-address limit."""

    scope = "payment_link_start"

    def get_cache_key(self, request, view):
        token = str(view.kwargs.get("token", ""))[:16]
        return self.cache_format % {"scope": self.scope, "ident": token} if token else None


class LinkView(PublicJSONView):
    def get(self, request, token):
        return Response(service.summary(service.load(token),
                                        request.query_params.get("payment_id")))


class LinkStartView(PublicJSONView):
    throttle_classes: ClassVar = [AnonRateThrottle, LinkStartThrottle]

    def post(self, request, token):
        payment = service.start(service.load(token), request.request_id)
        return Response({"session_id": payment.checkout_session_id,
                         "checkout_url": payment.checkout_url},
                        status=status.HTTP_201_CREATED)
