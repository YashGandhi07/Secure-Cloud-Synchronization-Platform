# Deployment report

27 December 2026. Project `euvbdriwwzyowwziirxg`, Supabase Free, Canada. Costs so far: $0; there is no payment method.

## What runs

| | |
|---|---|
| Migrations | 5, up to `20261227000002`; the same as in the repository |
| Functions | `api`, `files`, `account` |
| Jobs in the database | `watch` and `collect` each minute (121 of 121 runs succeeded since the move), `tidy` hourly, `consistency` daily (first run 04:41 UTC, no finding) |
| Registration | closed. All data is made up |
| Database | about 20 MB of 500 |

## The move from Azure

| | |
|---|---|
| Rows | 25,499 in 15 tables, every table identical by count and hash |
| Files | 12, identical by SHA-256 |
| Accounts | keep their ids. Passwords can't move (Argon2id to bcrypt); they are set again |
| Two copies of all Azure backups | on the Mac, with checksums, in `~/PersonalCloud-Backups/azure` |
| Azure itself | still there, waiting for the owner's approval to delete |

Repeat the comparison: `scripts/move-from-azure.py`.

## Checked on the live project

| | Result |
|---|---|
| `tests/live` | 6 of 6: conflict, isolation, files, forged tokens, closed doors, a storm of devices with lost replies |
| Two devices | [passed](BENCHMARKS.md) |
| Backup and restore at GitHub | three times, started by hand, all 32 tables and files identical |
| IntegrityCore | 24 copies correct, 0 wrong, 0 missing, 3 too new for a backup |
| Scheduled runs of "Watch" | **none seen yet.** The four runs so far were started by hand and passed. GitHub left out the turns of 02:07 and 04:07 UTC. Until one is seen, start it by hand once a day |

## Releases

Database, settings, functions, health check: `scripts/deploy.sh`. Each is recorded in the portal, failed ones too. The way back is in [OPERATIONS.md](OPERATIONS.md).
