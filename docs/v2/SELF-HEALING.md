# Self-healing and chaos drills (v2, Sprint 3)

Parts of a card network fail: a bank's systems go down, a switch restarts, a connection
drops. Real networks keep taking payments anyway and put everything right afterwards. Ours
now does the same, with no person involved, and we can prove it by **taking a node down on
purpose during real payments** (a chaos drill).

Roadmap demo moment: *"Kill the issuer live; every payment still ends in a final state."*

## What heals, and how

| What fails | What payments see | How it heals |
| --- | --- | --- |
| **SecurePay Bank** (issuer) | Card payments up to S$100 are **approved by the switch for the bank** (stand-in). Bigger ones, 3-D Secure and saved-card (token) payments are declined `issuer_unavailable` at once. Captures, cancels and refunds are **accepted and held**. | When the bank answers again, the switch sends it a `0120` advice for every stand-in approval (the bank puts the hold on the account) and then the held captures, cancels and refunds, **in order**. |
| **SecurePay Switch** | Card payments are declined `issuer_unavailable` at once (only the switch can stand in). Captures, cancels and refunds are **held by the acquirer**. | When the switch answers again, the acquirer delivers what it held, in order. |
| **The acquirer** (the simulator itself) | The gateway gets no answer: the payment is `unresolved`, never charged twice. | Reconciliation (since v1) asks about the same operation ID until the simulator answers, and settles each payment. |

And for all three: **a node that is down is not waited for.** The first failure marks the
link down; for the next 5 seconds the node before it answers at once instead of after a
3-second timeout, then tries again (a probe). Shoppers get an answer quickly either way.

**Stand-in limits** (the switch, `SIM_STANDIN_*`): at most S$100.00 a payment, at most 2
stand-in approvals per card in 24 hours, never for a payment with a 3-D Secure proof or a
network-token cryptogram (only the bank can check those), and the card number must pass
Luhn and the card must not be expired. This is how Visa's Stand-In Processing (STIP) and
Mastercard's Stand-In work: the network approves low-risk payments with limits the bank
sets, and the bank accepts the advice afterwards, even if it takes the account past its
balance (the payment went through, so the money is owed).

**The order is kept.** Held messages are delivered oldest first by one sender per link. While
anything is still held for a link, a new capture queues behind it even if the link is up,
so the bank always sees the stand-in advice before the capture that points at it.

**Held messages are encrypted.** A stand-in advice carries the card number, so every held
message is sealed with AES-256-GCM. The row keeps only a keyed hash of the card, for the
per-card limit.

## The watchdog and incidents (gateway)

Every 10 seconds (`NETWORK_HEALTH_SECONDS`) the worker runs an **echo test** through the
network: the acquirer sends an ISO 8583 `0800` to the switch, which tests the bank the same
way and reports how many messages it holds (`GET /sim/network/health`, signed). The test
also gives each node the chance to deliver what it holds, so the queues empty even when no
payments are coming in.

From the answers the gateway keeps one **incident** per outage of a node:

```
open  ──(node answers again)──>  recovering  ──(nothing owed any more)──>  resolved
  ^                                   │
  └───────(goes down again)───────────┘
```

"Owed" means messages still held for the node, or (for the acquirer) payments that
reconciliation is still settling. Each incident counts, from the simulator's signed replies
already kept on every operation: stand-in approvals, held and delivered captures/cancels/
refunds, payments declined because the bank was unavailable, and how long it took to heal.
Opening, recovering and resolving are written to the audit log as `network.*` events by the
system, never a person.

**Dashboard → Admin → Network health** (administrators) shows each node's state from the
last test, what is held for it, and the incidents. A payment approved by stand-in or a
capture that was held says so in its *Card network* section.

## Running a chaos drill

On the server (or a local stack), from the repository folder. It stops and starts a
container, so it needs Docker there. **Never in production.**

```bash
export SECUREPAY_TEST_KEY=sp_test_...          # the demo shop's TEST key
# Local stack:
python chaos/run.py --node issuer --down 60
# Staging:
python chaos/run.py --gateway https://gateway.staging.securepaysg.me --node issuer --down 60 \
  --compose "docker compose -p securepay-staging -f deploy/compose.prod.yaml -f deploy/compose.staging.yaml"
```

It sends background shoppers' payments at a steady rate for 15 s, stops the node's container,
keeps paying for 60 s, starts the container again, keeps paying for 30 s, and then waits
until **every payment is in a final state**. It prints a table by phase (before, down,
after) and `every one final: YES`. Approved payments are captured at once, as a shop
would, so held captures are part of every drill. The payments are a red-team run of
background shoppers (scenario `chaos_<node>`), so they need `REDTEAM_ENABLED` (local and
staging only), like the red team.

To stop and start the node by hand instead (for a live demo):
`python chaos/run.py --no-kill ...` in one terminal and `bash deploy/chaos.sh issuer 60` in
another. `deploy/chaos.sh` refuses a production compose command and always starts the node
again, even if interrupted.

Expected result of an issuer drill: before and after, payments as usual; while down,
payments under S$100 approved (stand-in) and their captures held, larger ones declined;
within about 10 seconds of the bank coming back the incident is `recovering`, and once the
switch has delivered everything it is `resolved`.

## Where it lives

- Simulator: `simulator/apps/resilience` (links, stand-in, store and forward, the bank's
  side of a `0120`), `apps/network/acquirer.py` (`health()`, held follow-ups),
  `apps/network/nodes.py` (the switch). Contract: `contracts/NETWORK-CONTRACT.md` section 14.
  The switch now uses the simulator database (Compose).
- Gateway: `gateway/apps/resilience` (watchdog job `watch_network`, incidents),
  `/internal/network`, dashboard `routes/Network.tsx`.
- Drill: `chaos/run.py`, `deploy/chaos.sh`.

## Not in this slice

- Routing to a second acquirer (Stripe sandbox) when our own is down: the routing slice
  will use these incidents to decide when to fail over.
- Alerts to the team's phone when an incident opens (the audit log and the dashboard have it).
- A stand-in limit per bank set by the bank itself (ours are simulator settings).
