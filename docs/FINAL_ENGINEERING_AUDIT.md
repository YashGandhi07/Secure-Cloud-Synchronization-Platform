# Final engineering audit

28 December 2026. The project about itself; nobody outside has reviewed it. No personal data or keys are in this file.

- **Verified:** tried, with the evidence named
- **Partially verified:** works, but a part was never tried or is missing
- **Failed:** tried, and it doesn't work. Nothing has this status today; what failed and was repaired is in the [handoff](PROJECT_HANDOFF.md#defects-found-by-testing-and-what-they-teach)
- **Not implemented:** with the reason
- **Awaiting user approval**

For somebody who checks this from outside: [review guide](REVIEW.md).

## Components

| Component | Source | Status | Evidence, and what is missing |
|---|---|---|---|
| Accounts, second factor, recovery codes, devices | `…02_functions.sql`, `functions/account` | **Verified** | `test_accounts.py` |
| Public registration, email verification | `config.jsonc` | **Not implemented** | Closed on purpose; needs an email service and a domain |
| Consent | `consent_give`, `consent_withdraw` | **Verified** | `test_sync.py`: nothing syncs without it; withdrawing erases, also during a write |
| Synchronisation | `sync_push`, `sync_pull` | **Verified** | 10,000 histories, now with files, 0 failed; `test_sync.py` |
| Conflicts | `merge` in three languages | **Verified** | `merge-cases.json`, mixed devices on a bad network. Two defects with files found and repaired on 27 December: `test_a_file_changed_on_two_devices_is_never_mixed`, `test_a_file_known_only_by_name_gives_way` |
| "Saved, on the server, backed up" kept apart | `pending`, `backup_time` | **Verified** | `examples/notes`, tried in a browser |
| Private beta: invitations, feedback, usage, limits, readiness | `…beta.sql`, `functions/account`, `examples/notes` | **Partially verified** | Live since 28 December, closed: [report](DEPLOYMENT_REPORT.md#the-private-beta-28-december-2026). The journey with an invitation only locally: `test_beta.py`, eleven rules broken on purpose, the whole way by hand in Chrome. No real user yet |
| Files, up to 50 MB per person | `file_begin`, `file_done`, `functions/files` | **Verified** | hash computed by the server, half-finished uploads, quota, clean-up. An upload continues by piece of 4 MB |
| Encryption on the device | `decode_change` | **Partially verified** | The server refuses readable data for such applications (tested). No client encrypts |
| Python client | `clients/python` | **Verified** | 92% of lines run in tests; 9 broken rules noticed |
| TypeScript and Swift clients | `clients/typescript`, `clients/swift` | **Verified** on Mac, Node and browser | the same tests as Python in `test_languages.py`. Swift on an iPhone was never tried |
| Reference application | `examples/notes` | **Verified** | by hand in Chrome with two devices |
| Isolation of people | policies, functions | **Verified** | `test_the_database_itself_separates_people`, `tests/live` |
| Portal | `portal/`, `public.admin` | **Partially verified** | Every section opened locally with an administrator and second factor; the functions behind it are tested. No automatic tests of the page; never signed in to on the live project, since the administrator's account is yours to make |
| Monitoring and incidents | `cloud.watch` | **Verified** | `test_problems_become_incidents_and_end`; live, all 2,907 runs of the scheduled jobs in the 24 hours until 04:56 UTC on 28 December succeeded; 825 requests, 0 failed, no open incident |
| Watching from outside | `watch.yml`, `scripts/backup-timer.sh` | **Verified** | GitHub starts only a few of its scheduled runs, so the Mac asks, too. On 27 December at 20:56 UTC the timer started a backup with nobody involved ([run](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/runs/52170272178)): 32 tables, 33,383 rows and 21 files, restored without a difference at GitHub and again from nothing on the Mac. Not seen yet: a backup started because its 11 hours were over, without the time being moved |
| Consistency check | `…consistency.sql` | **Verified** | each fault caused in a test; first live run without finding |
| Backups | `backup/cloud_backup.py` | **Verified** | restored and compared each time; last at GitHub on 28 December, after the beta was deployed: 36 tables, 36,330 rows, 24 files ([run](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/runs/52217973554)) |
| Recovery with devices | clients, `restored_at` | **Verified** locally | in three languages |
| Recovery from a total loss | `scripts/recovery-exercise.py` | **Partially verified** | From nothing, with the archive and the key only: 10 s, 33,384 rows and 21 files without a difference, sign-in works. In a new *hosted* project it was not tried |
| Failed deployments | `scripts/deploy.sh` | **Verified** | failing migration, killed connection, failed release: `test_deploy.py` |
| NORTHFLINT | `bridges/northflint.py` | **Verified** on the Mac | offline readings are sent later. Not tried on the Windows PC |
| IntegrityCore | its own repository | **Verified** | 42 correct, 0 wrong, 3 not old enough to be in a backup; the daily run waits to be switched on |
| Migration from Azure | `scripts/move-from-azure.py` | **Verified** | 25,499 rows and 12 files identical |
| Retiring Azure | both resource groups | **Verified** | Deleted on 27 December after approval; the subscription has no resource left. Before: all 47 old backups opened with the key kept outside Azure |
| Load | `scripts/load.py` | **Partially verified** | Live: 100 devices for 40 s. Locally: the same for 45 minutes, 107,432 requests, all answered, 0 confirmed changes lost. 72 hours weren't run |
| Security | [threat model](THREAT_MODEL.md) | **Partially verified** | 55 of 55 broken rules noticed; no secret in the history, no known hole in a dependency. Supabase's own security check: no errors, 15 warnings, [explained](DEPLOYMENT_REPORT.md#the-private-beta-28-december-2026). The hosted database refuses connections without encryption since 28 December, 05:22 UTC; none of 75 requests failed during the change, and the live tests, both integrations and a restored backup (36 tables, 37,206 rows, 27 files) passed after it. No outside review |

## The earlier "unanswered requests"

On Azure some waiting requests were never answered while the server's log was clean. Giving each request an id showed that the server *had* answered; the loss was in the path. It was repaired there (360 of 360, then 449 of 449 under
load). On Supabase nothing waits that way any more, and the load test counts: 1,568 sent, 1,568 answered.

## Commands and results

| Command | Result |
|---|---|
| `scripts/dev.sh test` | 139 passed |
| `python tests/scenarios.py --count 10000 --first 60000` | failed: 0, 198 s |
| `python scripts/load.py --local --seconds 2700` | 53,716 pushes and as many pulls, every answer 200; P99 34 ms, worst 79 ms; 0 confirmed changes lost |
| `python scripts/recovery-exercise.py` | different: none, 10 s |
| `python scripts/mutants.py` | 55 of 55 caught |
| `python -m pytest tests/live` | 7 passed, 28 December |
| `python scripts/beta-check.py https://yash-notes-beta.vercel.app` | 10 of 10, 28 December |
| `scripts/two-devices.sh --github` | [PASS](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/runs/52053556291) |
| Backup and restore at GitHub | [success](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/runs/52148331766) |
| CI on `main` | [all runs](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/workflows/ci.yml?query=branch%3Amain) |

## The code, measured

Without documents and their images:

| | Files | Lines |
|---|---|---|
| Python (client, backup, scripts, tests) | 27 | 4,132 |
| SQL | 7 | 1,131 |
| TypeScript | 7 | 825 |
| Swift | 5 | 654 |
| JavaScript | 3 | 457 |
| Shell | 7 | 129 |
| Workflows | 6 | 146 |

- **Repeated code** (jscpd, 27 December): 6 lines, 0.09%. It doesn't see that three clients have the same logic in three languages; that repetition is intended.
- **Complexity** (radon, Python, 27 December): 4.3 on average. Highest: one random history in the tests, 31. In the client `_push`, 17; the former `_receive`, 27, was split into receiving and settling.
- **Coverage:** 92% of the Python client. Lines of SQL, TypeScript, Swift and of programs run as processes aren't measured; the mutants test the SQL rules.
- **Azure:** its 59 files were removed; tag `azure-final`.

## Risks that remain

1. One person's accounts (Supabase, GitHub, Mac) open everything. Two-factor sign-in on them matters more than any code here.
2. The Free plan can change or pause the project.
3. Backups need GitHub's unreliable schedule or a Mac that is awake now and then.
4. Supabase can read the data, as long as no client encrypts.

## Waiting for the owner

A second factor for the administrator's account, which exists but has none, and at Supabase, GitHub and Vercel; a copy of the backups on a separate disk and the key in a password manager; reading the privacy notice. Until then the database refuses to create an invitation.

## Cost

$0 out of pocket. Supabase is the only backend; GitHub runs tests and keeps the twelve-hourly backups.
GitHub minutes used in December until the 28th at 04:20 UTC, by adding up every job in the private repositories: 1,562 of 2,000 (minutes on a Mac count ten times). Supabase is on the Free plan without a payment method, GitHub within its free minutes, and nothing is left at Azure.
