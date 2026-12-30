# CLAUDE.md: how to find your way around SecurePay

Notes for AI assistants (and new teammates) working in this repo. Read this first, then the
README of the part you are changing. Keep this file short: it is a map, not a manual.

## What this is

SecurePay: a student payment gateway with fraud screening (CSIT321 final year project,
group FYP-26-S4-36). Not a licensed payment service; never use real card data.

## Branches (see BRANCHING.md)

- `main` = production (v1, live at `securepaysg.me`). Only v1 fixes and docs, by pull request.
- `dev` = v2. One pull request per feature into `dev`; the staging server
  (`*.staging.securepaysg.me`) runs `dev`. v2 reaches `main` by one PR `dev -> main`.
- A v1 fix: branch from `main`, PR into `main`, then a "Sync main into dev" PR (merge commit).
- The old `staging` branch is frozen history. Never push to `main` or `dev` directly.
- GitHub repo name for API calls: `powerpii/csit321-securepay` (the old name `csit321-secure-pay`
  redirects but refuses writes).

## Repo map

| Path | What | Start with |
| --- | --- | --- |
| `gateway/` | Django 5.2 + DRF gateway: merchant API, hosted checkout API, dashboard API, vault, risk, outbox worker (`manage.py run_worker`) | `gateway/README.md` |
| `gateway/apps/<app>/` | One Django app per area (table below) | the app's `__init__.py` docstring states its rule |
| `gateway/acceptance/` | Acceptance tests numbered after the URS (NFRs) | `gateway/acceptance/README.md` |
| `gateway/config/settings.py` | Settings; every business number is in `GATEWAY_RULES` | |
| `simulator/` | Card network / issuer simulator (own Django project, own DB) | `simulator/README.md` |
| `merchant/` | Demo shop "Volt & Co." (own Django project) | `merchant/README.md` |
| `frontend/checkout` | Hosted checkout, customer accounts, guest status (Vite + React TS) | `frontend/README.md` |
| `frontend/dashboard` | Staff + merchant dashboard (React + MUI) | |
| `frontend/bank` | v2 sandbox bank "Kopi Bank" (bank.staging) | `docs/v2/BANK.md` |
| `frontend/website` | Marketing website, served by the server's Caddy image (not Vercel since 2 Dec 2026) | `frontend/website/README.md` |
| `frontend/brand` | Logo, colours, tokens | `docs/BRAND.md` |
| `contracts/` | API, simulator and network contracts + JSON schemas; the only code shared between services (with `research/features/`) | `contracts/README.md` |
| `research/` | Fraud model training, feature schema, evaluation, model card | `research/README.md` |
| `sdk/node` | Node.js SDK, published on npm as `securepaysg` | `sdk/node/README.md` |
| `deploy/` | Compose files, Caddy, server scripts (`demo.sh`, `auto-deploy.sh`, `staging-deploy.sh`, backups, rollback) | `deploy/RUNBOOK.md`, `deploy/STAGING.md` |
| `tests/` | Cross-service integration, load, browser, a11y, TLS tests and the test-report builder | `tests/integration/README.md` |
| `chaos/`, `redteam/`, `agent/`, `zk/` | v2 tools: self-healing drill, red-team scenarios, agentic-payments demo agent, ZK over-18 circuit | `docs/v2/SELF-HEALING.md`, `RED-TEAM.md`, `AGENTIC.md`, `ZK-AGE.md` |
| `docs/` | Project docs; index in `docs/README.md` | `docs/README.md` |

### Gateway apps and their v2 doc

`payments` (state machine, idempotency) · `checkout` · `vault` (only place that decrypts card
data) · `risk` (rules -> model -> policy) · `events` (outbox, webhooks) · `refunds` ·
`reconciliation` · `merchants` · `accounts` · `customers` · `guest` · `internal` (staff and
dashboard endpoints, sales, export) · `audit` · `security` · `status` · `common` · `apilog`
(merchant API request log). v2: `disputes` (CHARGEBACKS) · `tokens` (NETWORK-TOKENS) · `routing`
(ROUTING) · `resilience` (SELF-HEALING) · `agecheck` (ZK-AGE) · `mandates` (AGENTIC) · `passkeys`
(PASSKEYS) · `issuing` (ISSUING) · `ledger` (LEDGER) · `links` (PAYMENT-LINKS, TAKE-PAYMENT) · `fx` (FX) ·
`redteam` (RED-TEAM). Docs are `docs/v2/<NAME>.md`.

## Rules that reviewers and tests enforce (CONTRIBUTING.md)

1. Card number, CVV and secrets only inside `gateway/apps/vault`; never in logs, audit, outbox, features or fixtures.
2. Every merchant or staff query is scoped to the caller; add a negative test (other merchant gets 404).
3. Every payment state change goes through `apps/payments/states.check_transition` and writes the outbox row in the same transaction.
4. State-changing merchant API calls require `Idempotency-Key`.
5. Business numbers come from `settings.GATEWAY_RULES`.
6. No imports across gateway / simulator / merchant; share only `contracts/` and `research/features/`.
7. A new gateway endpoint must be added to the MATRIX in `gateway/acceptance/test_nfr_confidentiality.py`, or that test fails.

## Checks (what CI runs)

```bash
bash .github/ci-python.sh gateway      # also simulator, merchant: ruff, check, makemigrations --check, pytest, pip-audit, bandit
bash .github/ci-frontend.sh dashboard  # also checkout, bank, website, sdk: npm ci, tsc, lint, tests, build, audit
python contracts/check.py              # contract schemas and examples
python tests/report/build_report.py --check
```

Python tests need PostgreSQL (`docker compose -f deploy/compose.yaml up db`). CI only runs the
parts a change touches (`.github/ci-changes.sh`); a change made only of `.md` files runs no
tests. `ci-ok` is the required check. Python 3.12; dependencies are locked with hashes
(`requirements*.lock`, regenerate with the `uv pip compile` line at the top of each file).

## Running it

Whole stack locally: README "Quick start" (`deploy/compose.yaml`, then `bash deploy/demo.sh seed`).
Test cards: 4242 4242 4242 4242 approves, 4000 0000 0000 0002 declines, 4000 0000 0000 0119 loses the answer.
Server operations (deploy, backup, rollback, demo day, staging): `deploy/RUNBOOK.md` sections 10-15.

## Things that are easy to get wrong

- The live fraud model is `hgb-fs02-2026-11-13` (`research/evaluation/MODEL-CARD-hgb-fs02-2026-11-13.md`).
- Never commit the raw IEEE-CIS dataset (Kaggle competition rules).
- Staging shares the production VM; stop it before a demo: `bash ~/securepay-staging/deploy/staging-deploy.sh --stop`.
- The User Requirement Specification (URS) is frozen; code docs cite its requirement IDs but never change it.
