# SecurePay website

Public marketing site for SecurePay: Home, Product, Developers, Security, Pricing, About, Contact, Help, Status, Privacy, Terms, Seller terms and Refund policy. Vite + React + TypeScript + MUI, React Router. It is a static site, built into the public server's Caddy image and served at `www.securepaysg.me` (on Vercel until 2 Dec 2026). The only call to the gateway is the Status page (`/status`), which reads the public `GET /status.json` every 60 seconds and says "We can't reach SecurePay" when that fails. The Developers pages (`/developers` guides with the SDK section, `/developers/api` reference and `/developers/api/explorer`, the interactive OpenAPI reference served from `public/openapi/`) only link to the live gateway for merchant sign-up.

```bash
npm install
npm run dev      # http://localhost:5175
npm run build    # type-check and build to dist/
```

## Deploying

The site is part of the server deploy, not a separate one. `deploy/caddy/Dockerfile` builds it
(`npm ci && npm run build`) next to the checkout and dashboard bundles, and Caddy serves
`dist/` at `www.<DOMAIN>`, with the bare `<DOMAIN>` redirecting there (`deploy/Caddyfile.prod`,
`(website)`). Unknown paths get `index.html`, so routes like `/pricing` work on reload. A merge
to `main` reaches the live site with the usual deploy (`deploy/auto-deploy.sh`); staging serves
`dev`'s copy at `staging.securepaysg.me`. Moving it off Vercel: `deploy/RUNBOOK.md` section 15.

Build-time settings, passed by `deploy/compose.prod.yaml`:

| Variable | Set from | Used for |
| --- | --- | --- |
| `VITE_GATEWAY_URL` | `https://gateway.${DOMAIN}` | Base URL in code samples, sign-up and dashboard links, status page |
| `VITE_SHOP_URL` | `https://shop.${DOMAIN}` | Links to the Volt & Co. demo shop |
| `VITE_CONTACT_EMAIL` | `WEBSITE_CONTACT_EMAIL` in `deploy/.env` (optional) | The contact form opens the visitor's email app addressed to it. Unset: the form says nothing was sent and points to the developer guide and status page |

Without them (`npm run build` on a laptop) the links default to the production names.
`vercel.json` is kept only so the old Vercel project still builds if it is ever needed again.

## Content

Product facts (limits, timings, test cards, webhook events, team) are in `src/content/site.ts`, code samples in `src/content/snippets.ts`, and the API reference (endpoints, objects, events, error codes) in `src/content/apiReference.ts`. They come from `docs/MVP-SCOPE.md`, `contracts/API-CONTRACT.md`, `simulator/apps/operations/test_cards.py` and the URS. Update them when those change.

The privacy policy (`src/pages/Privacy.tsx`) states what the demo keeps, for how long and with which providers (Google Cloud Singapore, Resend, GitHub; Vercel until 2 Dec 2026), taken from `gateway/apps/security/retention.py`, the vault purge and the cookies the apps set. Keep it in step when those change. The seller terms (`SellerTerms.tsx`), the refund policy (`RefundPolicy.tsx`) and the help centre (`src/content/help.ts`, shown by `Help.tsx` at `/help` and `/help/<slug>`) take their fees, limits and waits from `HELP_FACTS` in `help.ts`, which mirrors `GATEWAY_RULES` in `gateway/config/settings.py`: change both together. Help articles are for real sellers and shoppers, so they don't use test, sandbox or demo wording (a test checks). The public OpenAPI files in `public/openapi/` are generated: run `python contracts/bundle_openapi.py` after changing the API contract.

The site must keep saying that SecurePay is a student project, not a licensed payment provider, and that pricing is illustrative (the top banner, footer, Pricing page and the About page's `#disclaimer` section).
