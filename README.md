# PersonalCloud

A small, self-run cloud for my own applications: accounts, consent-based offline-first synchronisation, file storage, configuration, monitoring, tested backups and one management portal. Built for the Azure for Students allowance.

**Status, 26 December 2026: running on one Azure server in Illinois, tested there with made-up data, closed to new accounts.** It is a student-scale system without redundancy. No outside party has reviewed its security. Results: [completion report](docs/DEPLOYMENT_REPORT.md).

```bash
scripts/dev.sh up                                  # portal http://127.0.0.1:8090/admin, caught email http://127.0.0.1:8025
scripts/dev.sh manage create-admin you@example.org # asks for a password; the portal then asks for a second factor
scripts/dev.sh down
```

| Check | What it runs |
|---|---|
| `scripts/test.sh` | Lint and 64 API tests against a real PostgreSQL |
| `scripts/e2e.sh` | 16 tests of a throwaway copy of the whole stack: killed database, client and API, lost replies, and a server restored from an older backup |
| `scripts/test-deploy.sh` | 23 checks of the real server script: releases, rollback, crash, and moving the database to another server |
| `tests/live/` | 12 tests over the internet, and `crash.py`, which crashes the real server while a device writes |
| `scripts/device-test.py` | Two real devices, one account: PASS or FAIL |
| `scripts/uptime.py URL` | The live server, from outside |
| `scripts/load.py` | Load test that also checks no acknowledged change was lost |
| `scripts/azure-inspect.py` | What the signed-in Azure subscription allows; read-only |
| `python3 scripts/mutants.py` | Plants 24 bugs one at a time; the tests must catch each |
| `cd infra && ../.tools/bin/terraform test` | Infrastructure rules, offline |

Read [docs/PROJECT_HANDOFF.md](docs/PROJECT_HANDOFF.md) first. Then: [architecture](docs/ARCHITECTURE.md), [API](docs/API.md), [security](docs/SECURITY.md), [Azure plan and costs](docs/AZURE_PLAN.md), [operations and recovery](docs/OPERATIONS.md), [applications](docs/INTEGRATIONS.md).
