# 4. PostgreSQL from the inside

**Goal:** understand transactions, locks, versions of rows and indexes well enough to explain `sync_push`.

## A transaction

A group of changes that happens completely or not at all. Four promises, ACID:

| | Promise | Where you see it here |
|---|---|---|
| Atomic | All or nothing | A push of 20 items; a migration |
| Consistent | Rules of the tables hold afterwards | `references`, `check`, primary keys |
| Isolated | Others don't see half of it | A pull during a push |
| Durable | After "committed", a power cut doesn't matter | "Applied" is only said after commit |

Durability comes from the **write-ahead log (WAL)**: PostgreSQL first writes what it is going to do into a log and forces it to the
disk, then answers, and changes the tables later. After a crash it replays the log.

## Many versions of a row (MVCC)

An update doesn't overwrite. It writes a new version of the row and marks the old one as ended. A reader uses a **snapshot**: which
transactions had committed when it started. So readers never wait for writers. The old versions are removed later by **vacuum**.
Consequence: a table with many updates grows and needs vacuum, and a transaction left open for hours prevents it.

Our backup uses a snapshot in a clever way. `pg_export_snapshot()` lets the dump and the hashes look at exactly the same moment while
people keep writing. Without it, comparing them would fail at random.

## The bug that this lock prevents

Every change gets a position, `seq`, and a device remembers the highest it has seen. Suppose there is no lock:

```text
T1: takes position 41 ............................ commits
T2:      takes position 42, commits
Device:                      reads up to 42 -> remembers 42
                                                   41 appears, and the device will never ask for it
```

Numbers are given out **before** commit, and commits can come in another order. A normal `serial` column has this problem. The
solution in `sync_push`:

```sql
select h.head into head_now from cloud.sync_heads h where h.user_id = uid and h.app = a.id for update;
```

`for update` locks the row until the transaction ends. T2 has to wait for T1, for the same person only. Different people never wait for
each other.

## Isolation levels

PostgreSQL's default is `read committed`: each statement sees what was committed when that statement began. That's enough here because
everything important is read *after* the lock. The consent is checked there, too: if a withdrawal came first, it is seen. `serializable`
would also be right, but then transactions fail and must be repeated.

## Indexes

A **B-tree** is a sorted tree. Three or four steps find one entry among millions. `(user_id, app, seq)` is sorted by person, then
application, then position, so "this person's changes after 41" is one place in the index, read in order. The other way round,
`(seq, user_id)`, would mean looking through everybody's changes.

`explain (analyze, buffers)` shows what really happens. On 400,000 items, asking "anything new?" takes 0.01 ms with the index and
0.12 ms without. Numbers and method: [DATABASE.md](../DATABASE.md). Each index makes writes slower and takes space, so there is one only
where a query needs it.

## Functions and security

- `security invoker` (the default): runs with the caller's rights. Row-level security applies.
- `security definer`: runs with the owner's rights. Powerful, so such a function must check the caller itself, and fix the
  `search_path`. Otherwise somebody could put their own table of the same name in front.

## Why like this, and what else

| Decision | Alternative | Reason |
|---|---|---|
| Rules as database functions | A server program between | One place, no server to run, one round trip. Against it: PL/pgSQL is less comfortable to write and test |
| One counter per person | One global sequence | Global order would make everyone wait for everyone |
| `bytea` for contents | `jsonb` | Encrypted data must fit, too, and the server shouldn't look inside |
| Counting calls by appending | A counter that is updated | Updating one row makes all requests wait in line. We had that problem and measured it |

## Exercise

1. Remove `for update` in `sync_push`, reset, and run `scripts/dev.sh test -k waits`. A write that should have been refused is accepted.
   Explain why.
2. Now the surprise: `scripts/dev.sh test -k commits_late` still passes. The rate limiter updates one row per person at the beginning of each push,
   and that row stays locked until the end, too. So the writers are in line by accident. Take the limiter out as well
   (`return true;`), and `-k converge` fails. The lesson: a test can pass for another reason than the one you believe. And don't
   delete a lock because "the tests are green without it"; one day someone moves the limiter elsewhere.

## Questions

1. Why can a sequence number be missing or come late?
2. A reader and a writer touch the same row. Who waits?
3. Why must a `security definer` function set `search_path`?
4. How does a dump stay consistent while people write?

<details><summary>Answers</summary>

1. It is taken before commit. A rolled-back transaction leaves a gap; a slow one commits after a later number.
2. Nobody. Only two writers wait for each other.
3. Its unqualified names would be looked up along a path the caller controls, and the caller's object would run with the owner's rights.
4. It reads one snapshot, a fixed set of committed transactions.
</details>
