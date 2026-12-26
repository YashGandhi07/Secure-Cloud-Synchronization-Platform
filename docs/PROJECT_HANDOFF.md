# Project handoff

Last updated 26 December 2026. Written so you can learn the system and explain it.

## State

Running on Azure for private use: see the [completion report](DEPLOYMENT_REPORT.md) for what was verified where, what was never run and what is blocked. NORTHFLINT and IntegrityCore are connected. LYRA isn't, by your decision, and nothing in it was changed.

Everything is committed and pushed to the private repository `YashGandhi07/personal-cloud`, where the tests run on every push.

## Running it yourself

| When | Do |
|---|---|
| Weekly | Open the portal: Overview, Incidents, Data. Run `python3 scripts/uptime.py https://SERVER` |
| Monthly | Azure portal, Education, Overview: credit. Run IntegrityCore's check. `scripts/test.sh` after rebuilding, to pick up updated base images, then release |
| Something is wrong | The table in [operations](OPERATIONS.md) |
| Your home address changes | The portal answers 404; operations says what to change |

## Reading order

1. `platform/migrations/0001_initial.sql`: the data model and who may see what.
2. `platform/app/routes_apps.py`, `push` and `pull`: the heart of sync. Then `clients/python/personal_cloud.py`, `_receive` and `_push`: the other half.
3. `platform/app/routes_auth.py`, `refresh`.
4. `platform/app/backup.py`, `drill`.
5. `deploy/server-deploy.sh`, `activate`.
6. `infra/main.tf`.
7. `tests/storm.py`: 60 lines that say what sync promises.

Try it: run two Python clients, stop the stack, edit the same item in both, start it again, and watch the conflict in the portal's Sync page.

## Defects found by testing, and what they teach

| Found | Lesson |
|---|---|
| The portal's address allowlist never applied, because Caddy orders directives itself | Test the configured system, not the configuration file |
| A database outage raised no incident, because incidents were stored in that database | A monitor mustn't depend on what it monitors |
| A reply lost during token renewal looked like theft and signed the person out | Distributed systems must tell "lost" from "malicious" |
| After sync was turned off and on, other devices never sent their data again | Cached knowledge about a server needs a way to become invalid |
| The merge dropped an edit when the other side had deleted the field | Try every combination of edit, delete and unchanged |
| Two security rules could be removed without a test failing | Passing tests say little until you have seen them fail |
| FastAPI sent "saved" before the database had committed | Know what your framework does by default; test the order, not just the result |
| 110 requests failed while the processor was idle | Holding one resource while waiting for another can stop everybody |
| Restoring failed on a server that had nothing yet | Rehearse the disaster itself, not only its parts |
| After a restore, devices never sent back what the backup lacked | A backup that restores isn't yet a system that recovers |
| Restoring crashed on a device that knew a file but never opened it | Test the disaster with several devices in different states |
| Nothing would have noticed a dead alerting process | Ask of every monitor: who watches it? |
| A refused cost query also hid the list of resources | One failing source shouldn't take the others with it |
| A test script reported failure after passing | Check the exit code, not only the output |
| Some waiting requests got no answer, and the server's log was clean | "Answered" and "received" are different facts. Give each request an id, then look at the connection itself |
| The first repair of that changed nothing | Repeat the measurement that showed the fault before believing the fix |
| The deployment test passed on the Mac and failed on Linux | Run it where it will really run |
| Azure listed the database as available and then had no capacity | "Offered" isn't "available"; keep a second plan |

## Questions to be ready for

- *Why not last-write-wins?* It loses data silently, and device clocks can't be trusted.
- *Why lock a row per person?* Sequence numbers are handed out before commit; without the lock a reader can skip a change.
- *How can the administrator run it without reading data?* Policies in the database, and totals from one function. Whoever controls the server itself could still read it; only encryption on the device would prevent that.
- *How do you know backups work?* Every day the off-server copy is restored and compared table by table, and a separate program checks data it invented itself.
- *What happens if the server burns down?* A new one is built from code, the last hourly backup is restored, and devices send back what is newer. The parts are tested; a new virtual machine isn't.
- *How does a device know the server went back in time?* Each pull carries the moment of the last restore. A version number alone can't tell, because numbers are used again.
- *What if a reply is lost?* The device sends again. The server sees the same content at the next version and answers "applied".
- *What does it cost, and what stops it?* About US$4 a month expected, not yet confirmed by a bill. The student spending limit stops it; budgets only warn.
- *What would you do next?* A second server, an outside review, and a long load test. In that order, because one machine is the largest risk.
- *Is it production-ready?* No: one server, no outside review, at most five minutes of load.

## What is yours

Say what you decided and can explain. From this project: the requirement that devices work offline and that nothing syncs without consent; a hard budget of zero and never lifting the spending limit; approving PostgreSQL on the same server after Azure had no capacity, with its conditions (no public port, hourly off-server backups, tested recovery); keeping PersonalCloud, IntegrityCore and NORTHFLINT as separate repositories joined by an authenticated API; keeping LYRA out to protect its privacy promise.

## Exercises

Do these before an interview; each takes under an hour.

1. In `routes_apps.py`, remove `for update` from the head row's query and run `scripts/test.sh`. Explain the failure, then put it back.
2. Run `scripts/dev.sh up`, two Python clients, and `scripts/dev.sh compose stop api`. Edit one item in both, start the API, and predict the result before you look.
3. Follow one request: find its `X-Trace-Id` in the API's log.
4. Restore a backup under another name with `app.backup restore` and count its rows.
5. Draw the system from memory, and mark what fails when each box dies.

Be honest about how it was made: it was built with an AI assistant from your requirements. Claim the decisions you can explain and the parts you have read, changed and run.

## Left for you

1. Look for the alert email of 26 December, about 18:18, in the Guelph mailbox (also in junk).
2. Administrator: `scripts/account-code.sh EMAIL`, then the password and second factor in the portal. Keep the recovery codes.
3. The recovery secret is in this Mac's keychain. Put it in your password manager too: `scripts/recovery-secret.sh copy`, then `verify`.
4. Check the credit on 27 and 28 December ([how](AZURE_PLAN.md)).
5. Test two of your own devices: `scripts/two-devices.sh`.
6. Decide whether GitHub may deploy to Azure. Not needed: releases from this Mac work.
