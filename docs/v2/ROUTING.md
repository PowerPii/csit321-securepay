# Routing: the Stripe sandbox as a second acquirer (v2, Sprint 3)

Until now every payment crossed one acquirer: the SecurePay Network (acquirer, switch,
bank). Routing adds a second one, the **Stripe sandbox** (Stripe's test mode), and decides
per payment which one takes it. With the self-healing network (SELF-HEALING.md) this gives
two answers to an outage: our own network heals itself, and the gateway can also send new
payments around it.

## What decides the acquirer

The choice is made once, just before the authorisation is sent
(`gateway/apps/routing/service.py`), and kept on the payment:

| Field | Meaning |
| --- | --- |
| `acquirer` | `securepay` (default) or `stripe` |
| `acquirer_method` | the Stripe test payment method that stood in for the card, e.g. `pm_card_visa` |
| `route_reason` | `policy` or `failover_acquirer_down` / `failover_switch_down` |

Capture, cancel, refunds and recovery always go to the same acquirer as the
authorisation. A payment is never sent to both: if the SecurePay network gives no answer,
reconciliation settles it there, because sending it to Stripe as well could charge the
shopper twice.

An administrator picks the policy on the dashboard (**Admin > Network health > Routing**,
`GET/PUT /internal/routing`, audited as `routing.policy_changed`):

| Policy | What happens |
| --- | --- |
| SecurePay only | Every payment goes through the SecurePay Network. |
| Fail over to Stripe (default) | The SecurePay Network, unless the watchdog's latest echo test (at most 30 s old) found the **acquirer or the switch** down; then the Stripe sandbox. A down **bank** alone stays with us: the switch stands in for it (stand-in processing). |
| Stripe first | Every card the Stripe sandbox can take goes there. For demos. |

The first policy comes from `ROUTING_DEFAULT_MODE` (default `failover`). Whatever the
policy, nothing goes to Stripe without a test-mode key (`sk_test_...`). A live key
(`sk_live_...`) counts as no key, so real money can never move.

## Which cards can go to Stripe

Card numbers never go to Stripe. Stripe asks integrations to test with its own test
payment methods rather than card numbers, so each of our test cards that has a Stripe
twin with the same behaviour is sent as that twin (`gateway/apps/routing/cards.py`):

| Our test card | Sent to Stripe as | Result |
| --- | --- | --- |
| 4242 4242 4242 4242, demo range 4242 4200... | `pm_card_visa` | approved |
| 5555 5555 5555 4444, demo range 5555 5500... | `pm_card_mastercard` | approved |
| 4000 0000 0000 9995, demo range 4000 0099... | `pm_card_visa_chargeDeclinedInsufficientFunds` | declined, insufficient funds |
| 4000 0000 0000 0002 | `pm_card_visa_chargeDeclined` | declined |
| any of the above, expired | `pm_card_chargeDeclinedExpiredCard` | declined, expired card |

Always on our network: the lost-reply and slow test cards (that behaviour only exists in
our simulator), 3-D Secure cards (the proof comes from SecurePay Bank), cards issued by
SecurePay Bank (4571 20) and its debit cards (4571 30), saved cards paying by network
token, the red team's synthetic shopper banks (51BB BB00), and amounts under S$0.50.
Screening, the Verify step and the ledger are the same for both acquirers.

## How the gateway talks to Stripe

`gateway/apps/routing/stripe.py` uses Stripe's REST API with httpx (no SDK), pinned to API
version `2025-08-27.basil`, and turns each reply into the same answer the simulator gives,
so checkout, settlement, refunds and reconciliation need no Stripe-specific code:

| Our operation | Stripe request |
| --- | --- |
| authorise | `POST /v1/payment_intents` (SGD, `capture_method=manual`, `confirm=true`, the test payment method) |
| capture | `POST /v1/payment_intents/{id}/capture` (`amount_to_capture`) |
| cancel | `POST /v1/payment_intents/{id}/cancel` |
| refund | `POST /v1/refunds` (`payment_intent`, `amount`) |

Every request carries our operation ID as its `Idempotency-Key`. A lost reply is
recovered by reconciliation sending the identical request again with the same key: Stripe
answers with the result it saved the first time, for 24 hours. (Unlike the simulator's
status query, a request Stripe never received is carried out then. That is what the
shopper asked for in the first place.) After 23 hours the operation is escalated to an
administrator like any other unresolved one.

Answers: `requires_capture` is approved; a card error (HTTP 402) is declined with Stripe's
decline code; timeouts, connection errors, 409, 429 and 5xx are "no answer" (unresolved,
settled by reconciliation); 400 to 404 mean Stripe did nothing, so an authorisation is
"not processed" and the shopper can pay again. The evidence kept on each operation is a
small record (IDs and statuses, `"acquirer": "stripe"`), never card data. The operation's
reference is the PaymentIntent, charge or refund ID.

The dashboard's payment detail shows an **Acquirer** section for a Stripe payment: why it
went there and its PaymentIntent ID.

## Setting it up (staging only, from 18 Dec 2026)

Staging only: production keeps no Stripe key and its gateway has no outbound network.
On staging the gateway and its worker get the `stripe_secret_key` secret and outbound
HTTPS (`deploy/compose.staging.yaml`). `staging-deploy.sh` creates an empty key file
when there is none, which keeps routing off.

1. Get the key from the team password manager (Stripe dashboard, sandbox, Developers >
   API keys > Secret key, `sk_test_...`).
2. On the server, paste it into the staging secrets folder. The key is not echoed and
   does not land in the shell history:

   ```bash
   read -rsp "Stripe test secret key: " k && printf '%s\n' "$k" > ~/securepay-staging/deploy/secrets/stripe_secret_key && chmod 644 ~/securepay-staging/deploy/secrets/stripe_secret_key && unset k && echo saved
   ```

3. Deploy staging as usual (`bash ~/securepay-staging/deploy/staging-deploy.sh`), then
   check the key without moving money:

   ```bash
   cd ~/securepay-staging && docker compose -p securepay-staging -f deploy/compose.prod.yaml -f deploy/compose.staging.yaml exec gateway python manage.py stripe_check
   ```

   It prints `Stripe sandbox OK (test mode). Routing policy: failover.`

4. Try it: on the dashboard choose **Stripe first**, pay with 4242 4242 4242 4242 in the
   demo shop, capture and refund it on the dashboard, and find the same PaymentIntent in
   the Stripe dashboard (Payments, test data). For failover, set **Fail over to Stripe**
   and take the switch down with the chaos drill (`deploy/chaos.sh switch 60` with the
   staging `P=...` from SELF-HEALING.md):
   payments made while it is down show "failed over" on their detail page.

For development without Docker, set `STRIPE_SECRET_KEY` in the environment instead.

## Limits and what comes next

* Money taken through Stripe is booked in our ledger like any other capture; we do not
  read Stripe's own balance or payouts.
* No Stripe webhooks: every answer comes back on the request itself.
* Disputes stay on SecurePay Bank cards only; a Stripe-routed payment cannot be disputed
  in the bank app.
* Possible next steps: route by merchant or by cost, and retry a declined Stripe payment
  on our network when the decline says "try another acquirer".
