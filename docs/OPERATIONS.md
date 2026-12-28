# Operations

## Every week, five minutes

1. `.venv/bin/python portal/serve.py`, open http://127.0.0.1:8099. Overview, Incidents, Limits.
2. GitHub, Actions: the last runs of "Watch" are green.
3. Once a month: `scripts/mac-backup.sh`, and replace the copy of `~/PersonalCloud-Backups` on a disk you unplug. It deletes copies older than 30 days, which the testers were promised.

## What watches what

| Watcher | Notices | Tells |
|---|---|---|
| **Inside:** `cloud.watch()`, each minute | Slow or stuck database, connections, 80% of a limit, refused sign-ins to machines and administration, repeated errors, failing sync on devices, silent machines, old or failed backups | An incident in the portal |
| **Inside:** `cloud.check_consistency()`, daily | Records and files that don't agree | An incident |
| **Outside:** GitHub "Watch", started by GitHub's schedule and every three hours by the Mac (`scripts/backup-timer.sh`) | The project doesn't answer, monitoring inside has stopped, a critical incident is open, a backup is overdue | GitHub's email to you |
| **Outside:** IntegrityCore, from its own repository; daily once you switch it on ([how](INTEGRATIONS.md)) | Data that comes back different from the database, the storage or a restored backup | Its failed run, and a report in the portal |

The inside can't report its own death; that is what the outside is for. Between a failure and the email there can be many hours: GitHub starts few of its scheduled runs, and the Mac asks only while it is awake; what it slept through it makes up on waking. `scripts/backup-timer.sh status` shows its last turns. If the last run of "Watch" is older than half a day, press "Run workflow".

Service indicators: share of green "Watch" runs, 95th percentile of answers in `scripts/load.py`, hours since the last tested backup, open incidents. There is no promised availability.

## When something is wrong

| You see | Do |
|---|---|
| "Watch" failed at `uptime.py` | https://status.supabase.com. Then the dashboard: is the project paused? Press Restore. Data stays |
| Everything answers 402 or 5xx, or the database is read-only | A limit of the Free plan is reached: dashboard, Usage. Delete made-up data, or wait for the next month. Paying is your decision alone; nothing here does it |
| Incident "There is no recent backup" | Actions, Watch, Run workflow. If it fails, its log names the reason |
| Incident "The records and the stored files don't agree" | [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md). Don't delete anything first |
| "A machine stopped reporting" | Normal for a sleeping laptop. It closes by itself after a day |
| Many refused credentials | Portal, Applications: revoke the one in question. Strangers trying don't matter |
| A leaked key | `scripts/credentials.py REF` replaces the backup password, backup key and machine credentials. Supabase's secret key: dashboard, API keys, then deploy again |
| A tester forgot the password | Make sure it's them, then portal, Accounts, Password code |
| Data may have been exposed | [BETA.md](BETA.md#if-data-may-be-exposed) |
| A person lost the second factor | Their recovery code. Otherwise, after making sure it's them: dashboard, Authentication, Users, remove the factor |
| A suspicious account | Portal, Accounts, Suspend. Works at once |

## Releasing

1. Branch, pull request, CI green, merge.
2. From the Mac on `main`: `scripts/deploy.sh euvbdriwwzyowwziirxg`. Database first, then settings, then functions, then a health check.
3. `.venv/bin/python -m pytest tests/live`, about 35 seconds.

Deploy soon after merging a migration: the restore drill on GitHub uses `main` and refuses an archive with other migrations.

There is no automatic way back. Functions: check out the earlier commit and deploy. Database: write a migration that undoes it.

## The administrator

There is none until you make one:

1. Dashboard, Authentication, Users, Add user, with "Auto confirm". Choose the password yourself.
2. SQL editor: `insert into cloud.admins (user_id) select id from auth.users where email = 'YOUR ADDRESS';`
3. Start the portal and sign in. It asks you to set up a second factor and shows ten recovery codes. Keep them in your password manager.

## Two real devices

`scripts/two-devices.sh` makes a throwaway account and a folder for the second computer; both ends say PASS or FAIL. With `--github`, a runner at GitHub is the second computer.

## Secrets

`scripts/recovery-secret.sh copy` puts what is needed to read the backups on the clipboard for a minute, for your password manager; `verify` compares.

## Outages that can't be avoided here

Supabase pauses a project after a week without use (the check from GitHub prevents that, and GitHub stops schedules after 60 days without a commit). It has one region. It can change the Free plan. Applications keep working on each device meanwhile, but don't exchange anything.
