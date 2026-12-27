# Deployment report

27 December 2026. Project `euvbdriwwzyowwziirxg`, Supabase Free, Canada. Costs so far: $0; there is no payment method.

## What runs

| | |
|---|---|
| Migrations | 5, up to `20261227000002`; the same as in the repository |
| Functions | `api`, `files`, `account` |
| Jobs in the database | `watch` and `collect` each minute (all 1,861 runs of the four jobs succeeded until 27 December, 18:39 UTC), `tidy` hourly, `consistency` daily (first run 04:41 UTC, no finding) |
| Registration | closed. All data is made up |
| Database | about 20 MB of 500 |

## The move from Azure

| | |
|---|---|
| Rows | 25,499 in 15 tables, every table identical by count and hash |
| Files | 12, identical by SHA-256 |
| Accounts | keep their ids. Passwords can't move (Argon2id to bcrypt); they are set again |
| All 47 Azure backups and 36 objects | on the Mac, in `~/PersonalCloud-Backups/azure`: checksums right, and every backup opened with the key from the keychain. On 27 December the backups were encrypted again with a new key (`azure-archive-key`), because the old one had been printed into a local work log; contents compared one by one |
| Azure itself | deleted on 27 December 2026 with the owner's approval: both resource groups, and the server's permission on the subscription. No resource is left. The key vault disappears for good on 3 January 2027 |

Repeat the comparison: `scripts/move-from-azure.py`.

## Checked on the live project

| | Result |
|---|---|
| `tests/live` | 6 of 6: conflict, isolation, files, forged tokens, closed doors, a storm of devices with lost replies |
| Two devices | [passed](BENCHMARKS.md) |
| Backup and restore at GitHub | six times, five started by hand and one by the timer; all tables and files identical |
| IntegrityCore | 42 copies correct, 0 wrong, 0 missing, 3 too new for a backup |
| Scheduled runs of "Watch" | **irregular.** GitHub started two of the turns due on 27 December until 19:18 UTC (11:04 and 17:59, both passed), neither when a backup was due. Since then a timer on the Mac asks, too. On 27 December at 20:56 UTC the timer started a backup with nobody involved ([run](https://github.com/YashGandhi07/personal-cloud/actions/runs/52170272178)): 32 tables, 33,383 rows and 21 files, restored without a difference at GitHub and again from nothing on the Mac. For this one turn the timer had been set earlier and told to back up although the last one was only three hours old; its regular turn at 20:41 rightly made none |

## Releases

Database, settings, functions, health check: `scripts/deploy.sh`. Each is recorded in the portal, failed ones too. The way back is in [OPERATIONS.md](OPERATIONS.md).
