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
| Scheduled runs of "Watch" | **irregular.** GitHub started two of the turns due on 27 December until 19:18 UTC (11:04 and 17:59, both passed), neither when a backup was due. Since then a timer on the Mac asks, too. On 27 December at 20:56 UTC the timer started a backup with nobody involved ([run](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/runs/52170272178)): 32 tables, 33,383 rows and 21 files, restored without a difference at GitHub and again from nothing on the Mac. For this one turn the timer had been set earlier and told to back up although the last one was only three hours old; its regular turn at 20:41 rightly made none |

## The private beta, 28 December 2026

| | Result |
|---|---|
| Before | Backup and restore test: 32 tables, 36,227 rows identical, 24 files intact |
| Database, functions | `scripts/deploy.sh`: one migration applied, three functions, health check passed |
| After | A new backup, restored at GitHub with the new tables: 36 tables, 36,330 rows identical, 24 files intact |
| `tests/live` | 7 of 7. New: 21 attempts at a code, each with another forged address, are still cut off |
| `scripts/beta-check.py` | 10 of 10: registration closed, only email, no table within reach, administration refuses strangers, page identical to the repository, with its protections and without a secret |
| Policies | 33 of 33 tables in `cloud` have row-level security; without signing in only `app_config` can be called; `code_check` only by the server |
| Supabase's advisor | no errors, 15 warnings: the 12 in the [threat model](THREAT_MODEL.md), two for the new functions `beta` and `feedback_send`, which check the caller first, and no check against leaked passwords |
| Page | https://yash-notes-beta.vercel.app on Vercel's free plan (`hobby`), analytics off; opened in Chrome, the privacy notice is the one in the repository |
| Invitations, testers | 0, 0 |

The first run of `beta-check.py` failed usefully: the obvious address belongs to somebody else. Not tried on the live project: a whole journey with an invitation, because
none can be made before the owner's four confirmations. It was tested on the local stack.

## Releases

Database, settings, functions, health check: `scripts/deploy.sh`. Each is recorded in the portal, failed ones too. The way back is in [OPERATIONS.md](OPERATIONS.md).
