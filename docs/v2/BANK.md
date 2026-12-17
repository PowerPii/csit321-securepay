# Kopi Bank sandbox (v2, Sprint 3)

Fifa decided on 28 Nov 2026 to give the simulated bank its own accounts, so a demo
can follow the money all the way: from the shopper's card, through the gateway's ledger, to
the merchant's bank account. It is built in three slices:

| Slice | What it shows | Status |
| --- | --- | --- |
| 1. Merchant business account | Each payout arrives in the merchant's account at Kopi Bank, with the bank's reference | Done (#110) |
| 2. Shopper online banking | The bank's own site, bank.<domain>: open an account, get sandbox money and a debit card, and watch a payment *on hold* when it is authorised, *posted* when it is captured, and refunds come back | Done (#114) |
| 3. 3-D Secure texts in the bank app | The 3-D Secure code ([THREE-DS.md](THREE-DS.md)) for a bank-account card arrives in the bank app's **Messages**, not on the checkout page | Done (#115) |
| 4. A full bank | Personal and business accounts, transfers by account number, PayNow and Scan and Pay, sellers' payout accounts checked with the bank, Kopi Bank cards only, card payments approved in the app | Done (18 Dec 2026, below) |

Simulated PayNow builds on it too: a shopper can scan a checkout's PayNow-style QR and pay
it from their Kopi Bank account. See [PAYNOW.md](PAYNOW.md).

Chargebacks (Sprint 3) build on the shopper's side: a posted card payment can be disputed in
the bank app. See [CHARGEBACKS.md](CHARGEBACKS.md).

## Name and look

Until 13 Dec 2026 the bank was called "SecurePay Bank". Fifa renamed it **Kopi Bank** on
13 Dec 2026, so the sandbox has three clearly separate companies: the gateway (securepay.,
slate and navy with a brass full stop), the demo shop (Volt & Co., warm paper with an orange
ampersand) and the bank. The look is "Kopi Peng" (iced coffee):

| Part | Value |
| --- | --- |
| Dark roast | `#2B1E17`: header, buttons, the debit card, the main balance |
| Ice blue | `#BFDDEC`: the one accent (Sandbox pill, cup rim, ice cubes, focus halo). Never text on white |
| Page | Cool white `#F5F7F8`, white boxes; message bubbles `#E6F1F7` |
| Wordmark | "Kopi Bank" in Schibsted Grotesk 700, the "o" drawn as a kopitiam cup seen from above |
| Favicon | The cup on a roast tile (`frontend/bank/public/favicon.svg`) |
| Drawings | A glass of kopi peng on the welcome page, two ice cubes on the card (`frontend/bank/src/Brand.tsx`) |

### Screens (redesign, 13 Dec 2026)

Signed in, the bank site has four sections, a rail on the left (a tab bar along the bottom on
phones; the `#hash` keeps the place on reload):

| Section | What it shows |
| --- | --- |
| Overview | A checkout waiting for a code (the code as six tiles, with Copy), a note when a shop has answered a dispute, the balance panel (available to spend, then a bar of what is free and what card payments hold, balance and on hold, add sandbox money), the debit card, and the latest five lines |
| Activity | The statement grouped by day, with All / On hold / Money in / Money out. Each line opens into a receipt: the steps (asked, held, posted or released), type, amount, balance after, how it was approved and the reference. Disputes start from a posted card payment's receipt |
| Messages | The bank's texts as a phone thread; a waiting code stands out with Copy |
| Disputes | Each case with a four-step tracker (you disputed it, the shop answers, you decide, closed) and the decision buttons once the shop has answered |

The card face carries a cup seen from above off its top corner, the chip and the Visa mark.
After the password, the number, expiry and security code each get a Copy button and hide
again after 60 seconds. The checkout's 3-D Secure screen is drawn as the bank's own (dark
roast band, ice-blue badge, three steps to get the code from the app), and the dashboard's
**Your bank account** panel wears the bank's colours, so each reads as Kopi Bank, not
SecurePay.

Only names changed in the code: payout and transaction references keep their `SPB` prefix,
so references already shown in demos and documents stay valid.

## Slice 1: payouts arrive at the bank

```
operator --Pay out S$50--> gateway: ledger Dr available / Cr clearing, payout "pending"
                           (after commit) --POST /sim/bank/transfers--> Kopi Bank
                                            credits the business account, reference SPB...
                           <-- signed reply --  payout "paid", bank_reference, arrived_at
```

| Part | Where | What it does |
| --- | --- | --- |
| Accounts | Simulator, `apps/bank` (`/sim/bank`) | Since slice 4, the seller's own Kopi Bank account, opened in the bank app and added in SecurePay. (Before slice 4 the bank opened one business account per merchant with its first payout.) |
| Transfer | `POST /sim/bank/transfers` | Credits the account number given once per payout ID. The same ID again returns the first credit; with another account or amount it is `409 transfer_id_conflict` |
| Gateway | `apps/ledger/payouts.py`, `bank.py` | The payout is `pending` in the reply, then sent once the ledger entry commits. A bank that does not answer leaves it `pending`; the worker (`send_pending_payouts`) tries again after 30 seconds, with the same ID |
| Dashboard | **Balance** page | Payouts show *On its way to the bank* or *Paid* with the bank reference. **Payouts go to** shows the Kopi Bank account and when the bank confirmed it (slice 4) |
| API and SDK | `/v1/payouts` | A payout has `status` `pending` or `paid`, `bank_reference` and `arrived_at` |

Rules:

- The ledger does not wait for the bank. The merchant's available balance goes down as
  soon as the payout is made, and nothing can pay out the same money twice.
- The bank only believes the gateway's key, and the gateway only believes a reply signed
  with the simulator secret. No new secret, container or network.
- Test and live payouts go into the same simulated account; the statement marks test ones.
- Payouts made before this slice stay `paid`, with no bank reference.

## Slice 2: shoppers bank at Kopi Bank

```
shopper --opens an account--> bank.<domain>  (S$1,000 sandbox money + Visa debit 4571 30..)
shopper --pays with that card--> SecurePay checkout --0100--> switch --> issuer (the bank)
            issuer: enough available? -> 00 and a HOLD on the account ("On hold")
merchant --captures--> 0220 -> the hold is POSTED (the rest released)   ("Posted")
merchant --refunds---> 0200 -> a CREDIT back to the account             ("Card refund")
merchant --cancels---> 0400 -> the hold is released                     ("Released")
```

| Part | Where | What it does |
| --- | --- | --- |
| Accounts | Simulator `apps/bank/personal.py` | Personal accounts with email and password (Argon2, 12+ characters), S$1,000 to start with, top-ups of up to S$1,000 to a S$10,000 cap |
| Debit cards | `apps/bank/cards.py` | One Visa debit card per account in the range `4571 30`. Number and security code derived from the account with the bank's key, never stored (a keyed hash finds the account) |
| Card payments | Issuer node (`apps/network/nodes.py`) | `14` unknown card, `54` wrong or past expiry, `51` more than the available balance, else `00` and a hold. Capture posts, cancel releases, refund credits (NETWORK-CONTRACT.md section 11) |
| Shop name | `/sim/authorise` `merchant_name`, DE 43 | The gateway sends the shop's name, so the statement says *Demo Shop*, not an ID |
| Public API | `/bank/api/*` on the issuer (`signup`, `login`, `logout`, `account`, `card/reveal`, `top-up`) | The only public part of the simulator. Caddy forwards `bank.<domain>/api/*` to it |
| Site | `frontend/bank`, served at `bank.<domain>` | Sign in or open an account; balances (available, balance, on hold); the card, with its full number after the password again; add sandbox money; the statement, refreshed every 10 seconds |

Security of the online banking:

- The session is a random token in an HttpOnly, Secure, SameSite=Strict cookie; the bank
  keeps only its SHA-256 hash. It ends after 30 minutes idle or on sign-out.
- Every POST must be JSON and carry the bank site's own `Origin`.
- Five wrong passwords lock the account for 15 minutes (the card-number check counts too). An
  unknown email takes as long as a wrong password and gets the same answer.
- At most five new accounts an hour from one address (kept as a keyed hash).
- The site's CSP allows only its own script, styles and API; no framing, no referrer.
- The bank is a different company from SecurePay, so it has its own look (green and gold).

Existing test cards (4242..., the demo ranges, issued cards) are unchanged and have no bank
account: only cards of accounts opened on the bank site have balances.

Running it: `bank.localhost` in the local Compose stack (build `frontend/bank` first, as for
the checkout); `npm run dev` in `frontend/bank` with the simulator on port 8001. On staging,
`bank.staging.securepaysg.me` needs a DNS A record to the server and the production Caddy to
forward the name (`deploy/caddy/staging.caddy.tmpl`, then `up -d caddy` on production).

## Slice 3: 3-D Secure codes arrive in the bank app

```
shopper --pays S$600 with a 4571 30 card--> checkout --Verify--> gateway --authenticate--> ACS
ACS: the card has an account -> "texts" the code to the account's Messages (no test_code)
checkout: "We sent a code to the Messages in your Kopi Bank app" + Open Kopi Bank
shopper --reads the code at bank.<domain>, types it at the checkout--> authenticated -> 00
```

| Part | Where | What it does |
| --- | --- | --- |
| Enrolment | Simulator `apps/threeds/service.py` | A `4571 30` card is enrolled when an account has it. The challenge remembers the account and the shop's name |
| Inbox | `personal.overview` `messages`, `threeds.inbox` | The account's latest 20 texts, newest first. The code is derived again when read, never stored. A text stays after use, marked used, failed or expired |
| ACS reply | `/sim/3ds/authenticate` | `delivery: bank_app` and no `test_code`, so the checkout has nothing to show. Other enrolled cards keep `delivery: simulated_text` |
| Gateway | `threeds.py`, `service.py` | Sends `merchant_name`. The checkout's `issuer_challenge` gets `delivery` and `bank_app_url` (setting `BANK_APP_URL`, `https://bank.<domain>` in Compose) |
| Checkout | `BankChallenge.tsx` | Says the code is in the bank app, with an **Open Kopi Bank** link (new tab) |
| Bank site | `Banking.tsx` | A **Messages** box at the top: the waiting code large, older texts below |

## Slice 4: a full bank (18 Dec 2026)

Fifa asked on 18 Dec 2026 for Kopi Bank to be the one bank SecurePay pays out to, with the
gateway checking a seller's account with the bank, personal and business accounts, transfers
by account number or PayNow QR, and a checkout PayNow that is only a QR to scan with **Scan
and Pay** in the Kopi Bank app. Sellers now open their own Kopi Bank account; SecurePay no
longer makes one for them.

```
seller --opens a business account (UEN)--> Kopi Bank app        account 123-45678-9
seller --adds it on Go live or Balance--> gateway --POST /sim/bank/accounts/verify--> bank
       bank: found? business? name matches? UEN matches?   (yes/no only, never the name)
gateway: keeps it encrypted, last 4 shown, verified_at --> payouts go there
```

| Part | Where | What it does |
| --- | --- | --- |
| Account kinds | `apps/bank/personal.py`, migration `bank 0006` | Sign-up asks **Personal** or **Business**. A business gives its registered name and UEN (one account per UEN). Every account has a number like `123-45678-9` |
| Transfers | `apps/bank/transfers.py`, `/bank/api/payees/lookup`, `/bank/api/transfers` | **Pay > To an account number**: look the account up (the bank shows the name it is under), then send. Up to S$5,000 a transfer. Both sides see it in Activity |
| PayNow | `/bank/api/paynow-mobile`, `/bank/api/paynow-send`, `apps/bank/sgqr.py` | Link a mobile number to PayNow; a business is reachable by its UEN. **Receive** shows the account's own PayNow QR (SGQR, drawn by the bank with segno) |
| Scan and Pay | `/bank/api/scan`, `frontend/bank/src/Pay.tsx`, `Scanner.tsx` | **Pay > Scan and Pay**: scan with the camera, upload a picture of the code, or type a mobile number or UEN. A checkout's QR pays that checkout; a person's or shop's QR pays them by PayNow. QR codes are read in the browser with jsQR |
| Seller's account check | `POST /sim/bank/accounts/verify`, gateway `ledger/bank.py` `verify()`, `merchants/golive.py` | Go live and **Change** on Balance send the account; the gateway asks the bank and refuses with `422 account_not_found`, `account_type_mismatch` (personal seller needs a personal account, a business a business one), `account_name_mismatch` or `account_uen_mismatch` |
| Payout account | `POST /internal/merchant/payout-account`, migrations `merchants 0006`, `ledger 0009` | Add or change the account at any time; operators are emailed. Each payout remembers the account it went to (`account_last4`) |
| No account, no payout | `ledger/payouts.py` | Payouts go only to an account the bank confirmed. A manual payout without one is `409 payout_account_missing`; an automatic payout waits until one is added |
| Kopi Bank cards only | `gateway/apps/vault/accepted.py` | Live payments take Kopi Bank cards only (debit `4571 30`, issued `4571 20`). Other cards are refused with `card_not_accepted` before they are stored. Test mode also takes the documented demo cards. The red-team drill's Mastercard range is only taken on drill payments |
| Approve in the app | `/bank/api/approvals/{id}`, `POST /checkout/{id}/verify/check` | A Kopi Bank debit card's 3-D Secure check shows in Messages with **Approve payment** and **It wasn't me**. The checkout asks every 3 seconds and carries on by itself. Typing the code still works. A decline blocks the payment (`verification_failed`) without counting as a wrong code |

Defaults chosen (18 Dec 2026, the thread's own):

- Payout accounts added before slice 4 (any bank) stay, shown as **Not confirmed**, and
  payouts wait until a Kopi Bank account is confirmed. No data was changed.
- A payout waiting from before then goes to the account confirmed when it is sent.
- The bank site's `Permissions-Policy` allows the camera for itself only, for Scan and Pay.

## Demo

1. Open bank.<domain>, **Open an account**, choose **Business**, and give the shop's name
   (and its UEN, if the merchant has one). Note the account number under **Receive**.
2. Sign in to the dashboard as the merchant operator and open **Balance**. **Payouts go to**
   asks for the account: type the name and number and **Check and save**.
3. Pay out S$50. The payout shows **Paid** with a reference such as `SPB7K2Q9X1MZ`, and the
   bank app's Activity shows the same credit.

Slice 2, the shopper's side:

1. Open bank.<domain>, choose **Open an account** and sign up. The account has S$1,000.
2. **Show card details** (password again) and copy the card number, expiry and CVC.
3. Pay S$45.90 with that card at the demo shop. Back at the bank, the payment is **On hold**
   and *Available to spend* is S$954.10, while *Balance* is still S$1,000.00.
4. Capture the payment in the dashboard: the bank shows it **Posted** and the balance drops.
5. Refund part of it: a **Card refund** credit appears with the shop's name.

Slice 3, the bank's own 3-D Secure text:

1. With the bank account from slice 2, add items worth more than S$500 at the demo shop and
   pay with the account's card. Screening asks for a check, and the bank's screen says the
   code was sent to the Kopi Bank app.
2. Click **Open Kopi Bank**. **Messages** shows the bank's text with the code, the
   amount and the shop.
3. Type the code at the checkout. The payment is approved, the bank shows it **On hold**, and
   the text is marked as used.
