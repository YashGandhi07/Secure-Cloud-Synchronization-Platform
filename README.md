# PersonalCloud

A small cloud for my own applications: accounts, consent-based offline-first synchronisation, file storage, configuration, monitoring, tested backups and one management portal. Everything runs on Supabase's Free plan.

**Status, 26 December 2026: the Supabase version is built and passes its tests locally and on GitHub. It isn't on the live project yet.** The earlier version still runs on Azure (branch `main`) until its records are moved, compared and its removal is approved. This is a student-scale system, not reviewed by anyone outside.

```bash
scripts/dev.sh up        # a complete Supabase on this computer (needs Docker, Node and Python 3.12+)
scripts/dev.sh portal    # the management portal for it: http://127.0.0.1:8099
scripts/dev.sh test      # everything below, against it
scripts/dev.sh down
```

| Check | What it does |
|---|---|
| `scripts/dev.sh test` | 82 tests against a real local Supabase: sync, accounts, files, administration, isolation, killed parts, disaster restore |
| `python scripts/mutants.py` | Breaks 35 rules one at a time; the tests must notice each |
| `scripts/two-devices.sh` | Two real devices, one account: PASS or FAIL |
| `scripts/uptime.py URL` | The live project, from outside |
| `python backup/cloud_backup.py drill FOLDER` | Restores the newest backup and compares every table and file |

Read [docs/PROJECT_HANDOFF.md](docs/PROJECT_HANDOFF.md) first. Then: [architecture](docs/ARCHITECTURE.md), [API](docs/API.md), [security](docs/SECURITY.md), [operations and recovery](docs/OPERATIONS.md), [what the Free plan can't do](docs/FREE_PLAN.md), [applications](docs/INTEGRATIONS.md).
