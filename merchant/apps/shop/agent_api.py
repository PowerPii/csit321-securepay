"""A small JSON API for shopping agents (v2 agentic payments, docs/v2/AGENTIC.md).

Volt & Co. lets an AI agent do what a shopper does in the browser: read the catalogue and
place an order. Paying is not here: the order gets a SecurePay checkout as usual, and the
agent pays it with its own mandate, signed with its own key, at SecurePay. The shop never
sees the mandate or the card, and an agent can place no order a browser could not.

    GET  /api/products        the catalogue, with prices and stock
    POST /api/agent/orders    {items: [{sku, quantity}], email, full_name, delivery_address}
                              -> 201 {order, total, currency, checkout_url}
"""
import json

from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.shop import catalogue, payments, securepay
from apps.shop.models import Order, OrderLine, Product
from apps.shop.views import MAX_QUANTITY, DeliveryForm

AGENT_SESSION = "agent"  # agent orders belong to no browser
MAX_LINES = 5


def _error(status: int, code: str, message: str) -> JsonResponse:
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


@require_GET
def products(request):
    return JsonResponse({"data": [
        {"sku": p.sku, "name": p.name, "price": p.price_cents, "currency": "SGD",
         "category": p.category, "in_stock": p.stock, "age_restricted": bool(p.minimum_age),
         "blurb": p.blurb}
        for p in Product.objects.all()]})


def _items(body) -> list[tuple[Product, int]] | JsonResponse:
    items = body.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_LINES:
        return _error(400, "invalid_items", f"Send 1 to {MAX_LINES} items.")
    wanted: dict[str, int] = {}
    for item in items:
        if (not isinstance(item, dict) or not isinstance(item.get("sku"), str)
                or type(item.get("quantity")) is not int
                or not 1 <= item["quantity"] <= MAX_QUANTITY):
            return _error(400, "invalid_items", f"Each item needs a sku and a quantity from 1 "
                          f"to {MAX_QUANTITY}.")
        wanted[item["sku"]] = wanted.get(item["sku"], 0) + item["quantity"]
    found = {p.sku: p for p in Product.objects.filter(sku__in=wanted)}
    if set(wanted) - set(found):
        return _error(400, "unknown_sku", "Unknown sku: " + ", ".join(sorted(set(wanted) - set(found))))
    short = [sku for sku, qty in wanted.items() if qty > found[sku].stock]
    if short:
        return _error(409, "out_of_stock", "Not enough stock: " + ", ".join(short))
    return [(found[sku], qty) for sku, qty in wanted.items()]


@csrf_exempt  # JSON only: a cross-site form cannot send application/json without CORS
@require_POST
def agent_order(request):
    if request.content_type != "application/json":
        return _error(415, "json_only", "Send JSON.")
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return _error(400, "invalid_json", "Body must be JSON.")
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "Body must be a JSON object.")
    lines = _items(body)
    if isinstance(lines, JsonResponse):
        return lines
    form = DeliveryForm({k: body.get(k) for k in ("email", "full_name", "delivery_address")})
    if not form.is_valid():
        field, errors = next(iter(form.errors.items()))
        return _error(400, "invalid_delivery", f"{field}: {errors[0]}")
    subtotal = sum(p.price_cents * q for p, q in lines)
    shipping = catalogue.shipping_cents(subtotal)
    with transaction.atomic():
        order = Order.objects.create(session_key=AGENT_SESSION, total_cents=subtotal + shipping,
                                     **form.cleaned_data)
        OrderLine.objects.bulk_create([
            OrderLine(order=order, sku=p.sku, name=p.name, unit_price_cents=p.price_cents,
                      quantity=q) for p, q in lines])
        if shipping:
            OrderLine.objects.create(order=order, sku=catalogue.SHIPPING_SKU,
                                     name=catalogue.SHIPPING_NAME, quantity=1,
                                     unit_price_cents=shipping)
    try:
        attempt = payments.start_payment(order)
    except securepay.GatewayError:
        return _error(502, "payment_not_started", "SecurePay could not start the payment. "
                      "Nothing was charged; try again.")
    return JsonResponse({"order": order.reference, "total": order.total_cents,
                         "currency": "SGD", "checkout_url": attempt.checkout_url}, status=201)
