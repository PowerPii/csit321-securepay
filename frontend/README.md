# Frontend

Three separate Vite + React + TypeScript builds, so the payment page stays small and auditable.

| Folder | What | Dev port |
| --- | --- | --- |
| `checkout/` | Hosted checkout bundle. No UI library, no third-party scripts, strict CSP with nonces and SRI on built assets. | 5173 |
| `dashboard/` | Merchant operator, administrator and analyst SPA (MUI, React Router, TanStack Query). | 5174 |
| `website/` | Public marketing site, built into the server's Caddy image and served at `www.securepaysg.me` (see `website/README.md`). | 5175 |
| `brand/` | Branding kit: the SecurePay mark (every favicon), logos, PNGs for slides, colour tokens (see `brand/README.md`). | |

API types are generated from `contracts/openapi/gateway.yaml` into `contracts/generated/`, not written by hand.

```bash
cd checkout && npm install && npm run dev
```
