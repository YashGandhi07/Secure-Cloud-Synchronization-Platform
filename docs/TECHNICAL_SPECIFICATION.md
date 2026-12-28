# Technical specification

What PersonalCloud must do, how it does it, and where the proof is. Results are in [the audit](FINAL_ENGINEERING_AUDIT.md).

## Purpose

One person's applications should keep the same data on all of that person's devices, work without a network, lose nothing, and not hand the data to every application's author. PersonalCloud is the shared part: accounts, synchronisation, files, configuration, monitoring and backups. It costs nothing to run at a small scale.

It is not a replacement for iCloud. It has no apps for photos or mail, no push notifications, one region, and one administrator.

## Guarantees

| Guarantee | Mechanism | Test |
|---|---|---|
| "Applied" means committed | The answer is the return value of the transaction | `tests/scenarios.py`, `test_a_part_of_the_server_dies` |
| A local save survives a killed program | SQLite or IndexedDB transaction before `put` returns | `test_a_killed_client_loses_nothing` |
| A change is never overwritten silently | Every change names the version it was based on | `test_conflict_returns_the_servers_copy_and_changes_nothing` |
| A repeated request changes nothing | Same content at the next version counts as applied | `test_a_retried_push_is_harmless` |
| A device never skips a change | One counter per person and application, locked while writing | `test_a_cursor_never_skips_a_change_that_commits_late` |
| Nobody reads another person's data | Functions filter by person; row-level security underneath | `test_other_people_see_and_change_nothing`, `test_the_database_itself_separates_people` |
| After a restore, devices bring back what the backup lacks | `restored_at` in every pull | `test_server_restored_from_an_older_backup` |

What "applied" doesn't mean: that a backup contains it. Applications can show the difference with `backed_up_until()`.

## Limits

| What | Limit |
|---|---|
| One item | 48 KB of JSON; 64 pieces of files |
| Items per person and application | 2,000 |
| Changes in one request | 50; a pull returns up to 200 |
| Files | pieces of up to 4 MB; 50 MB per person; 900 MB for everybody |
| Records per person | 10 MB, each counted with 200 bytes extra |
| Earlier versions | 10 per item, for 90 days, 10 MB per person |
| Requests | 300 a minute per person, for sync and for files |
| Access token | 15 minutes |

The limits of Supabase's Free plan are in [FREE_PLAN.md](FREE_PLAN.md).

## Interfaces

| For | Interface | Document |
|---|---|---|
| Applications | Python, TypeScript and Swift clients, or the plain web API | [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md), [API.md](API.md) |
| Machines and programs | Edge Function `api` under `/v1`, with scoped credentials | [API.md](API.md) |
| The administrator | The portal, on their own computer | [OPERATIONS.md](OPERATIONS.md) |

## Environments

| | Local | Hosted |
|---|---|---|
| What | The whole of Supabase in Docker, `scripts/dev.sh up` | Project in Canada, Free plan |
| Data | Made up; erased by every test run | Real accounts, once they exist |
| Migrations | the same files | the same files, sent by `scripts/deploy.sh` |
| Destructive tests | here only; the test suite refuses any other address | never |

## Not included

Push notifications, public registration, email to other people, collaborative documents, several regions, and encryption by the clients themselves. Reasons are in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
