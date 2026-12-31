# Take payment (v2, small-merchant revision)

Started 31 Dec 2026. At the M4 demo the assessor said the product was heading the right way but
was not friendly for a small Singapore shop with no IT team. [Payment links](PAYMENT-LINKS.md)
answered that for selling online. **Take payment** answers it for selling in person: the shop's
own phone is the till.

1. The seller types an amount (and, if they like, what it is for).
2. The dashboard shows a QR code. The shopper scans it with their phone camera and pays by
   PayNow or card on the usual hosted checkout.
3. The seller's screen changes to **Paid** by itself.

It is not a full point-of-sale system: there is no card machine, stock list or cash drawer.

## How it works

A sale is a `PaymentLink` with `kind="counter"`, so checkout, 3-D Secure, fraud screening,
PayNow, fees and the worker's automatic capture are the ones payment links already use.

| Step | Where |
| --- | --- |
| Make the sale | `POST /internal/counter-sales {amount, note?, mode?}` with an `Idempotency-Key` |
| Shopper scans | `/pay/l/<token>`, then `POST /checkout/links/<token>/start`, as for a link |
| Seller's screen | `GET /internal/counter-sales/{id}`, asked every 2 seconds |
| Cancel | `POST /internal/counter-sales/{id}/cancel` |

Rules are in `gateway/apps/links/counter.py`, the API in `apps/internal/views/counter.py`, the
page in `frontend/dashboard/src/routes/TakePayment.tsx`. Merchant operators only, own merchant only.

## What the seller sees

| Status | Meaning |
| --- | --- |
| `waiting` | The QR is showing. After a declined card it says so, and the same code works again |
| `paying` | A shopper has the checkout open, or the payment is being processed |
| `checking` | The bank has not answered (payment Unresolved). Not paid yet, so don't hand over goods |
| `paid` | Authorised or captured |
| `expired`, `cancelled` | No money was taken |

The status comes from the payment, never from the shopper's phone, so a screenshot of a paid
page proves nothing.

## Rules

- **Paid once.** `start` locks the sale row, so people who scan at the same moment get the same
  checkout, not two payments. Once a checkout has somebody's details in it, another scan is
  refused (`409 counter_sale_in_use`), so nobody can see or use another shopper's card.
- **It ends.** The code can be scanned for `COUNTER_SALE_MINUTES` (15, a default the team can
  change), and a shopper who scanned in time then has the same number of minutes to pay.
- **Cancel** ends the shopper's open checkout and any PayNow QR. It is refused once the payment
  is with the bank (`409 counter_sale_in_progress`) or paid (`409 counter_sale_paid`: refund it).
  If the shopper paid the PayNow QR just before, the sale shows `paid`.
- Amount limits, the merchant's own limit and the personal seller's monthly cap apply as usual.

## Known limits

- The seller's phone needs an internet connection.
- The shopper scans a web page and then picks PayNow, so PayNow takes two steps. Showing the
  PayNow code directly on the seller's screen would make it one, and is a possible next step.

## Tests

`gateway/apps/links/test_counter.py`, `frontend/dashboard/src/TakePayment.test.tsx`.
