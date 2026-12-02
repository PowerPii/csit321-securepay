# SecurePay Bank sandbox (v2, Sprint 3)

Fifa decided on 28 Nov 2026 to give the simulated SecurePay Bank its own accounts, so a demo
can follow the money all the way: from the shopper's card, through the gateway's ledger, to
the merchant's bank account. It is built in three slices:

| Slice | What it shows | Status |
| --- | --- | --- |
| 1. Merchant business account | Each payout arrives in the merchant's account at SecurePay Bank, with the bank's reference | This PR |
| 2. Shopper online banking | A bank site with demo sign-ins: the card account's balance, a payment *pending* when it is authorised and *posted* when it is captured, refunds as credits | Next |
| 3. 3-D Secure texts in the bank app | The 3-D Secure code ([THREE-DS.md](THREE-DS.md)) arrives in the bank app's phone inbox, not only in the checkout | After 2 |

## Slice 1: payouts arrive at the bank

```
operator --Pay out S$50--> gateway: ledger Dr available / Cr clearing, payout "pending"
                           (after commit) --POST /sim/bank/transfers--> SecurePay Bank
                                            credits the business account, reference SPB...
                           <-- signed reply --  payout "paid", bank_reference, arrived_at
```

| Part | Where | What it does |
| --- | --- | --- |
| Accounts | Simulator, `apps/bank` (`/sim/bank`) | One business account per merchant, opened with its first payout. The account number is kept at the bank; only the last 4 digits leave it |
| Transfer | `POST /sim/bank/transfers` | Credits the account once per payout ID. The same ID again returns the first credit; with another amount it is `409 transfer_id_conflict` |
| Statement | `GET /sim/bank/accounts/{merchant_id}` | The account, its balance and its latest 50 credits. Before the first payout: `opened: false` |
| Gateway | `apps/ledger/payouts.py`, `bank.py` | The payout is `pending` in the reply, then sent once the ledger entry commits. A bank that does not answer leaves it `pending`; the worker (`send_pending_payouts`) tries again after 30 seconds, with the same ID |
| Dashboard | **Balance** page | Payouts show *On its way to the bank* or *Paid* with the bank reference. **Your bank account** shows the bank's statement, read from the bank |
| API and SDK | `/v1/payouts` | A payout has `status` `pending` or `paid`, `bank_reference` and `arrived_at` |

Rules:

- The ledger does not wait for the bank. The merchant's available balance goes down as
  soon as the payout is made, and nothing can pay out the same money twice.
- The bank only believes the gateway's key, and the gateway only believes a reply signed
  with the simulator secret. No new secret, container or network.
- Test and live payouts go into the same simulated account; the statement marks test ones.
- Payouts made before this slice stay `paid`, with no bank reference.

## Demo

1. Sign in to the dashboard as the merchant operator and open **Balance**.
2. Pay out S$50. The payout shows **Paid** with a reference such as `SPB7K2Q9X1MZ`.
3. **Your bank account** shows SecurePay Bank, the business account ending in 4 digits, and
   the S$50 credit with the same reference and the new balance.
