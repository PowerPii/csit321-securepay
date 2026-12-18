# Monthly statements (v2)

Sellers and Kopi Bank account holders can download a PDF statement for each calendar month,
the way a real processor or bank sends one. Nothing is stored: a statement is built from the
books when it is asked for, so it always agrees with the balance shown on screen.

## Sellers (SecurePay)

- **Where:** dashboard, **Balance > Monthly statements**, in the simple seller view and the
  full one. It follows the Test/Live switch, like the settlement files.
- **Which months:** this month (marked *to date* until it ends) and every month back to the
  merchant's first ledger entry in that mode, at most 24.
- **What it shows:** merchant name, merchant ID and UEN; a summary (opening balance, payments,
  refunds, chargebacks, fees, reserve held and released, payouts, closing balance, and the money
  still held in reserve); then every entry of the month with its running balance.
- **Numbers:** the same entries and the same split as the settlement files
  ([SETTLEMENT-FILES.md](SETTLEMENT-FILES.md)), chosen by `posted_at` in Singapore time. On
  every line `amount + fees + reserve = net`, and `opening + net = closing`.
- **API (staff):** `GET /internal/statements?mode=` lists the months;
  `GET /internal/statements/<YYYY-MM>/pdf?mode=` downloads one. Merchant operators only, scoped
  to their own merchant; a month outside the list is a 400.
- **Code:** `gateway/apps/ledger/statements.py`, tests in `test_statements.py`.

## Kopi Bank

- **Where:** the bank site, **Activity > Monthly statements**, for personal and business
  accounts alike.
- **Which months:** this month (*to date*) and every month back to the one the account opened
  in, at most 24.
- **What it shows:** account name, kind and number; opening balance, money in, money out and
  closing balance; then every posted transaction with its reference and running balance.
  Card payments still on hold are left out until they post, as in the balance, and the current
  month's statement says how much is on hold.
- **API (bank site, signed-in session):** `GET /api/statements` lists the months;
  `GET /api/statements/<YYYY-MM>.pdf` downloads one. 401 without a session, 404 for a month
  outside the list.
- **Code:** `simulator/apps/bank/statements.py`, tests in `test_statements.py`.

## The PDF

Both use the small in-house PDF writer (`apps/common/pdf.py`, copied into the simulator), now
able to write several pages. Statements are A4 with a header in each brand's colours, a table
that runs over as many pages as it needs, and "Page n of m" on each page. They carry no test or
sandbox wording, so they read like the real thing.
