# PersonalCloud

A small cloud for my own applications: accounts, consent-based offline-first synchronisation, file storage, configuration, monitoring, tested backups and one management portal. Everything runs on Supabase's Free plan.

**Status, 26 December 2026: live on Supabase.** Every record of the earlier Azure version was moved and compared. That version stays until its removal is approved. Registration is closed. This is a student-scale system, not reviewed by anyone outside.

```bash
scripts/dev.sh up        # a complete Supabase on this computer (needs Docker, Node and Python 3.12+)
scripts/dev.sh portal    # the management portal for it: http://127.0.0.1:8099
scripts/dev.sh test      # everything below, against it
scripts/dev.sh down
```

| Check | What it does |
|---|---|
| `scripts/dev.sh test` | Tests against a real local Supabase: sync, accounts, files, administration, isolation, killed parts, disaster restore |
| `python tests/scenarios.py` | 10,000 random histories of several devices: lost, repeated and late requests, crashes. Repeatable by number |
| `python -m pytest tests/live -s` | The live project over the internet, with throwaway accounts |
| `python scripts/load.py` | 100 devices at once; counts lost changes |
| `python scripts/mutants.py` | Breaks 35 rules one at a time; the tests must notice each |
| `scripts/two-devices.sh` | Two real devices, one account: PASS or FAIL |
| `scripts/uptime.py URL` | The live project, from outside |
| `scripts/mac-backup.sh` | Encrypted copy of the live project on this Mac, restored and compared |

Read [docs/PROJECT_HANDOFF.md](docs/PROJECT_HANDOFF.md) first. Then: [architecture](docs/ARCHITECTURE.md), [API](docs/API.md), [security](docs/SECURITY.md), [operations and recovery](docs/OPERATIONS.md), [what the Free plan can't do](docs/FREE_PLAN.md), [applications](docs/INTEGRATIONS.md).
