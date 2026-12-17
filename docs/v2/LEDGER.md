# Double-entry ledger (v2, Sprint 1)

The `ledger` app (`gateway/apps/ledger`) keeps the books. Every time money moves, the gateway
posts one **journal entry** with two or more **lines**. A line's amount is signed: a debit is
positive, a credit is negative, and the lines of an entry always sum to zero.

## Accounts

| Account | Owner | Normal side | Means |
| --- | --- | --- | --- |
| `network_clearing` | gateway | debit | Money the card network owes us for captures, less refunds |
| `fee_revenue` | gateway | credit | Our processing fees |
| `merchant_available` | each merchant | credit | Owed to the merchant now |
| `merchant_reserve` | each merchant | credit | Owed to the merchant, held back as a rolling reserve |

Accounts are created the first time a posting needs them (one per kind, merchant, currency
and mode). Test and live mode keep separate books: see [MODES.md](MODES.md).

## What posts what

**Capture** (in `apps/payments/settlement.py`, same transaction as the `payment.captured` outbox row):

| Line | Account | Amount |
| --- | --- | --- |
| gross | `network_clearing` | + captured amount |
| fee | `fee_revenue` | − fee |
| reserve | `merchant_reserve` | − reserve |
| net | `merchant_available` | − the rest |

Fee and reserve come from `GATEWAY_RULES` (confirmed by Fifa, 27 Nov 2026): fee 2.9% + S$0.30
(`FEE_PERCENT_BPS` 290, `FEE_FIXED_CENTS` 30), reserve 10% of the gross (`RESERVE_BPS` 1000).
The fee rounds half up, the reserve rounds down, and the net takes the remainder, so the three
always add up to the gross. Example, S$120.00: fee S$3.78, reserve S$12.00, net S$104.22.

**Completed refund** (in `apps/refunds/service.py`, same transaction as `refund.completed`):
`merchant_available` + amount, `network_clearing` − amount. The fee is not given back.

**Chargeback** (v2 chargebacks, `apps/disputes/service.py`, same transaction as
`dispute.created`; [CHARGEBACKS.md](CHARGEBACKS.md)): `merchant_available` + amount + dispute
fee, `network_clearing` − amount, `fee_revenue` − fee (`DISPUTE_FEE_CENTS`). If the merchant
wins (`dispute.closed`, won): `network_clearing` + amount, `merchant_available` − amount; the
fee stays ours. The available balance can go below zero, as at a real processor.

A declined, failed or unresolved capture or refund posts nothing. If posting fails, the whole
state change rolls back with it; the simulator's answer is then settled later by
reconciliation, which posts the entry, as for a lost answer.

## Rules the database enforces (migration `ledger/0002`)

- **Balanced.** At COMMIT, every entry written in the transaction must have at least two lines
  summing to zero in each currency (a deferred constraint trigger). Code that skips
  `posting.py` still cannot commit an unbalanced entry.
- **Append-only.** UPDATE and DELETE on entries and lines are refused, by the models and by
  triggers. A mistake is fixed with a new reversing entry.
- **Once per cause.** One entry per `(kind, source_id)`: a repeated or late answer cannot post twice.
- Lines are never zero; merchant accounts always have a merchant and gateway accounts never do.

## Commands

```bash
python manage.py ledger_check              # exit 1 if any entry is unbalanced, or a capture/refund has no entry
python manage.py ledger_backfill --dry-run # count v1 captures and refunds with no entry yet
python manage.py ledger_backfill           # post them (marked backfilled, dated when the money moved)
```

Run `ledger_backfill` once on each database that holds payments from before the ledger
(staging now, production when v2 ships), then `ledger_check`. Both are safe to run again.
`ledger_check` also checks that every payout has its entry and every reserve release moves
exactly the reserve its capture held.

## Reserve release (part 2)

Each capture's reserve is held for `RESERVE_HOLD_DAYS` (7 days, confirmed by Fifa
27 Nov 2026; real processors hold 90 to 180 days, the chargeback window, so 7 is our
scaled-down value that shows a release within a sprint), then the worker moves it to the merchant's available balance (`apps/ledger/jobs.py`,
job `release_reserves`):

| Line | Account | Amount |
| --- | --- | --- |
| release | `merchant_reserve` | + the capture's reserve |
| release | `merchant_available` | − the same |

The entry's `source_id` is the capture entry's `jrn_...`, so each reserve is released once.

## Payouts (part 2)

A merchant operator pays out from the available balance on the dashboard's Balance page
(`POST /internal/payouts {"amount": cents}`). `apps/ledger/payouts.py` locks the merchant's
available account, checks the balance and the minimum (`PAYOUT_MIN_CENTS`, S$1.00), creates
the `Payout` (`po_...`) and posts, all in one transaction, and writes `payout.paid` to the
audit log. Two payouts at once cannot together take more than the balance.

| Line | Account | Amount |
| --- | --- | --- |
| payout | `merchant_available` | + amount |
| payout | `network_clearing` | − amount |

The bank transfer goes to Kopi Bank (v2 bank sandbox, [BANK.md](BANK.md)): a payout is `pending` until the bank credits the merchant's business account, then `paid`. Paying out of
`network_clearing` keeps one simple identity, checked on the administrator's Balance page:
**clearing = fee revenue + every merchant's available + reserve**. Each merchant gets a daily
CSV of these movements ([SETTLEMENT-FILES.md](SETTLEMENT-FILES.md)); a separate gateway bank
account, matched against the acquirer's own settlement file, is still to do.

## Automatic payouts (small-merchant revision)

A seller with no IT team should not have to remember to press Pay out. Once a day, after
`AUTO_PAYOUT_HOUR_SGT` (9 AM Singapore time), the worker's `pay_out_automatically` job
(`apps/ledger/auto_payouts.py`, checked every 5 minutes) pays each merchant's whole available
balance to its Kopi Bank account, through the same `payouts.create` as a manual payout, so
the lock, the minimum and the ledger lines are the same.

* **Once a day:** the payout's `scheduled_for` is that Singapore day, and the database allows
  one automatic payout per merchant, mode, currency and day
  (`payout_one_automatic_per_day`, migration `ledger/0008`). A restart, a second worker or
  `manage.py auto_payouts` run again pays nothing twice. Manual payouts have no
  `scheduled_for` and are never limited by it.
* **Below S$1.00** nothing is paid, and the day is not used up: a later check that day pays
  once there is enough.
* **Who:** test-mode balances of every merchant that is not suspended, deactivated or
  rejected (so a seller still waiting for approval sees it work), and live-mode balances of
  active merchants only. The reserve is never paid out; it joins the available balance when
  it is released.
* **Pay out early:** the Balance page's Pay out still works; the automatic payout then sends
  whatever is left.
* **Seller tier wait:** `PAYOUT_WAIT_DAYS` gives each seller tier a payout wait
  (`business` 0, `personal` 7 for now, a placeholder for the team to settle). Money from
  captures newer than the wait stays in the available balance and is left out of every
  payout, automatic or manual (`payouts.payable`). The tier is read from
  `merchant.seller_tier` when that field exists; until the sign-up work adds it, every
  merchant is `business`, so nothing waits.
* `GET /internal/balance` (operator) adds `auto_payout`: `hour_sgt`, `next_run_at`,
  `wait_days`. `GET /internal/payouts` rows add `automatic`. The `/v1` payout object is
  unchanged.
* For a demo: `python manage.py auto_payouts --any-hour` makes today's automatic payouts at
  once.

## "You got paid" email (small-merchant revision)

When a payment is captured, in the same transaction as its ledger entry
(`apps/payments/settlement.py`), `apps/merchants/paid_email.py` queues one plain email per
seller address (the merchant's contact email and each active operator, once each), sent by
the worker like every other email (Mailpit in development). Kind `payment_received`
(migration `events/0011`). A repeated or late capture answer sends nothing again.

It says the amount, what it was for (first line item, the description, or the order
reference), the card brand and last four digits, the date and reference, what reached the
balance after the fee, what the reserve holds and for how long, when the money goes to the
bank, and links to the payment and its refund page in the dashboard. It never carries the
shopper's email address or a full card number. Test payments say `[Test]` in the subject.

## Staff API and dashboard (part 2)

| Endpoint | Merchant operator | Administrator | Fraud analyst |
| --- | --- | --- | --- |
| `GET /internal/balance` | own available, reserve, next release, fee rules | gateway accounts, every merchant, ledger check | 403 |
| `GET /internal/ledger/entries?kind=&merchant=&page=` | own entries with lines | all, filter by merchant | 403 |
| `GET /internal/payouts` | own | all | 403 |
| `POST /internal/payouts` | yes | 403 (read-only) | 403 |

Dashboard: **Balance** (under Payments). Operators see three tiles (available, reserve, next
release), the payout form, the entries (click one for its debit and credit lines) and their
payouts. Administrators see clearing, fees and what merchants are owed, whether the books
balance, every merchant's balances and all entries.

## Next

The public merchant API (`GET /v1/balance`, `/v1/payouts`) is done (PR #97), and so are
separate test and live books ([MODES.md](MODES.md)). Still to do: extending the audit hash
chain to ledger entries.
