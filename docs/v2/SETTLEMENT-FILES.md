# Settlement files (v2, Could)

At the end of each day a real processor gives every merchant a **settlement file**: one line per
money movement, with the fees, and the net amount that reached (or left) their balance. The
merchant's finance team imports it and checks it against their own orders and their bank
statement. SecurePay now does the same.

## What is written, and when

- **One CSV per merchant, per mode, per Singapore day** in which the merchant's balance moved.
  A day with no movement has no file.
- The worker (`write_settlement_files`, checked every 5 minutes) writes a day's files
  `SETTLEMENT_FILE_DELAY_MINUTES` (15) after midnight Singapore time, so an entry still being
  committed at midnight is not missed. It fills in any missing file from the last
  `SETTLEMENT_FILE_CATCHUP_DAYS` (7), so a worker that was down catches up by itself.
- A file is **written once and never changed** (the model refuses updates). A day is chosen by
  each ledger entry's `posted_at`, so an entry posted later (for example by `ledger_backfill`)
  goes in the next file and a file already imported never changes. `sha256` lets the merchant
  check the download.

## Every number comes from the ledger

Each data row is one journal entry ([LEDGER.md](LEDGER.md)). The amounts are read from the
entry's own lines, from the merchant's side, in SGD:

| Column | From | Sign |
| --- | --- | --- |
| `net` | the `merchant_available` lines | the change in the available balance |
| `fee`, `fx_fee`, `dispute_fee`, `fees` | the `fee_revenue` lines, by memo | negative |
| `reserve` | the `merchant_reserve` lines | held negative, released positive |
| `payout` | a payout's `net` | negative |
| `gross` | `net - fees - reserve - payout` | shopper's money: + capture, + chargeback won, - refund, - chargeback |

So **gross + fees + reserve + payout = net** on every row and for the day, and **opening
available + net = closing available** (likewise for the reserve). The file's `summary` records
both checks as `balanced`; the dashboard flags a file that does not tie.

Example, a S$120.00 capture and a S$20.00 refund:

```csv
entry_id,type,...,presentment_currency,presentment_amount,fx_rate,settlement_currency,gross,fee,fx_fee,dispute_fee,fees,reserve,payout,net,payout_status,bank_reference,description
jrn_…,capture,...,SGD,120.00,,SGD,120.00,-3.78,0.00,0.00,-3.78,-12.00,0.00,104.22,,,Capture SP-AAAA-BBBB
jrn_…,refund,...,SGD,20.00,,SGD,-20.00,0.00,0.00,0.00,0.00,0.00,0.00,-20.00,,,Refund SP-AAAA-BBBB
,total,...,,,,SGD,100.00,-3.78,0.00,0.00,-3.78,-12.00,0.00,84.22,,,2 entries
```

All columns: `entry_id, type, posted_at, occurred_at` (Singapore time, ISO 8601), `payment_id,
payment_reference, order_reference, refund_id, payout_id, dispute_id, acquirer` (`securepay` or
`stripe`, from routing), `presentment_currency, presentment_amount, fx_rate` (what the shopper
paid and the locked rate, [FX.md](FX.md)), `settlement_currency` (always SGD), the money columns
above, `payout_status, bank_reference` (the Kopi Bank transfer, [BANK.md](BANK.md)), `description`.
The last row is `total`.

## Where to get it

| Who | How |
| --- | --- |
| Merchant (API key) | `GET /v1/settlement_files?limit=`, `GET /v1/settlement_files/{id}` (JSON with the day summary), `GET /v1/settlement_files/{id}/csv` (the CSV; header `SecurePay-File-SHA256`). Signed like every reply; another merchant's file is 404; a test key sees test files only. Schema: `contracts/schemas/settlement-file.schema.json` |
| Merchant operator | Dashboard **Balance**, section **Settlement files**: day, entries, gross, fees, net, closing balance, CSV download |
| Administrator | The same section shows every merchant's files (`GET /internal/settlements?merchant=`), read-only |
| Staff on the server | `python manage.py settlement_files` (due days), `--date 2026-12-12` (one day), `--merchant mer_… --date … --print` (preview any day, today included; saves nothing) |

## Limits and next steps

- The files are the **merchant's** view. A real acquirer also sends the processor its own
  settlement file of what the network will pay; matching that against `network_clearing` (and a
  separate bank account for the gateway) is the next step, noted in [LEDGER.md](LEDGER.md).
- Only CSV. Real processors also offer formats such as ISO 20022 `camt.053`; the same rows could
  be written in that format later.
- No webhook yet when a file is ready; merchants poll the list once a day.
