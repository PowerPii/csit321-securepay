# Network tokens (v2, Sprint 3)

A shopper with a SecurePay account can **save a card** and pay with it in one step. The card
number is not kept anywhere on the gateway. SecurePay Bank, our network's issuer, acts as the
**token service** and swaps the card for a **network token**:

- a second card number, in its own range (`4895 37` for Visa, `5229 93` for Mastercard);
- **bound to one device**: the shopper's passkey on the phone or laptop that saved it;
- usable only with a fresh **one-time cryptogram** for each payment, made for that amount
  and that shop.

A stolen token is useless without the device, and a cryptogram cannot be reused, moved to
another amount or used at another shop. This is the same idea as Apple Pay, Google Pay and
card-on-file tokens from Visa (VTS) and Mastercard (MDES), scaled down to our network.

```
SAVE (account page, signed in, with a passkey)
shopper --card + passkey answer--> gateway --POST /sim/tokens--> acquirer
    acquirer --0300 "TR" + device ID, DE 2 card--> switch --> SecurePay Bank (token service)
    bank: checks the card, makes token 4895 37.. bound to the device, keeps both numbers encrypted
    <-- token reference, token's last four, expiry      gateway keeps those, never a number

PAY (checkout, signed in)
shopper --chooses the saved card, passkey answers--> gateway (only the card's own passkey)
gateway --POST /sim/tokens/{ref}/cryptogram--> acquirer --0300 "TC"--> switch --> bank
    <-- token number + one-time cryptogram for S$45.90 at this shop
gateway: screening (same card fingerprint as a typed-in card)
gateway --/sim/authorise, card = token + cryptogram--> acquirer --0100, DE 48 "TKC1"...--> switch --> bank
    bank: checks the cryptogram, uses it up, swaps DE 2 back to the real card, decides as usual
```

| Part | Where | What it does |
| --- | --- | --- |
| Token service | Simulator `apps/tokens` | Makes, uses and deletes tokens (`0300`/`0310`), and swaps a token back to the card in a `0100`. NETWORK-CONTRACT.md section 13 |
| Acquirer API | Simulator `/sim/tokens` (`apps/tokens/views.py`) | `POST /sim/tokens`, `/sim/tokens/{ref}/cryptogram`, `/sim/tokens/{ref}/delete`, each passed to the bank as a `0300`. `/sim/authorise` takes `card.cryptogram` instead of `card.cvc` |
| Saved cards | Gateway `apps/tokens` | `SavedCard`: token reference, token's last four, card brand, last four, BIN and keyed fingerprint, and the passkey it is bound to |
| Account API | `/customer/cards`, `/customer/cards/options`, `/customer/cards/save`, `/customer/cards/{id}/remove` | Save (with a `save_card` passkey challenge) and remove |
| Checkout API | `/checkout/{id}/saved-cards`, `/saved-card/options`, `/saved-card/pay` | Offers the signed-in shopper's cards and pays with one (`apps/checkout/saved_card.py`) |
| Account page | **Saved cards** (`frontend/checkout/src/account/SavedCards.tsx`) | Save a card with the passkey, see its token's last four and device, remove it |
| Checkout page | `SavedCardPay.tsx` | "Pay with a saved card": pick a card, tick the privacy notice, **Pay with passkey**; "Pay with another card" shows the usual form |
| Dashboard | Payment detail | **Paid with: Saved card · network token •••• 1234**, and "Network token •••• 1234 with a one-time cryptogram" on the authorisation's network path |

## Rules

- **Who can save:** a signed-in shopper with at least one passkey. The passkey answers a
  `save_card` challenge; the token is bound to that passkey.
- **How many:** up to `SAVED_CARDS_PER_CUSTOMER` (5) per account. The same card can be saved
  on two devices; each gets its own token.
- **What the bank checks before making a token:** the card as for a payment, without an
  amount (unknown issued or debit card `14`, expired `54`, cancelled issued card `62`, a card
  the bank declines `05`). The shopper sees "Your bank did not allow this card to be saved".
- **The security code** is checked for format at saving, as at checkout, and then dropped.
  It never reaches the bank, and a token payment has no security code: the cryptogram
  replaces it.
- **Paying:** only the passkey the card is bound to can approve; the checkout offers only
  that one to the browser. Another passkey, even the same shopper's, is refused.
- **Screening still applies**, with the real card's fingerprint and range, so velocity and
  block lists see a saved card exactly like the typed-in card. A **Block** stops the
  payment. A **Verify** goes ahead: the shopper has just verified with the bound passkey
  (user verification on the device), and the audit trail records
  `payment.verified` with method `passkey_saved_card`.
- **No vault use:** nothing goes into the card vault. The payment still gets its own opaque
  `tok_` card token, so the merchant API looks the same.
- **Bank not answering:** saving or paying stops with `503 issuer_unavailable` before
  anything changes; the shopper tries again.
- **Removing:** removing a saved card deletes the token at the bank first (if the bank does
  not answer, the card stays and the shopper retries). Removing the passkey removes every
  card bound to it; the bank is told, and if it does not answer the card is removed here
  anyway, because the bank only gives a cryptogram for that passkey's device.
- **Merchant view:** unchanged. A saved-card payment is a card payment with a `tok_` card
  token, brand and last four of the real card.

## What the bank keeps

`NetworkToken` (simulator `apps/tokens/models.py`): the token reference; a keyed hash of the
token number (to find it in a `0100`); the card number and token number **encrypted
together** with AES-256-GCM, the token reference bound in as associated data; the last four
of each; both expiries; and the device ID (SHA-256 of the passkey's credential ID). Each
cryptogram is stored as its SHA-256 with its amount, shop, expiry and when it was used.

The keys are derived from the simulator's signing secret with their own labels, as the
bank's other card keys are (`issuing|`, `bank-cards|`). A separate key file is a follow-up.

## Honest limits (sandbox)

- On a real phone, the secure element makes the cryptogram. Here the bank makes it when the
  gateway asks, after the gateway has checked the bound passkey. The device binding is
  enforced by the gateway (passkey) and the bank (device ID), not by hardware.
- Tokens are not updated when a card is reissued (no lifecycle messages), and the bank app
  does not list a card's tokens yet. Both are follow-ups.

## Demo

1. Sign in at the account pages and add a passkey (**Passkeys**) if there is none.
2. Open **Saved cards**, enter `4242 4242 4242 4242`, `12/30`, `123`, and choose **Save with
   my passkey**. The card shows its token's last four and "on <your passkey>".
3. Make an order in the demo shop. At checkout, **Pay with a saved card** is offered. Tick the
   privacy notice and choose **Pay S$… with passkey**. It is approved.
4. In the dashboard, open the payment: **Paid with: Saved card · network token •••• xxxx**,
   and the authorisation's network path shows the token and the one-time cryptogram.
5. Remove the card on the account page. It is no longer offered at checkout.

Local check: `pytest apps/tokens` in the simulator (10 tests) and the gateway (11 tests), and
`npx vitest run src/SavedCards.test.tsx` in `frontend/checkout`.

## Migrations

Simulator: `tokens 0001`. Gateway: `tokens 0001`, `payments 0012` (`network_token_last4`),
`passkeys 0003` (two new challenge purposes). The simulator gains the `cryptography`
package (`pyproject.toml` and both lock files).
