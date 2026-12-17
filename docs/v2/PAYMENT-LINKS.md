# Payment links (v2, small-merchant revision)

At the M4 demo the assessor asked how a small Singapore shop with no website and no IT team
would take payments with SecurePay. Payment links are the first answer: the shop owner makes
a link for an item and a price in the dashboard, then shares the link or its QR code on
WhatsApp, Instagram or a printed card at the stall. Nobody writes any code.

- A link has an **item name**, a **price** in SGD and an optional **description**.
- A link can be **paid many times**. Every shopper who opens it pays separately.
- The shopper pays on the **existing hosted checkout**, so card entry, 3-D Secure, fraud
  screening and the rest of the payment path are the same as for an API payment.
- SecurePay **captures** a link payment for the shop as soon as it is authorised, because the
  shop has no server to call capture.
- The owner can **turn a link off** (and back on). A link is never deleted, so its payments
  keep their history.

## Who does what

```
owner (dashboard) --POST /internal/payment-links--> gateway: makes plink_..., token, QR
owner shares https://<host>/pay/l/<token> (or the QR code)

shopper opens /pay/l/<token>  (checkout SPA, LinkPage)
  --GET  /checkout/links/<token>        --> item, price, shop name. Creates nothing.
  --POST /checkout/links/<token>/start  --> new payment + checkout session (same as v1 create)
  --> /pay/<session_id>  (the usual hosted checkout)
  --> Approved page returns to /pay/l/<token>?payment_id=pay_...  --> "Thank you" page

worker job capture_link_payments --> captures AUTHORISED link payments (settlement.start CAPTURE)
```

| Part | Where | What it does |
| --- | --- | --- |
| Model | `apps/links` | `PaymentLink` (merchant, mode, name, description, amount, active, token) and `LinkPayment` (which payment came from which link). `Payment` itself is unchanged |
| Public API | `apps/links/views.py`, `/checkout/links/` | Read a link; start a payment on it. No sign-in, JSON only, rate-limited like the rest of checkout |
| Staff API | `apps/internal/views/links.py`, `/internal/payment-links` | List, create (needs `Idempotency-Key`), read with QR code, turn on or off. Merchant operators only, scoped to their own merchant |
| Worker | `run_worker` job `capture_link_payments` | Captures authorised link payments through settlement, so the ledger, outbox and webhooks see a normal capture |
| Checkout | `frontend/checkout/src/LinkPage.tsx` | The page shoppers see at `/pay/l/<token>`, and the thank-you page after paying |
| Dashboard | **Payment links** page | Make a link, copy it, download the QR code, see how many times it was paid, turn it off |

## Rules

- **Price:** `GATEWAY_RULES["MIN_AMOUNT_CENTS"]` to `GATEWAY_RULES["MAX_AMOUNT_CENTS"]`
  (S$0.50 to S$10,000). The merchant's own limit is checked again when a payment starts, as
  for any payment (`422 amount_above_merchant_limit`).
- **Item name:** 1 to 100 characters; description up to 200.
- **Mode:** a link is made in test or live mode, from the dashboard's mode switch, and its
  payments are in the same mode.
- **Who can make links:** merchant operators of an approved merchant
  (`409 merchant_not_approved` otherwise). Administrators and fraud analysts get `403`.
- **Turned-off link, or suspended merchant:** the page says the shop isn't taking payments on
  this link, and `start` answers `409 payment_link_inactive`.
- **Token:** 12 random base62 characters. The link's `plink_` id is never in the shared
  address, and the shared address can't be used to reach the staff API.
- **Thank-you page:** shows "paid" only for a payment that came from this link
  (`?payment_id=` for any other payment is ignored).

## Known limits

- **Quantity:** a link sells one item at its price. A shopper who wants two pays twice, or
  the owner makes a link for the bundle.
- **Unpaid payments:** every press of "Continue to payment" starts a new payment. A shopper who
  leaves without paying leaves a payment that expires like any other unpaid checkout. The
  dashboard's "Paid" column counts only authorised and captured payments.
- **Order reference:** the checkout shows the link's `plink_` id as the order reference.

## Tests

- `gateway/apps/links/tests.py`: create, idempotency, validation, roles, cross-merchant
  `404`, public read, start, thank-you check, worker capture, turning off, merchant limit.
- `frontend/checkout/src/LinkPage.test.tsx` and `format.test.ts`: the shopper's page.
- `frontend/dashboard/src/PaymentLinks.test.tsx`: the owner's page.
