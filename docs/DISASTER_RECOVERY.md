# Backup and disaster recovery

The Free plan makes no backups and has no point-in-time recovery. We make our own.

| | Application versions | Our backups | Point-in-time recovery |
|---|---|---|---|
| Undoes | A bad edit or merge | Damage to the whole database | Any moment |
| Who | The person, from any device | The owner | Not available on this plan |
| Reaches back | 10 versions, 90 days | GitHub 7 days, the Mac as long as you keep them | |

## How a backup is made

```mermaid
flowchart LR
  DB[(Database)] -- one snapshot --> D[Dump]
  DB -- same snapshot --> F[Fingerprint: rows and hash of every table,<br/>migrations, hash of every file]
  ST[(Storage)] --> P[New files]
  D & F --> E[AES-256-GCM in pieces] --> A[Archive]
  P --> E2[each file encrypted] --> A
  A --> R[Restored into an empty Supabase]
  R --> C{Every table and file<br/>equal to the fingerprint?}
  C -- yes --> OK[Counts as a backup]
  C -- no --> I[Incident]
```

- **When:** as soon as the last one is 11 hours old and somebody asks: GitHub's schedule, which is hourly but leaves out most turns, or the timer on the Mac, every three hours (`scripts/backup-timer.sh`). On request in the portal, too. `scripts/mac-backup.sh` puts one on the Mac.
- **Manifest:** `state.json` inside each archive: format, migrations, rows and hash per table, hash per file.
- **Keys:** the backup key is in GitHub's secrets and the Mac's keychain, never beside the archives. `scripts/recovery-secret.sh` keeps a third copy in your password manager.
- **What isn't in it:** sessions. Everybody signs in again after a restore.

## Objectives, and what was measured

| | Measured on 26 December 2026 | Means |
|---|---|---|
| Recovery point, server alone | about 14 h while the Mac is awake once in three hours. While it sleeps, plus the wait for GitHub's own schedule, whose gaps were 5 hours and more on the first day | Changes since then are missing on the server |
| Recovery point, with devices | 0 confirmed changes lost in every test | Devices send back what the server lost. Only a change whose every device is gone is lost |
| Time to make a backup | 31 s at GitHub | 26,103 rows, 17 files |
| Time to restore and compare | 3 s at GitHub once an empty Supabase runs; that takes 99 s to start there | |
| Backup, reset, restore and compare on the Mac | 23 s | |
| Everything lost, on the Mac: empty Supabase, tables, archive, files, first sign-in | 10 s, 27 December: 32 tables, 27,272 rows, 18 files, no difference | `scripts/recovery-exercise.py`; Docker had the images already |
| Everything lost, at Supabase | **not measured.** About 20 minutes by estimate: new project, migrations, restore, new address in the applications | Making a second project was left out, because the plan allows only two and nothing was at stake |

These are times for 20 MB. They grow with the data.

## What to do

First: stop and think. Devices keep working without the server, so there is time. Make a copy of the damaged state before changing anything.

| Situation | Steps | Tried |
|---|---|---|
| One item is wrong | On a device: `sync_versions`, then `put` the old value | `test_earlier_versions` |
| A person deleted something | The same; a deletion is a version, too | `test_an_item_first_met_as_deleted_can_come_back` |
| The consistency check found something | Read the incident's detail. Look at the rows it names. Usually one table is right and tells you what the other should be. Correct by a migration or one transaction, never by deleting what doesn't fit | Each kind is caused in a test |
| Damaged database, project alive | Below, into the same project after emptying it | Locally, `test_server_restored_from_an_older_backup` |
| Project gone | Below, into a new project | Locally, from nothing: `scripts/recovery-exercise.py` |
| A migration failed or was cut off | Nothing remains of it. Correct the file, deploy again | `test_deploy.py` |
| Functions couldn't be sent | The old ones go on running with the new database. Deploy again, or the earlier commit | `test_a_failed_release_stops_and_is_reported` |
| Backup key lost | Archives are unreadable for ever. Make a new key with `scripts/credentials.py` and a backup at once | |

### Restoring

```mermaid
flowchart TB
  N[Empty project] --> M[Check out the commit whose migrations match the archive]
  M --> D[scripts/deploy.sh NEW_REF]
  D --> R[cloud_backup.py restore: tables in one transaction, then files]
  R --> T[Sets restored_at]
  T --> C[scripts/credentials.py NEW_REF: new passwords, keys and secrets]
  C --> A[New address in the applications]
  A --> S[People sign in; devices send what is missing]
  S --> V[tests/live, then IntegrityCore's check]
```

```bash
export BACKUP_KEY=$(security find-generic-password -s personal-cloud-recovery -a supabase-backup-key -w)
export TARGET_DB_URL=... TARGET_URL=https://NEW.supabase.co TARGET_SECRET_KEY=...      # from the new project's dashboard
.venv/bin/python backup/cloud_backup.py restore ~/PersonalCloud-Backups/supabase/NAME.pcbak
```

It refuses a target that has accounts or other migrations. An account deleted after the backup was made comes back: ask, and delete it again.

## Is a backup trustworthy?

Three answers from three directions: every archive is restored and compared; the archive refuses to open if a byte changed; and IntegrityCore, a separate program, reads data it made up itself out of the restored copy.
