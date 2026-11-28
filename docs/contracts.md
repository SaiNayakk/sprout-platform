# Contracts

Every API and event is defined in [sprout-contracts](https://github.com/SaiNayakk/sprout-contracts)
before any code implements it.

- **APIs**: OpenAPI 3.0, one file per service and major version (`identity-v1.yaml`).
- **Events**: JSON Schema 2020-12, one file per event and version (`identity/user-registered.v1`),
  each with an example that CI validates against it.

## Contracts are enforced, not documented

| Where | What is checked |
|---|---|
| Contracts CI | Every spec parses, every event example matches its schema, and **no breaking change** against the last release (`openapi-diff`). A breaking change needs a new major version. |
| Service tests | Every response the service returns in its tests is validated against the contract it claims to implement. A field renamed in code but not in the contract fails the build. |
| Pre-prod | The end-to-end suite exercises the released services through the gateway. |

## Versioning

Contracts are released as git tags and published as a Maven artifact. A service depends on an exact
contract version. Additive changes (a new optional field, a new response) are minor versions; anything
that could break an existing client is a new major version served side by side.

| Contract | Version | Implemented by |
|---|---|---|
| Identity API v1 | `identity-v1.yaml` | sprout-identity |
| Market Data API v1 | `marketdata-v1.yaml` | sprout-marketdata |
| Accounts API v1 | `accounts-v1.yaml` | sprout-accounts |
| Ledger API v1 | `ledger-v1.yaml` | sprout-ledger |
| Payments API v1 | `payments-v1.yaml` | sprout-payments |
| Orders (OMS) API v1 | `oms-v1.yaml` | sprout-oms |
| Plans API v1 | `plans-v1.yaml` | sprout-plans |
| Habits API v1 | `habits-v1.yaml` | sprout-habits |
| Goals API v1 | `goals-v1.yaml` | sprout-goals |
| Rewards API v1 | `rewards-v1.yaml` | sprout-rewards |
| Statements API v1 | `statements-v1.yaml` | sprout-statements |
| Reconciliation API v1 | `recon-v1.yaml` | sprout-recon |
| Settlement API v1 | `settlement-v1.yaml` | sprout-settlement |
| Sandbox API v3 (`v1`, `v2` deprecated) | `sandbox-v3.yaml` | sprout-sandbox |
| Sprout Bank API v1 | `bank-v1.yaml` | sprout-bank |
| Sprout Stock Exchange API v1 | `exchange-v1.yaml` | sprout-exchange |
| Sprout Clearing Corporation API v1 | `clearing-v1.yaml` | sprout-clearing |
| Sprout Depository API v1 | `depository-v1.yaml` | sprout-depository |
| `identity.user.registered` v1 | event schema | sprout-identity |
| `marketdata.tick` v1 | event schema, on NATS subject `md.tick.<SYMBOL>` | sprout-marketdata |

Example: identity `v0.2.1` started returning `503` with `Retry-After` when its database is unreachable
(see [CHAOS-01](testing/chaos.md#chaos-01)). That was added to the contract first, as `v0.2.0`, and the
breaking-change check confirmed it was compatible.
