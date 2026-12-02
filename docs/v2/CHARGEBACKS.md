# Chargebacks (v2, Sprint 3)

A shopper who disputes a card payment at their bank gets the money back, and the bank takes
it from the merchant through the card network. The merchant then accepts, or challenges
with evidence, and the bank decides. With the bank sandbox ([BANK.md](BANK.md)) the whole
loop can be shown live: the shopper's statement, the network messages, the merchant's
dashboard and the ledger all move together.

```
shopper (bank app) --Dispute S$45.90, "never arrived"--> SecurePay Bank (issuer)
    bank: dispute credit +S$45.90 now, case opened
    bank --0422 chargeback, DE 25 1301--> switch --> acquirer: dispute dp_..., needs_response
gateway worker --GET /sim/disputes/events--> acquirer
    gateway: Dispute needs_response; ledger: available -S$45.90 -S$15 fee; webhook dispute.created
merchant (dashboard) --Challenge, with evidence--> gateway --respond--> acquirer
    acquirer --0620 "RP" + evidence (DE 72)--> switch --> bank: "The shop answered"
shopper (bank app) reads the answer:
    "The shop is right"  --0622 "WN"--> acquirer: won   -> bank takes the credit back,
                                                          gateway: available +S$45.90
    "Keep my dispute"    --0622 "LS"--> acquirer: lost  -> the shopper keeps it
merchant "Accept" instead: --0620 "AC"--> bank: closed for the shopper; gateway: lost
```

| Part | Where | What it does |
| --- | --- | --- |
| Shopper | Simulator `apps/bank/disputes.py`, `/bank/api/disputes` | Disputes a posted card payment, gets a dispute credit at once, reads the shop's answer and decides |
| Network | `apps/network/iso.py`, `nodes.py`, `transport.py` | Issuer-originated messages (MTI ending in 2) go from the issuer through the switch to the acquirer's new `net/acquirer` endpoint. NETWORK-CONTRACT.md section 12 |
| Acquirer | Simulator `apps/disputes` (`/sim/disputes`) | Records the dispute against the authorisation, keeps a feed of every change, sends the merchant's answer to the bank, and moves the simulator's own ledger (`chargeback`, `represent`) |
| Gateway | `apps/disputes` | The worker reads the feed every 10 seconds (`sync_disputes`) and applies it; the ledger entries, webhooks and audit entries are written in the same transaction |
| Dashboard | **Disputes** page; **Dispute** section on a payment | Merchant operators accept or challenge; administrators see every merchant's, read-only |
| Bank site | `Banking.tsx` | **Dispute** on a posted card payment, the reason form, and a **Disputes** box with the shop's answer and the two buttons |
| Webhooks | `dispute.created`, `dispute.updated`, `dispute.closed` | `data.object` is the Dispute (`contracts/schemas/dispute.schema.json`) |

## Rules

At the bank (the issuer):

- Only a **posted** card payment can be disputed. A payment on hold is not taken yet; the
  shop can still cancel it.
- **Once** per payment, within **120 days** of being posted.
- The amount is what was paid **less what the shop already refunded**.
- **Liability shift:** a payment approved with the bank's own 3-D Secure code
  ([THREE-DS.md](THREE-DS.md)) cannot be disputed as fraud, because the shopper proved it was
  them. The form greys that reason out; the other reasons are still allowed.
- The credit is given at once and the chargeback sent in the same step; if the network does
  not answer, nothing is opened and the shopper is asked to try again.
- If the shop wins, the credit is taken back as a **Dispute closed for the shop** line. The
  balance can go below zero in the sandbox.

At the gateway (`GATEWAY_RULES`; the fee and the deadline are proposed values, to be confirmed by Fifa):

| Rule | Value | Why |
| --- | --- | --- |
| `DISPUTE_FEE_CENTS` | 1500 (S$15) | Charged when the dispute opens and kept whatever the outcome, as Stripe does. Real fees are about S$15 to S$25 |
| `DISPUTE_RESPONSE_DAYS` | 7 | Real networks give 20 to 30 days; 7 fits a demo week, like `RESERVE_HOLD_DAYS`. After it, the worker accepts the dispute for the merchant (`responded_by: system`) |
| `DISPUTE_SYNC_SECONDS` | 10 | How often the worker reads the acquirer's feed |

- A disputed payment **cannot be refunded** (`409 payment_disputed`): the bank already gave
  the money back. Its `refundable_amount` is 0. The acquirer refuses one too
  (`authorisation_disputed`), in case the gateway has not read the feed yet.
- A challenge needs **20 to 1,000 characters** of evidence: the delivery date, a tracking
  number, who signed for it.
- `apply` is the only place a dispute changes, and it only moves forward
  (`needs_response` -> `under_review` -> `won` | `lost`). The feed and the reply to the
  merchant's answer can arrive in any order or twice; the books move once (one ledger entry
  per kind and dispute).
- Test and live disputes are kept apart like payments: a dispute is in its payment's mode.

## Ledger

| When | Lines |
| --- | --- |
| Opened | `merchant_available` + amount, `network_clearing` − amount; `merchant_available` + fee, `fee_revenue` − fee |
| Won | `network_clearing` + amount, `merchant_available` − amount (the fee stays) |
| Lost | nothing more |

The available balance can go below zero, as at a real processor, until new captures cover it.

## Demo

Needs the bank sandbox account from [BANK.md](BANK.md) slice 2.

1. Pay S$45.90 at the demo shop with the bank account's card and capture it in the dashboard.
   The bank shows it **Posted**.
2. In the bank app, choose **Dispute** on that line, pick **I paid but never got it** and
   send. A **Dispute credit** of S$45.90 appears and the balance is back to where it was.
3. Within 10 seconds the dashboard's **Disputes** page shows it as **Needs your answer**, and
   **Balance** shows S$45.90 plus the S$15 fee taken from the available balance.
4. Open it, choose **Challenge**, type the evidence and send. It is **Bank deciding**.
5. Back in the bank app, the **Disputes** box shows the shop's answer. Choose **The shop is
   right**: the bank takes the S$45.90 back, and the dashboard shows **Won** with the money
   back in the available balance (the fee is not).

Show the liability shift with a payment over S$500 (approved with the code from the bank
app's **Messages**): its dispute form does not offer **I didn't make this payment**.

## Tried locally

On 2 Dec 2026 I ran the simulator as three separate processes (acquirer, switch, issuer)
wired as in Compose, with signed messages between them:

| Step | Result |
| --- | --- |
| Pay S$45.90 with a new bank account's card, capture | Approved through acquirer, switch, issuer |
| Dispute it in the bank API | `201`, balance back to S$1,000.00; the acquirer's feed has `dispute.created`, S$45.90 |
| Challenge with evidence | `under_review`, the answer crossed acquirer, switch, issuer; the bank shows `shop_answered` with the evidence |
| The shopper says the shop is right | Balance S$954.10, `resolved_for_shop`; the acquirer's dispute `won`; feed created, updated, closed |

## Limits

- **One round.** Real disputes can go to pre-arbitration and arbitration; here the shopper's
  decision is final.
- **The shopper decides.** A real issuer reviews the evidence itself; letting the shopper
  choose makes both outcomes easy to show.
- **No merchant API yet.** Merchants answer in the dashboard and get the webhooks; a
  `/v1/disputes` API (and the SDK) is a follow-up.
- **Not a fraud label yet.** A fraud chargeback is a strong label for the learning loop
  ([LEARNING-LOOP.md](LEARNING-LOOP.md)); feeding it in is a follow-up.
- **The bank's decision has no deadline.** A challenged dispute waits for the shopper.
