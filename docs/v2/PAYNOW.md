# Simulated PayNow (v2)

Started 17 Dec 2026, after the M4 demo, as part of the small-merchant revision: shoppers in
Singapore expect to pay by PayNow. This is a **simulation inside the Kopi Bank sandbox**
([BANK.md](BANK.md)). Nothing here talks to real PayNow, NETS, SGQR or a real bank, and no
official PayNow logo or artwork is used. Since 18 Dec 2026 the QR is an SGQR-format PayNow
code that Kopi Bank's **Scan and Pay** reads ([BANK.md](BANK.md), slice 4).

## What the shopper sees

1. At checkout (SGD payments only) the shopper picks **PayNow** instead of **Card**, gives an
   email if the shop needs one and agrees to the privacy notice, then taps **Show PayNow QR**.
2. The page shows the QR only, with a small **Open Kopi Bank** link for a shopper paying on the
   phone they bank on. The QR holds the bank's `qr_payload`: an SGQR PayNow code to SecurePay's
   collecting UEN for this exact amount, with the payment's reference, not editable.
3. In the Kopi Bank app the shopper taps **Pay**, then **Scan and Pay**, and scans the code (or
   uploads a picture of it). The app shows the shop, amount and reference; **Pay** takes the
   money at once (statement line "PayNow to <shop>", type PayNow). The older
   `bank.<domain>/paynow#pnr_...` page still works for links made before.
4. The checkout asks the gateway every 4 seconds. Once the bank says paid, the payment goes
   ahead and the page shows the result. **Pay by card instead** closes the QR; if the shopper
   had already paid, the payment goes ahead with PayNow instead.

## How it works

| Step | Where | What happens |
| --- | --- | --- |
| QR | `POST /checkout/{id}/paynow` | The gateway asks the bank for a request (`POST /sim/bank/paynow`, signed, gateway only): one live request per payment, ending with the checkout. Payment gets `payment_method=paynow` |
| Pay | `POST bank.<domain>/api/paynow/{request_id}/pay` | The signed-in account pays once (a double tap pays once); not enough money, expired or cancelled are refused |
| Finish | `POST /checkout/{id}/paynow/check` (and the worker) | Paid: the payment is screened, then authorised with `{"paynow": {"request_id"}}` instead of a card. The bank approves only a paid, unused request for the same payment, amount and merchant, once |
| After | as for cards | The payment is AUTHORISED and the shop captures it. Captures post to the ledger and send the "You got paid" email; cancels, the 7-day expiry and refunds pay the shopper back by PayNow ("PayNow refund: <shop>") |

Screening runs once, after the bank says paid. A Verify outcome goes ahead (the bank approved
the shopper, as 3-D Secure would) and is recorded in the audit log. A Block, a decline or a
checkout that ends after paying gives the money back (`POST /sim/bank/paynow/{id}/return`);
the worker job `finish_paynow` retries that if the bank was down, and finishes payments whose
page was closed after paying. A card cannot pay while a QR is open (`409 paynow_in_progress`).

Receipts, the paid email and the staff payment rows say **PayNow (Kopi Bank, simulated)**
where a card payment shows the card. The merchant API shows `card: null` for these payments.

## Where the code is

| Part | Files |
| --- | --- |
| Bank | `simulator/apps/bank/paynow.py`, `models.py` (`PayNowRequest`), `views.py`, `public_views.py`; authorise in `simulator/apps/operations/service.py` |
| Contract | `contracts/openapi/simulator.yaml` (`/sim/bank/paynow*`, `AuthoriseRequest.paynow`), `contracts/schemas/simulator-operation.schema.json` (`paynow_not_paid`) |
| Gateway | `gateway/apps/checkout/paynow.py`, `processor.authorise_paynow`, migration `payments/0015_v2_paynow` |
| Pages | `frontend/checkout/src/checkout/PayNowPay.tsx`, `frontend/bank/src/PayNow.tsx` |
| Tests | `simulator/apps/bank/test_paynow.py`, `gateway/apps/checkout/test_paynow.py`, `frontend/checkout/src/PayNow.test.tsx`, `frontend/bank/src/PayNow.test.tsx` |

## Demo

1. Open a demo shop checkout in SGD and pick **PayNow**.
2. In another window, sign in to Kopi Bank (bank.<domain>) with a sandbox account that has
   money, open the QR link and tap **Pay**.
3. The checkout shows **Payment successful** within a few seconds. The bank statement shows
   the PayNow line; the shop captures it as usual and gets the "You got paid" email.
