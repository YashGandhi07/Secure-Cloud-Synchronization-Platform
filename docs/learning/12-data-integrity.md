# 12. Data integrity

**Goal:** know how data gets wrong without anybody noticing, and how to notice.

## Three kinds of wrong

| | Example | Noticed by |
|---|---|---|
| Damaged | A bit flips on the disk | Checksums |
| Contradictory | An item names a file that isn't there | Constraints, consistency checks |
| Plausible but false | The merge drops a field | Tests that compare with an independent record |

The third is the worst: no checksum complains, the data is well-formed.

## Hashes

SHA-256 makes 32 bytes from any amount of data. The slightest change gives another result, and nobody can find a second input for
a given one. PersonalCloud uses it as

- **a name** for each piece of a file. The same contents have the same name, so they're stored once, and whoever downloads can check them;
- **a fingerprint** of each table in a backup;
- **storage for credentials** that are random anyway.

CRC32 (Cassandra, network cards) is much quicker and finds accidents, not intentions: anyone can compute a matching change.

**Who computes it?** The server doesn't believe the device's hash, it computes it from the bytes. The device doesn't believe the server
either and checks each download. Trust at the two ends, not in the middle: the **end-to-end argument**.

## Order prevents contradictions

A file has two homes, database and storage, and no transaction covers both. So the order matters:

```text
1. database: "I expect piece X"        ready = false
2. storage:  X arrives
3. database: X is there                ready = true
4. database: item that lists X         refused unless ready
```

If it stops anywhere, there is at worst an unused piece. Never an item without its contents. Deleting goes the other way: first the
reference, then the object, through a queue. Rule: **create what is pointed at first, delete it last.**

## Constraints: the database says no

`primary key`, `references`, `check`, `not null` hold for every program, also for one with a bug. What they can't express is checked every
night by `cloud.inconsistencies()`: a position higher than the counter, two items at one position, contents without an object. It reports
and doesn't repair, since a repair that guesses wrong destroys the evidence.

## A checker that shares nothing

IntegrityCore invents data, keeps its own list, and reads it back from three places: live database, storage, restored backup. It
belongs to another repository and shares no code. If the checker used the same functions, it would make the same mistakes.

The idea came from its main work: Cassandra had checksums on disk and simply didn't check them on some reads. **A checksum nobody
compares protects nothing.**

## Exercise

1. Run `scripts/dev.sh test -k disagreements` and read that test. It takes a database with one file and causes one contradiction after the other, past the
   triggers that normally prevent them (`session_replication_role = replica`). Add a seventh kind of damage: would it be found?
2. Change one byte in a local archive and run the drill. Which mechanism objects?

## Questions

1. Why isn't CRC32 good enough for the names of pieces?
2. Database first or storage first, when deleting a file?
3. Why is "the backup job was successful" not a statement about integrity?

<details><summary>Answers</summary>

1. Two different pieces could get the same name, by accident among many, or on purpose by an attacker.
2. The reference first. Otherwise there is a moment with a reference to nothing.
3. It says that a program ended without an error. Only reading the data back says that it is there and right.

Exercise 2: the authentication tag of AES-GCM. Nothing is decrypted at all.
</details>
