# Final engineering audit

27 December 2026. The project about itself; nobody outside has reviewed it. No personal data or keys are in this file.

- **Verified:** tried, with the evidence named
- **Partial:** works, but a part was never tried or is missing
- **Not implemented:** with the reason

## Components

| Component | Source | Status | Evidence, and what is missing |
|---|---|---|---|
| Accounts, second factor, recovery codes, devices | `…02_functions.sql`, `functions/account` | **Verified** | `test_accounts.py` |
| Public registration, email verification | `config.jsonc` | **Not implemented** | Closed on purpose; needs an email service and a domain |
| Consent | `consent_give`, `consent_withdraw` | **Verified** | `test_sync.py`: nothing syncs without it; withdrawing erases, also during a write |
| Synchronisation | `sync_push`, `sync_pull` | **Verified** | 10,000 histories, 0 failed; `test_sync.py` |
| Conflicts | `merge` in three languages | **Verified** | `merge-cases.json`, mixed devices on a bad network |
| "Saved, on the server, backed up" kept apart | `pending`, `backup_time` | **Verified** | `examples/notes`, tried in a browser |
| Files, up to 200 MB per person | `file_begin`, `file_done`, `functions/files` | **Verified** | hash computed by the server, half-finished uploads, quota, clean-up. An upload continues by piece of 4 MB |
| Encryption on the device | `decode_change` | **Partial** | The server refuses readable data for such applications (tested). No client encrypts |
| Python client | `clients/python` | **Verified** | 92% of lines run in tests; 7 broken rules noticed |
| TypeScript and Swift clients | `clients/typescript`, `clients/swift` | **Verified** on Mac, Node and browser | the same tests as Python in `test_languages.py`. Swift on an iPhone was never tried |
| Reference application | `examples/notes` | **Verified** | by hand in Chrome with two devices |
| Isolation of people | policies, functions | **Verified** | `test_the_database_itself_separates_people`, `tests/live` |
| Portal | `portal/`, `public.admin` | **Partial** | Every section opened locally with an administrator and second factor; the functions behind it are tested. No automatic tests of the page; never signed in to on the live project, since the administrator's account is yours to make |
| Monitoring and incidents | `cloud.watch` | **Verified** | `test_problems_become_incidents_and_end`; 121 of 121 runs live |
| Watching from outside | `watch.yml` | **Partial** | Passed each time it was started by hand; a stopped monitor is noticed (tested). GitHub's schedule started one of the first eight runs (11:04 UTC on 27 December, passed), and no backup yet. Since then it is asked hourly |
| Consistency check | `…consistency.sql` | **Verified** | each fault caused in a test; first live run without finding |
| Backups | `backup/cloud_backup.py` | **Verified** | restored and compared each time: 32 tables, 26,103 rows, 15 files; again on 27 December with the newest migration |
| Recovery with devices | clients, `restored_at` | **Verified** locally | in three languages. A new hosted project after a total loss was **not** tried |
| Failed deployments | `scripts/deploy.sh` | **Verified** | failing migration, killed connection, failed release: `test_deploy.py` |
| NORTHFLINT | `bridges/northflint.py` | **Verified** on the Mac | offline readings are sent later. Not tried on the Windows PC |
| IntegrityCore | its own repository | **Verified** | 24 correct, 0 wrong; the daily run waits to be switched on |
| Migration from Azure | `scripts/move-from-azure.py` | **Verified** | 25,499 rows and 12 files identical |
| Load | `scripts/load.py` | **Partial** | 100 devices for 40 s. The 72-hour test wasn't run: it would use more than a month's traffic |
| Security | [threat model](THREAT_MODEL.md) | **Partial** | 42 of 42 broken rules noticed; no outside review |

## The earlier "unanswered requests"

On Azure some waiting requests were never answered while the server's log was clean. Giving each request an id showed that the server *had* answered; the loss was in the path. It was repaired there (360 of 360, then 449 of 449 under
load). On Supabase nothing waits that way any more, and the load test counts: 1,568 sent, 1,568 answered.

## Commands and results

| Command | Result |
|---|---|
| `scripts/dev.sh test` | 120 passed, 100 s |
| `python tests/scenarios.py --count 10000 --first 20000` | failed: 0, 198 s |
| `python scripts/mutants.py` | 42 of 42 caught. A first run had three disturbed by a deadlock between the tests' cleaning and the job of the minute; the cleaning was repaired |
| `python -m pytest tests/live` | 6 passed |
| `scripts/two-devices.sh --github` | [PASS](https://github.com/YashGandhi07/personal-cloud/actions/runs/52053556291) |
| Backup and restore at GitHub | [success](https://github.com/YashGandhi07/personal-cloud/actions/runs/52063897625) |
| CI on `main` | [success](https://github.com/YashGandhi07/personal-cloud/actions/runs/52056367298), at `de79708` |

## The code, measured

Without the Azure version and documents:

| | Files | Lines |
|---|---|---|
| Python (client, backup, scripts, tests) | 23 | 3,700 |
| SQL | 6 | 918 |
| TypeScript | 7 | 768 |
| Swift | 5 | 647 |
| JavaScript | 3 | 377 |
| Shell | 11 | 242 |
| Workflows | 6 | 146 |

- **Repeated code** (jscpd): 6 lines, 0.09%. It doesn't see that three clients have the same logic in three languages; that repetition is intended.
- **Complexity** (radon, Python): 4.3 on average. Highest: `Cloud._receive` and one random history, 27 each. `_receive` is the function to be careful with; random histories cover its branches.
- **Coverage:** 92% of the Python client. Lines of SQL, TypeScript, Swift and of programs run as processes aren't measured; the mutants test the SQL rules.
- **Left from Azure:** 59 files, 5,440 lines in `platform`, `infra`, `deploy` and some scripts. They go once deleting Azure is approved.

## Risks that remain

1. One person's accounts (Supabase, GitHub, Mac) open everything. Two-factor sign-in on them matters more than any code here.
2. The Free plan can change or pause the project.
3. GitHub's schedule isn't reliable. It leaves out most turns, so neither the outside watch nor the twelve-hourly backup may be taken for granted.
4. Supabase can read the data, as long as no client encrypts.

## Waiting for the owner

Approval to delete the Azure resources; the administrator's account; a copy of the backups on a separate disk and the key in a password manager.
