# Simple seller view (v2 small-merchant revision, 17 Dec 2026)

The M4 assessor asked how a small Singapore shop with no IT team would use SecurePay. The
dashboard now starts such a shop in a simple view.

## What a merchant operator sees

- **Simple view** (developer tools off): Home, Payments, Balance and payouts, Disputes, and the
  other pages they had, without API keys, Webhooks and Issued cards. Each paid payment in the
  payments list and on Home has a **Refund** button that opens the refund screen.
- **Developer tools on**: the full menu, with API keys, Webhooks and Issued cards in a
  **Developers** group at the end.

A **Developer tools** switch at the bottom of the sidebar changes this for the signed-in operator
only. The developer pages stay reachable by their address in either view, so a seller can send a
developer a link. Analysts and administrators are not affected.

## Where the choice lives

`StaffAccount.developer_tools` (nullable). Until an operator chooses, the gateway works it out:
on when the merchant has a webhook endpoint or has used an API key, off otherwise, so a merchant
already built by a developer keeps the full menu and a new seller starts simple.

- `GET /internal/me` returns `developer_tools` (true or false for operators, null for others).
- `POST /internal/me/developer-tools {"on": true | false}` (merchant operators) saves the choice
  and returns `/me`. Anything but a boolean is `400 invalid_field` (`param: on`).

## Disputes in plain words

The Disputes page explains what a dispute is, each reason in plain words ("What this means"),
what proof helps a challenge for that reason, and how many days are left to answer.

Not in this change: an email when a dispute opens (planned for January with the other emails).
