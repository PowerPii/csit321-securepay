# Demo walkthrough

A guided tour of the running stack, story by story. It assumes you have followed the [quick start](../README.md#quick-start) and seeded the demo with `bash deploy/demo.sh seed`. Every address below is the local one; on the public server swap `localhost` for the server's domain (see [`deploy/RUNBOOK.md`](../deploy/RUNBOOK.md)).

## Staff dashboard

Open https://gateway.localhost/dashboard/. Sign-in is a password and a 6-digit authenticator code; five failures (wrong password or wrong code) lock the account for 15 minutes and email the account holder (Mailpit). Sessions end after 15 idle minutes. Merchant operators see their own merchant's payments and capture, cancel and refund them; fraud analysts work the review queue across all merchants; administrators see every merchant read-only, approve or reject go-live requests on the Merchants page, read the audit log and re-check escalated operations.

## Paying in the demo shop

Shop at https://shop.localhost and pay with a test card from `contracts/SIMULATOR-CONTRACT.md` section 5 (4242 4242 4242 4242 approves, 4000 0000 0000 0002 declines, 4000 0000 0000 0119 loses the answer).

## Small shop, no IT team (v2)

The answer to the M4 assessor's question: a home baker with no website and no developer takes payments and gets paid. Each step is in the v2 docs named in brackets.

1. **Sign up.** Open https://gateway.localhost/dashboard/register and give a name, an email address and a password. Open the confirmation link from Mailpit; the account is in test mode straight away, with no administrator to wait for ([`v2/SIGN-UP.md`](v2/SIGN-UP.md)).
2. **Checklist.** Sign in as for any staff account. Home (the simple view: Home, Payment links, Payments, Balance and payouts, Disputes) shows the getting-started checklist: confirm your email (already ticked), make a payment link, pay it once in test mode, share it, go live ([`v2/SIMPLE-VIEW.md`](v2/SIMPLE-VIEW.md)).
3. **Make a link.** Payment links, New payment link: an item name and a price, say "Banana cake" at S$18.00. Copy the link or download its QR code ([`v2/PAYMENT-LINKS.md`](v2/PAYMENT-LINKS.md)).
4. **Pay by card.** Open the link, Continue to payment, and pay with test card 4242 4242 4242 4242. The thank-you page follows, the worker captures the payment for the shop, and a "[Test] You got paid" email arrives in Mailpit.
5. **Pay by Scan and Pay.** Open https://bank.localhost, **Open an account** (it starts with S$1,000). Open the link again, pick **PayNow** and **Show PayNow QR**. In the Kopi Bank app tap **Pay**, then **Scan and Pay**, and scan the code (or upload a picture of it, or use **Open Kopi Bank** on the same device), check the shop and amount, and tap **Pay**. The checkout shows the result within a few seconds, and the bank's statement shows "PayNow to" the shop ([`v2/PAYNOW.md`](v2/PAYNOW.md), [`v2/BANK.md`](v2/BANK.md)).
6. **Go live as a personal seller.** In Kopi Bank, open a **Personal** account in the seller's own name. On the dashboard's **Go live** page, choose to sell as yourself, **Continue with Singpass** (simulated: type what Myinfo would return, after the notice and consent), then give the Kopi Bank account, which must be in the same name, and send the request. Sign in as the administrator and approve it on the Merchants page; the seller gets a "you are live" email. A personal seller can take up to S$2,000 a calendar month, sells with links and QR codes only (no API keys or webhooks), and each payment waits 7 days before it can be paid out ([`v2/SIGN-UP.md`](v2/SIGN-UP.md)).
7. **Automatic payout.** Once a day after 9 am Singapore time the worker pays each seller's available balance to its confirmed Kopi Bank account; `docker compose -f deploy/compose.yaml exec gateway python manage.py auto_payouts --any-hour` makes today's payouts at once. The payout shows on the Balance page with a reference, and the same credit appears in the bank's Activity. Because a personal seller's payments wait 7 days, a payment made today is held back (the Balance page says until when); to show a payout on the day, run steps 1 to 5 as a business seller and add a **Business** Kopi Bank account under **Payouts go to** on the Balance page (**Check and save**); a business seller's money does not wait ([`v2/LEDGER.md`](v2/LEDGER.md)). **Balance > Monthly statements** downloads the month's PDF ([`v2/STATEMENTS.md`](v2/STATEMENTS.md)).
8. **Refund from the simple view.** On Home or the Payments page, press **Refund** on a paid payment, enter all or part of the amount and confirm. The shopper gets a refund receipt (RF-...) by email; a Scan and Pay refund goes back to the Kopi Bank account as "PayNow refund:" the shop.

## Fraud screening (stories S2 and S3)

An order over S$500, or the email `review@example.com`, asks for a 6-digit code, which arrives in Mailpit at https://mail.localhost; three wrong codes block the payment. Card 4000 0000 0000 0101 or the email `blocked@example.com` is blocked, and so is a sixth attempt on one card within 10 minutes. Screening decisions, with score, reasons, features and versions, are on each payment's page in the dashboard; blocked and verified attempts are in the fraud review queue, where analysts record a finding (confirmed fraud, false positive or inconclusive) without changing the payment.

## Running the trained fraud model

Out of the box the gateway runs the stub model (score 0, the rules decide). To run the trained HistGradientBoosting model, copy its folder `hgb-fs02-2026-11-13` (team folder `02-research/gateway-model/`, or rebuild it with `research/training/train_gateway_model.py`) into `gateway/apps/risk/model_artifacts/`, then `echo RISK_MODEL_VERSION=hgb-fs02-2026-11-13 > deploy/.env` and `docker compose -f deploy/compose.yaml up -d gateway`. A score of 0.11 or more asks for a verification code and 0.22 or more blocks (`model_score_medium` / `model_score_high` in the decision). `docker compose -f deploy/compose.yaml exec gateway python manage.py loadtest_screening` checks the 200 ms p95 target at 20 screenings a second. Details and limits: `gateway/apps/risk/model_artifacts/README.md`, `research/evaluation/hgb-fs02-2026-11-13.md`.

## Webhooks, capture and cancel (story S1)

The gateway worker sends the shop a signed webhook for each status change; the shop confirms it with a signed `GET` before marking the order paid. To ship (capture) or cancel an order, as the merchant in demo story S1, sign in to the dashboard as the merchant operator and use Capture or Cancel authorisation on the payment's page, or:

```bash
docker compose -f deploy/compose.yaml exec merchant python manage.py settle_order capture ORD-1001
docker compose -f deploy/compose.yaml exec merchant python manage.py settle_order cancel ORD-1002
```

(or select the payment in the shop's Django admin and use the Capture / Cancel actions).

## Refunds (story S6)

Each refund reserves its amount under a lock on the payment, so refunds that together exceed the captured amount cannot both go through, even at the same moment. In the dashboard, use Refund on a captured payment (try the same refund in two tabs at once); or:

```bash
docker compose -f deploy/compose.yaml exec merchant python manage.py settle_order refund ORD-1001 --amount 500 --reason "One item returned"
```

## Lost answers and reconciliation (story S4)

Pay with 4000 0000 0000 0119 (the bank approves but the answer is lost) or 4000 0000 0000 0127 (the answer comes too late). After 10 seconds the checkout page says "We're confirming your payment" and the payment is Unresolved. The gateway worker then asks the simulator about the same operation ID, 30 seconds later and then at 1, 2, 5, 10 and 20 minutes; the first check finds the approval, the payment becomes Authorised without a second charge, and the page updates itself. Card 4000 0000 0000 0135 loses the request instead: the check finds no record, retires the ID, and the payment ends Declined (`not_processed`). An operation still without an answer after the sixth check is escalated; administrators find it with the "Escalated operations" tile on the dashboard's payments page and use "Re-check with the simulator" on the payment. Nobody can set an outcome by hand.

## Receipts and guest status

Every authorised payment gets an emailed receipt (Mailpit) with its reference and a link to https://gateway.localhost/guest/status?ref=SP-.... The link only fills in the reference: the guest also enters the email they paid with, receives a 6-digit code, and then sees that one payment, read-only, for 15 minutes. The reply is the same whether or not the details match, and three wrong codes lock the check for 15 minutes.

## Password reset and developer sign-up

"Forgot your password?" on the dashboard sign-in page emails a reset link (Mailpit) that works once, for 30 minutes; staff confirm the new password with their authenticator code, and every session of the account ends. New merchants sign up at https://gateway.localhost/dashboard/register (name, email and password; a business can add its UEN now or later) and confirm their email from the link; the account is then in test mode at once ([`v2/SIGN-UP.md`](v2/SIGN-UP.md)). A developer turns on Developer tools in the sidebar, generates the test key and webhook signing secret on the API keys page (shown once), and submits a webhook address for an administrator to approve. Live mode waits for one go-live request (Kopi Bank account, and a UEN or Singpass), which an administrator approves or rejects with a reason on the Merchants page; until then every live call answers `409 merchant_not_live`. A sign-up made before v2 that is still pending keeps the old flow, where an administrator approves the account itself.

## Simulator fault controls

See `contracts/SIMULATOR-CONTRACT.md` section 8. With `SIM_TEST_CONTROLS=1` (the Compose default; set it to 0 in a demo where nobody should inject faults) the simulator accepts fault rules at `https://simulator.localhost/sim/faults` with the test-control key in `deploy/secrets/simulator_test_control_key`, which the gateway never holds. For example, lose the reply to the next capture and also send two signed notifications 12 seconds later:

```bash
KEY=$(cat deploy/secrets/simulator_test_control_key)
curl -s https://simulator.localhost/sim/faults -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"match": {"operation_type": "capture"}, "action": "drop_response", "remaining": 1}'
curl -s https://simulator.localhost/sim/faults -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"match": {"operation_type": "capture"}, "action": "notify", "delay_ms": 12000, "copies": 2, "remaining": 1}'
curl -s -X DELETE https://simulator.localhost/sim/faults -H "Authorization: Bearer $KEY"   # clear all rules
```

## Status page, privacy and terms

https://www.securepaysg.me/status shows each part of the live service (payments API and checkout, database and card vault, the worker for webhooks, emails and checks, card network, payouts, Kopi Bank, and the Volt & Co. shop) with 90 days of daily uptime and the incidents of the last two weeks. The data comes from https://gateway.securepaysg.me/status.json, which the worker refreshes every 5 minutes; nobody posts incidents by hand. Locally the data is at https://gateway.localhost/status.json. The privacy policy (/privacy, linked from the checkout's privacy notice) and terms of use (/terms) are in the website footer.

## API reference and SDK

https://www.securepaysg.me/developers/api/explorer is the interactive reference built from the public OpenAPI file (`frontend/website/public/openapi/`). The Node.js SDK is on npm as `securepaysg` (`npm install securepaysg`); `sdk/node/scripts/live-check.mjs` runs a 14-step check through it (two payments paid with fresh demo-range test cards, then capture, refund and cancel) against a gateway you point it at; with `MAILPIT_URL` set it adds a 15th step, a verification-required checkout whose code it reads from the inbox. `sdk/node/scripts/recovery-demo.mjs` is the recovery drill for the examiners: each step in a new process, it loses the reply to a create, restarts and recovers the same payment, pays through a verification step-up, loses the reply to a partial refund, restarts and recovers the same refund, and has a webhook handler receive one signed event twice. Use a test merchant only.

## More

- Automated cross-service tests for S1-S6, receipts, guest status and fault controls: [`tests/integration/README.md`](../tests/integration/README.md).
- The full list of test cards: `contracts/SIMULATOR-CONTRACT.md` section 5.
- Before a live demo: [`docs/DEMO-DAY.md`](DEMO-DAY.md).
