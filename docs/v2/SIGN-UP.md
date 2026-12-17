# Test-mode sign-up, personal sellers and the getting-started checklist (v2)

Part of the small-merchant revision after the M4 demo (17 Dec 2026): a small shop with no IT
team should be able to try SecurePay in minutes and only meet the paperwork when it wants
real money. Builds on [MODES.md](MODES.md) (test and live mode).

## Sign-up opens test mode straight away

| v1 (FR-MER-01, FR-MER-02) | v2 |
| --- | --- |
| Business name, UEN, website, contact, email, password and a "these details are correct" box | Name, email and password. A business may add its UEN now or later |
| Email verified, then an administrator approves before anything works | Email verified, then the account is active in **test mode** at once. No administrator email |
| One approval gives the API key | The test key, links and test payments work at once. Live mode waits for **one** go-live check |

`apps/merchants/registration.py` keeps its v1 safety: one generic answer for a used email,
throttling, the emailed link, purging unverified sign-ups after a day. A registration made
before v2 that is still `pending` keeps the v1 flow (an administrator approves it).

Merchants that existed before v2 (made by an administrator, or approved under v1) are
`live_status = approved`, so nothing changes for them.

## Going live (`apps/merchants/golive.py`)

The seller sends, once, on the dashboard's Go live page (`POST /internal/merchant/go-live`):

- the name on the account and the Kopi Bank account number (stored encrypted; only the last
  four are shown again). Since 18 Dec 2026 payouts go only to Kopi Bank, and the gateway asks
  the bank to confirm the account first ([BANK.md](BANK.md), slice 4);
- a business: its UEN (checked for format and that no other merchant uses it);
- optional website or social media page, and the "these details are correct" box.

This makes a `LiveApplication` (one pending per merchant) and emails the administrators.
An administrator approves or rejects it on the Merchants page
(`POST /internal/merchants/<id>/live/approve|reject`, a reason is required to reject and is
shown to the seller, who can send again). Approval emails the seller "you are live".

Until approved, every live path answers `409 merchant_not_live`: a live API key cannot be
generated, a live key cannot call the API, and no live payment can be made
(`tiers.check_new_payment`, called from `Payment.create_for_merchant`).

## Personal sellers (no UEN)

For home businesses (bakers, crafters, tutors) that sell through Instagram or chats.

| Rule | Where |
| --- | --- |
| Confirms who they are with Singpass Myinfo before going live, after a notice and consent. **Simulated in this sandbox**: the seller types what Myinfo would return | `golive.verify_identity`, `POST /internal/merchant/identity` |
| The NRIC name becomes the merchant name, so shoppers see it at checkout and on receipts | `verify_identity` sets `Merchant.name` |
| The NRIC is never stored in full: a mask (`S****567D`) for display and a keyed digest so one NRIC holds one personal account | `identity_nric_masked`, `identity_nric_digest`, constraint `merchant_identity_unique` |
| Payouts only to an account in their own name | `golive.same_name`, `409/422 account_name_mismatch` |
| Monthly cap on live payments (Singapore calendar month) | `GATEWAY_RULES["PERSONAL_SELLER_MONTHLY_CAP_CENTS"]`, `tiers.check_new_payment`, `422 monthly_limit_reached` |
| Longer wait before money can be paid out, for manual and automatic payouts | `GATEWAY_RULES["PAYOUT_WAIT_DAYS"]["personal"]`, read by `ledger.payouts.wait_days` through `Merchant.seller_tier` |
| Links and QR codes only: no API keys, no webhooks | `auth.IsActiveMerchant` and the dashboard views answer `409 personal_seller_no_api`; the dashboard hides the pages |
| Can move up to a business later and keep everything (payments, links, balance, ledger) | `golive.submit_upgrade`, `POST /internal/merchant/upgrade`: at once before going live, after an administrator's check once live |

**The cap is S$2,000 a month; the wait is still a placeholder.** The team chose `S$2,000`
(`PERSONAL_SELLER_MONTHLY_CAP_CENTS = 200_000`) on 17 Dec 2026: it sits well under the MAS
limits on personal e-wallets (S$20,000 held, S$100,000 moved a year) and PayPal's S$5,000
balance limit for personal accounts in Singapore, covers a typical home baker or hobby seller,
limits losses if a stolen card gets through an account with no UEN, and gives sellers who
outgrow it a reason to register a business (the upgrade path). The `7`-day payout wait
(`PAYOUT_WAIT_DAYS["personal"]`, from the automatic payouts work) is still a placeholder marked
in `config/settings.py` for the team to set. Tests read both from settings and override them.

Before personal sellers can go live for real (outside this sandbox), the team still has to
confirm the checks a real acquirer needs for individuals; this build only simulates them.

## Getting-started checklist

`GET /internal/merchant` returns `checklist` with five steps; the Overview page shows it to
merchant operators until they hide it.

1. Confirm your email (done at sign-up).
2. Make a payment link (reads `links.PaymentLink` once the payment links work is merged; the step is left out until then).
3. Pay it once in test mode (a test payment authorised or captured).
4. Share your link (the seller ticks this: the gateway cannot see it).
5. Go live (approved).

`POST /internal/merchant/checklist {action: shared|dismiss|show}` records the step the
gateway cannot see and hides or shows the card.

## Tests

- `apps/merchants/test_registration.py`: v2 sign-up and the v1 flows that stay.
- `apps/merchants/test_golive.py`: NRIC checks, identity, go-live for both seller types,
  approval and rejection, the live gate, cap, payout wait, upgrade, checklist, role checks.
- `acceptance/test_nfr_confidentiality.py`: the new staff endpoints in the role matrix.
- Dashboard: `src/Account.test.tsx` (sign-up) and `src/GoLive.test.tsx`.
