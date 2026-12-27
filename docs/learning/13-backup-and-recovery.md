# 13. Backup and recovery

**Goal:** speak about disasters in numbers, and know why a backup isn't yet a recovery.

## Two numbers

- **RPO**, recovery point: how much may be missing? Set by how often you back up.
- **RTO**, recovery time: how long until it works again?

Here: a backup every 12 hours, asked for by a schedule at GitHub, which leaves out most of its turns, and by a timer on the Mac every three hours. Plan for 24 hours for the server alone, and look whether it ran. A restore into an empty
Supabase takes 3 seconds for 20 MB, starting that Supabase on GitHub 99 seconds. The whole way to a new project hasn't been measured, and
the documents say so.

## What isn't a backup

- **Replication:** `drop table` is replicated in a millisecond.
- **Versions in the same database:** help against a bad edit, not against a lost database.
- **A copy in the same account:** gone with the account.

The rule 3-2-1: three copies, two kinds of storage, one elsewhere. Here: live, GitHub, Mac. The disk in a drawer is your part.

## A consistent copy while people write

Reading table after table gives each at another moment. The backup opens a `repeatable read` transaction, exports its snapshot, and gives it to `pg_dump`. Dump and
fingerprint see the same moment.

## The drill

Every backup is restored into an empty Supabase and compared: rows and hash of each table, hash of each file. Only then does it count.
What such drills found while the project was built:

- Restoring failed on an empty server, because it had only ever been tried on a full one.
- It crashed for a device that knew of a file and had never opened it.
- After a restore, devices thought all was well and never sent what the backup lacked.

The last one is the most important. The *data* was restored correctly and the *system* was still wrong.

## Devices heal the server

Each pull carries `restored_at`. A device that sees a new value compares everything and sends what is newer. So for active devices the
real loss is close to nothing. Not promised: a change whose only device is lost as well.

A subtle point: which one is newer, if the server says version 7 and the device had 9? Not always the device's! Someone may have edited
*after* the restore. The client compares `updated_at` with `restored_at`: before the restore, the device's copy is newer; after it, both
are merged.

## Encrypted, but with whose key?

Losing the key destroys all backups at once. Keeping it next to them protects nothing. So: archives at GitHub and on the Mac; the key in GitHub's
secrets, the keychain and your password manager.

## Exercise

1. Run `scripts/mac-backup.sh`, read what it prints, and explain each number.
2. Imagine the Supabase project is gone. Go through [DISASTER_RECOVERY.md](../DISASTER_RECOVERY.md) and write down for each step what you'd need and
   where it is. Is anything only in the lost project?

## Questions

1. RPO of 24 hours, and yet you say nothing is lost. How?
2. Why does the restore refuse a target with other migrations?
3. How often should one try a restore?

<details><summary>Answers</summary>

1. Two layers. The server alone may lack 24 hours; every device has its own data and sends the difference. The honest sentence includes both.
2. The columns may not match. Older data in a newer structure needs the migrations in between, and those run on data in the old structure.
3. With every backup, if a machine does it. By hand, the whole way, at least once and after big changes.
</details>
