"""Take payment on the staff dashboard (v2, docs/v2/TAKE-PAYMENT.md). Merchant operators only,
each for its own merchant.

* POST counter-sales {amount, note?, mode?}   needs an Idempotency-Key; 201 with the QR code
* GET  counter-sales/{id}                     where the sale is now; the screen asks every 2 s
* POST counter-sales/{id}/cancel {}           end the sale, unless the bank already has it
"""
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.common.errors import invalid, not_found
from apps.common.views import body_or_empty
from apps.internal.access import StaffAPIView
from apps.links import counter
from apps.links.models import PaymentLink
from apps.merchants.models import parse_mode
from apps.payments.idempotency import HEADER, KEY_PATTERN


class _Base(StaffAPIView):
    roles = (Role.MERCHANT_OPERATOR,)

    def sale(self, link_id: str) -> PaymentLink:
        sale = PaymentLink.objects.select_related("merchant").filter(
            merchant_id=self.staff.merchant_id, kind=PaymentLink.Kind.COUNTER,
            public_id=link_id[:32]).first()
        if sale is None:
            raise not_found()
        return sale


class CounterSaleListView(_Base):
    def post(self, request):
        key = request.headers.get(HEADER, "")
        if not KEY_PATTERN.match(key):
            raise invalid("idempotency_key_missing", "Send an Idempotency-Key header.", HEADER)
        body = body_or_empty(request)
        sale, created = counter.create(
            self.staff.merchant, counter.parse(body), key=key,
            livemode=parse_mode(body.get("mode")), actor_id=self.staff.public_id,
            request_id=getattr(request, "request_id", ""))
        return Response(counter.to_dict(sale),
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class CounterSaleView(_Base):
    def get(self, request, link_id: str):
        return Response(counter.to_dict(self.sale(link_id)))


class CounterSaleCancelView(_Base):
    def post(self, request, link_id: str):
        sale = counter.cancel(self.sale(link_id), actor_id=self.staff.public_id,
                              request_id=getattr(request, "request_id", ""))
        return Response(counter.to_dict(sale))
