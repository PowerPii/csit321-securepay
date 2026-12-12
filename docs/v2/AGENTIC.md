# Agentic payments: an AI agent pays under the shopper's mandate (v2, Sprint 3, optional)

An AI agent that shops for someone needs to pay. Handing it a card number is unsafe: the
agent could spend any amount, anywhere, and the shopper finds out on their statement. With
this feature the shopper gives the agent a **mandate**: one shop, one saved card, an amount
per payment, a total, and an end date. The shopper approves those terms with their
passkey. The agent signs every payment with **its own key**. SecurePay checks each signed
request against the mandate before anything reaches the card network, and refuses
anything outside it.

Demo story (the roadmap's "S$50 mandate, S$80 refused"):

1. On the laptop: `python agent/agent.py keygen`. It prints the agent's public key.
2. As Jane, on **My account → AI agents**, paste the key, choose **Volt & Co.**, her
   saved card, **S$50.00** per payment and **S$50.00** in total, and approve with her
   passkey. The page shows the mandate ID (`mdt_...`).
3. `agent.py buy --goal "wireless mouse" ...` orders a mouse. With delivery that is
   S$34.80, which is **paid**. The merchant dashboard shows "Paid by an AI agent".
4. `agent.py buy --sku SPK-01 ...` tries the S$89.00 speaker. SecurePay **refuses** it
   (`mandate_amount_over_limit`). The shop's order stays unpaid and the bank never sees it.
5. `agent.py buy --sku STAND-01 ...` tries S$49.90, which is under the per-payment limit but
   over what is left of the total (S$15.20). It is **refused** too
   (`mandate_total_reached`).
6. Jane's AI agents page lists all three tries: one paid and two refused, each with its
   reason. She presses **Revoke**, and the agent can pay nothing more.

## How it works

```
Shopper (account page)            Gateway                         Agent (laptop script)
  terms + agent's public key ──▶ pending mandate + passkey challenge
  card's passkey signs        ──▶ mandate active
                                                     ◀── GET shop /api/products, POST /api/agent/orders
                                                         (the shop creates a SecurePay payment as usual)
                                  GET /checkout/{cs}  ◀── amount, currency
                                  POST /checkout/{cs}/agent-pay ◀── signed request
                                  signature, freshness, nonce
                                  mandate: active, shop, per payment, total (under a lock)
                                  refused → 403 + AgentAttempt(refused)
                                  allowed → token cryptogram → screening → authorisation
```

### 1. The shopper gives the mandate (`/customer/agents`)

- `GET /customer/agents` lists the shopper's mandates, each with its spend, what is left
  and its last 10 attempts. It also lists the **shops** a mandate may name and the **saved
  cards** it may use. Only shops the shopper has already paid while signed in are offered,
  so a shopper cannot be talked into mandating a shop they never used.
- `POST /customer/agents/options` takes `{agent_name, agent_key, merchant, saved_card,
  per_payment_limit, total_limit, days}`. It saves the terms as a **pending** mandate and
  returns a WebAuthn challenge that offers only the passkey the card is bound to. The
  mandate stores the challenge's SHA-256, so the passkey's answer approves exactly these
  terms.
- `POST /customer/agents/approve {mandate, credential}` checks the answer. The challenge must
  be the mandate's and the passkey must be the card's. The mandate becomes **active**, an
  audit event `customer.mandate_approved` records the terms, and the shopper gets an email.
- `POST /customer/agents/{id}/revoke` ends it. Removing the saved card revokes its
  mandates too. Terms never change after approval: to change them, revoke the mandate and
  give a new one.

Limits are in **SGD cents of the settlement amount**, so a shop that charges in another
currency is held to the same S$ figures. Gateway rules (my defaults, not yet confirmed):
`MANDATE_MAX_TOTAL_CENTS` 100,000 (S$1,000), `MANDATE_MAX_DAYS` 30,
`MANDATES_PER_CUSTOMER` 5 active, `AGENT_SIGNATURE_MAX_AGE_SECONDS` 300.

### 2. Signing

The agent has an Ed25519 key pair. The shopper registers only the public key (32 bytes,
base64url, 43 characters). For each payment the agent signs these lines, joined by `\n`:

```
securepay-agent-payment/v1
<mandate id>          mdt_...
<checkout session>    cs_...
<amount>              smallest unit of the payment currency, as the checkout shows it
<currency>            SGD
<signed_at>           Unix seconds
<nonce>               16-64 chars [A-Za-z0-9_-], new every time
```

and sends `{mandate, amount, currency, signed_at, nonce, signature}` to
`POST /checkout/{session}/agent-pay` (no cookie, no browser).

The gateway checks these in order (`apps/mandates/pay.py`):

| Check | Failure |
|---|---|
| The mandate exists and the signature verifies with its key | 401 `agent_signature_invalid` (the same answer for an unknown mandate, so IDs cannot be probed) |
| `signed_at` is within 5 minutes | 401 `agent_signature_stale` |
| The checkout is still open, and its amount and currency match | 409/410, 400 `amount_mismatch` |
| The nonce is new for this mandate | 409 `agent_nonce_reused` |

A request that fails these checks is not the agent's, so nothing is recorded for the
shopper.

### 3. The mandate decides

Under a row lock on the mandate, so two payments at once cannot both fit into the last of
the total:

| Rule | Refusal (403) |
|---|---|
| Active, not revoked | `mandate_revoked` / `mandate_not_active` |
| Before its end date | `mandate_expired` |
| Its saved card is still saved | `mandate_card_removed` |
| The payment is to the mandate's shop | `mandate_wrong_shop` |
| Not age-restricted (`minimum_age`): only the shopper can prove their age | `mandate_age_restricted` |
| Settlement amount ≤ per-payment limit | `mandate_amount_over_limit` |
| Spent + amount ≤ total | `mandate_total_reached` |

**Spent** is the sum of the agent's paid attempts whose payment is screening, processing,
unresolved, authorised or captured. A decline, a fraud block or an expired checkout gives
the amount back; a refund does not, as with a card's spending limit.

Every refusal is saved as an `AgentAttempt(refused, reason)` and audited as
`payment.agent_refused`. The payment stays `created`, with no card attached, so the shopper
can still pay it themselves.

### 4. Paying

An allowed request pays like a saved card (`docs/v2/NETWORK-TOKENS.md`):

- SecurePay Bank's token service gives a one-time cryptogram for this amount and shop.
- Screening runs on the real card's fingerprint as for any payment. A **Block** stops it. A
  **Verify** goes on, because the shopper approved the mandate with the card's passkey, and
  the audit trail records `payment.verified` with method `agent_mandate`.
- The authorisation carries the network token. The gateway still never holds the card
  number.

The payment records the shopper as its customer. The `AgentAttempt(paid)` links the
payment to the mandate. The merchant dashboard's payment detail shows **Paid by an AI
agent** with the agent's name and the mandate's limits (internal `agent` field). The
public merchant API is unchanged.

## The demo shop and the agent

The demo shop (Volt & Co.) gained a small JSON API for agents (`merchant/apps/shop/agent_api.py`):

- `GET /api/products` returns the catalogue with prices, stock and whether an item is
  age-restricted.
- `POST /api/agent/orders {items: [{sku, quantity}], email, full_name, delivery_address}`
  returns 201 `{order, total, currency, checkout_url}`. It applies the same checks as a
  browser order (stock, at most 10 of an item, delivery details) and the same SecurePay
  payment creation. Agent orders belong to no browser session. The shop never sees the
  mandate.

`agent/agent.py` is the agent:

```
pip install -r agent/requirements.txt
python agent/agent.py keygen
python agent/agent.py buy --shop https://shop.staging.securepaysg.me --mandate mdt_... \
    --goal "wireless mouse" --email jane@example.com --name "Jane Tan" --address "1 Fusionopolis Way"
```

`buy` picks the cheapest in-stock product that matches the goal, and never an
age-restricted one. It orders, reads the checkout, signs and pays, then prints SecurePay's
answer. The private key stays in `agent/agent-key.pem` (git-ignored, mode 600).

## What it is not (limits)

- **The agent is a script, not a language model.** The goal is matched against product
  names. What matters for payments, a key-signed request checked against a passkey-approved
  mandate, does not depend on what decides what to buy. A model could drive `agent.py`
  unchanged.
- **One shop per mandate.** There are no category or per-day limits, and no list of shops.
- **No agent identity check.** Whoever holds the private key is the agent. The shopper
  trusts the key they paste, much like a device they pair. A stolen key can spend only
  inside the mandate, until the shopper revokes it.
- **Not in the merchant API or webhooks.** Merchants see agent payments only on the
  dashboard.
- **Refunds don't restore the total.**

## Files

- Gateway: `apps/mandates` (models, service, signing, pay, views, urls, tests),
  `apps/checkout/views.py` (`AgentPayView`), `apps/checkout/saved_card.py`
  (`screen_and_act` shared), `apps/tokens/service.py` (removing a card revokes its
  mandates), `apps/internal/payment_details.py` (`agent`), passkey purpose
  `approve_mandate` (migration `passkeys/0004`), rules in `config/settings.py`.
- Checkout app (account pages): `src/account/Agents.tsx`, `src/accountApi.ts`,
  `src/Agents.test.tsx`.
- Dashboard: `PaymentDetail.tsx` (**Paid by an AI agent**).
- Demo shop: `apps/shop/agent_api.py`, routes `api/products` and `api/agent/orders`.
- Agent: `agent/agent.py`.
