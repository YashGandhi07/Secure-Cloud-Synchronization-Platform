# Project handoff

27 December 2026. Written so that you can learn the system, run it, and explain it. New here? [Lesson 1](learning/README.md).

## State

Live on Supabase's Free plan, private, no real users. What is verified, partial or missing: [the audit](FINAL_ENGINEERING_AUDIT.md). A [private beta](BETA.md) is deployed since 28 December 2026 and closed: no invitation exists, and none can be made before the owner has done [four things](BETA.md#before-the-first-invitation).

## Left for you

1. Copy `~/PersonalCloud-Backups` to a disk you unplug, and the backup key to your password manager: `scripts/recovery-secret.sh copy`, then `verify`. The same with `azure-archive-key` and `platform-env` after `copy`, if you want to keep the old Azure version readable.
2. Turn on two-factor sign-in for Supabase and GitHub.
3. Make your administrator account ([how](OPERATIONS.md#the-administrator)).
4. Optional: the daily integrity check ([how](INTEGRATIONS.md)); your own two devices (`scripts/two-devices.sh`).

## Running it

| When | Do |
|---|---|
| Weekly | Portal: Overview, Incidents, Limits. GitHub: last runs of "Watch" |
| Monthly | `scripts/mac-backup.sh`, copy to the disk. A commit or a manual run, so that GitHub's schedules stay on |
| Something is wrong | [Operations](OPERATIONS.md), [recovery](DISASTER_RECOVERY.md) |

## Decisions

| Decision | Instead of | Why |
|---|---|---|
| Supabase | the Azure machine | Free without an end date; still PostgreSQL |
| Rules in the database | a server program | One place that everything passes through; no server to run |
| Functions only, no open tables | tables with policies | Transactions and locks; a short list of doors. Policies stay underneath |
| Versions and three-way merge | last write wins; CRDTs | No silent loss; server needn't read; enough for records |
| A counter per person | one for everybody | Order where it's needed, no waiting elsewhere, can be split later |
| Restore marker in each pull | version numbers alone | Numbers are used again after a restore |
| Backups through GitHub and the Mac | paid backups | $0, two separate places |
| Portal on the own computer | a public page | Free, and unreachable for strangers |
| Three clients with the same logic | one core in Rust | Simple to use: one file each. The price is triple work, held together by common tests |
| LYRA not connected | connecting it | Its promise is that data stays on the device |

## Defects found by testing, and what they teach

| Found | Lesson |
|---|---|
| The portal's address allowlist never applied, because Caddy orders directives itself | Test the configured system, not the configuration file |
| A database outage raised no incident, because incidents were stored in that database | A monitor mustn't depend on what it monitors |
| A reply lost during token renewal looked like theft and signed the person out | Distributed systems must tell "lost" from "malicious" |
| After sync was turned off and on, other devices never sent their data again | Cached knowledge about a server needs a way to become invalid |
| The merge dropped an edit when the other side had deleted the field | Try every combination of edit, delete and unchanged |
| FastAPI sent "saved" before the database had committed | Know what your framework does by default |
| 110 requests failed while the processor was idle | Holding one resource while waiting for another can stop everybody |
| Restoring failed on a server that had nothing yet | Rehearse the disaster itself, not only its parts |
| After a restore, devices never sent back what the backup lacked | A backup that restores isn't yet a system that recovers |
| Some waiting requests got no answer, and the server's log was clean | "Answered" and "received" are different facts |
| The first repair of that changed nothing | Repeat the measurement that showed the fault before believing the fix |
| Counting requests made them wait for each other | Look for the one row that everybody writes |
| Signing out failed when the session had already ended | "Already done" is success |
| The consistency test failed only at GitHub, on files left by other tests | A test makes its own starting point |
| Two rules of the client could be broken without any test failing | Passing tests say little until you have seen them fail |
| A lock could be removed and "its" test stayed green, because the rate limiter locked, too | A test can pass for another reason than you think |
| Two devices replaced a file, and the merge mixed the pieces of one with the size of the other. 10,000 random histories hadn't noticed: none contained a file | A simulator finds only what it is allowed to do. Ask what it leaves out |
| A device that knew a file only by name insisted on it for ever, though it could never send it | Knowing of something isn't having it |
| Signing in on a device used by somebody else before sent that person's notes into the new account | Tests with one person per device never ask what two people do |
| Eleven broken rules were "caught" by a test that failed anyway | Look at which test noticed, not only that one did |
| A load test of 45 minutes measured mostly refusals: its sign-ins ended after 15, and the tool looked at the answers only at the end | Look at a long test while it runs |

## What is yours

Say what you decided and can explain: that devices work offline and nothing syncs without consent; a budget of zero and never lifting the spending limit; PostgreSQL on the same machine when Azure had no capacity, with your
conditions; the move to Supabase, and that Azure wasn't deleted before everything was verified; separate repositories joined by an API; LYRA kept out.

Be honest about how it was made: with an AI assistant, from your requirements. Claim the decisions you can explain and the parts you have read, changed and run. [Lesson 18](learning/18-system-design-interview.md) helps with the words.
