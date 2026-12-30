# Docs index

Every document in `docs/`, grouped by what you would look for. Service READMEs live next to
their code (see the repo map in [`CLAUDE.md`](../CLAUDE.md)); server operations are in
[`deploy/RUNBOOK.md`](../deploy/RUNBOOK.md) and [`deploy/STAGING.md`](../deploy/STAGING.md).

## Scope, design and architecture

| Doc | What |
| --- | --- |
| [MVP-SCOPE.md](MVP-SCOPE.md) | v1 MVP scope and the six demo stories S1-S6 |
| [architecture/ARCHITECTURE-RECOMMENDATION.md](architecture/ARCHITECTURE-RECOMMENDATION.md) | The chosen architecture (single gateway, outbox worker, simulator, vault, rules -> model -> policy) |
| [architecture/TECH-STACK-PROPOSAL.md](architecture/TECH-STACK-PROPOSAL.md) | Technology stack proposal and diagrams |
| [BRAND.md](BRAND.md) | Brand brief for building screens |
| [PAYMENT-LANGUAGE.md](PAYMENT-LANGUAGE.md) | What each surface calls a payment state |

## v2 features (on `dev`)

| Sprint | Docs |
| --- | --- |
| Sprint 1 | [LEDGER](v2/LEDGER.md) · [MODES](v2/MODES.md) (test and live mode) |
| Sprint 2 | [FX](v2/FX.md) · [ISSUING](v2/ISSUING.md) · [LEARNING-LOOP](v2/LEARNING-LOOP.md) · [PASSKEYS](v2/PASSKEYS.md) · [RED-TEAM](v2/RED-TEAM.md) |
| Sprint 3 | [THREE-DS](v2/THREE-DS.md) · [BANK](v2/BANK.md) (Kopi Bank) · [CHARGEBACKS](v2/CHARGEBACKS.md) · [NETWORK-TOKENS](v2/NETWORK-TOKENS.md) · [ROUTING](v2/ROUTING.md) · [SELF-HEALING](v2/SELF-HEALING.md) · [ZK-AGE](v2/ZK-AGE.md) · [AGENTIC](v2/AGENTIC.md) |
| Coulds | [SETTLEMENT-FILES](v2/SETTLEMENT-FILES.md) · [STREAMING-RISK](v2/STREAMING-RISK.md) · [CONFIDENTIAL-COMPUTING](v2/CONFIDENTIAL-COMPUTING.md) (design note) |
| Small-merchant revision | [SIGN-UP](v2/SIGN-UP.md) · [SIMPLE-VIEW](v2/SIMPLE-VIEW.md) · [PAYMENT-LINKS](v2/PAYMENT-LINKS.md) · [TAKE-PAYMENT](v2/TAKE-PAYMENT.md) · [STATEMENTS](v2/STATEMENTS.md) · [PAYNOW](v2/PAYNOW.md) (simulated) |

## Demos and operations

| Doc | What |
| --- | --- |
| [DEMO-WALKTHROUGH.md](DEMO-WALKTHROUGH.md) | Every demo story step by step |
| [DEMO-DAY.md](DEMO-DAY.md) | Checklist for running the live demo safely |
| [RECOVERY.md](RECOVERY.md) | Recovery rehearsal: start, restore, roll back |
| [RELIABILITY-MEASURES.md](RELIABILITY-MEASURES.md) | Reliability measures shoppers and merchants see |

## Testing and evidence

| Doc | What |
| --- | --- |
| [test-report/README.md](test-report/README.md) | Non-functional test report (URS 4.4), how it is built |
| [test-report/MANUAL-TESTS.md](test-report/MANUAL-TESTS.md) | Manual checks for the NFRs |
| [test-report/SECURITY-SELF-TEST.md](test-report/SECURITY-SELF-TEST.md) | Security self-test, 17-18 Nov 2026 |
| [test-report/ACCESSIBILITY.md](test-report/ACCESSIBILITY.md) | Accessibility and mobile pass |
| [test-report/FIRST-TIME-USER-SESSION.md](test-report/FIRST-TIME-USER-SESSION.md) | First-time user session script |
| `test-report/evidence/` | Raw evidence runs (19-20 Nov 2026) |

## Releases and history

| Doc | What |
| --- | --- |
| [releases/v1.0.0-rc.1.md](releases/v1.0.0-rc.1.md) | v1.0.0 release candidate notes |
| [releases/v1.0.0-rc.1-test-report.md](releases/v1.0.0-rc.1-test-report.md) | Its test report |
| [REFACTORING.md](REFACTORING.md), [CODEBASE-AUDIT.md](CODEBASE-AUDIT.md) | 17 Nov 2026 refactor and structural audit (historical) |
