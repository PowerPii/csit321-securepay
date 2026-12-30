"""Payment links on the staff dashboard (v2, docs/v2/PAYMENT-LINKS.md).

Merchant operators only: each sees and makes its own merchant's links. Every call takes
`mode=test|live` (the dashboard's mode switch).

* GET  payment-links?mode=&page=&page_size=   with how many were paid and how much
* POST payment-links {name, amount, description?, mode?}
       needs an Idempotency-Key header (the dashboard sends a new one per form). 201 with
       the link, its address and its QR code.
* GET  payment-links/{id}                      with the QR code
* POST payment-links/{id}/active {active}      turn a link off (or on again)
"""
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.common.errors import invalid, not_found
from apps.common.views import body_or_empty
from apps.internal.access import StaffAPIView
from apps.internal.query_params import bounded_int
from apps.links import service
from apps.links.models import PaymentLink
from apps.merchants.models import parse_mode
from apps.payments.idempotency import HEADER, KEY_PATTERN


class _Base(StaffAPIView):
    roles = (Role.MERCHANT_OPERATOR,)

    def links(self):
        return PaymentLink.objects.select_related("merchant").filter(
            merchant_id=self.staff.merchant_id, kind=PaymentLink.Kind.LINK)

    def link(self, link_id: str) -> PaymentLink:
        link = service.with_totals(self.links()).filter(public_id=link_id[:32]).first()
        if link is None:
            raise not_found()
        return link


def _with_qr(link: PaymentLink) -> dict:
    return {**service.to_dict(link, totals=True), "qr_svg": service.qr_svg(link)}


class LinkListView(_Base):
    def get(self, request):
        params = request.query_params
        rows = service.with_totals(self.links().filter(livemode=parse_mode(params.get("mode"))))
        page = bounded_int(params.get("page"), "page", 1, 1, 100_000)
        size = bounded_int(params.get("page_size"), "page_size", 25, 1, 100)
        return Response({"object": "list", "count": rows.count(), "page": page,
                         "page_size": size,
                         "data": [service.to_dict(link, totals=True)
                                  for link in rows[(page - 1) * size: page * size]]})

    def post(self, request):
        key = request.headers.get(HEADER, "")
        if not KEY_PATTERN.match(key):
            raise invalid("idempotency_key_missing", "Send an Idempotency-Key header.", HEADER)
        body = body_or_empty(request)
        link, created = service.create(
            self.staff.merchant, service.parse(body), key=key,
            livemode=parse_mode(body.get("mode")), actor_id=self.staff.public_id,
            request_id=getattr(request, "request_id", ""))
        return Response(_with_qr(link),
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class LinkDetailView(_Base):
    def get(self, request, link_id: str):
        return Response(_with_qr(self.link(link_id)))


class LinkActiveView(_Base):
    def post(self, request, link_id: str):
        link = self.link(link_id)
        active = body_or_empty(request).get("active")
        if type(active) is not bool:
            raise invalid("invalid_field", "'active' must be true or false.", "active")
        service.set_active(link, active, actor_id=self.staff.public_id,
                           request_id=getattr(request, "request_id", ""))
        return Response(_with_qr(link))
