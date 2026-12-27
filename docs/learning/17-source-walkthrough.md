# 17. The source, file by file

**Goal:** know where everything is, and read it in the order in which it makes sense. Take two evenings.

## Follow one change

A person presses "save" in Python. Open the files and follow it.

1. **`clients/python/personal_cloud.py`, `put` and `_write`.** The id comes from the name (`uuid5`), so that two devices that both create "theme" offline
   mean the same item. `dirty = 1`, `edit + 1`. Then `wake.set()`: the background thread needn't wait.
2. **`start`, `sync`.** A loop: pull, push until nothing is left, pull. The lock `syncing` keeps two from running at once.
3. **`_pull`, `_receive`.** Lesson 9. Note the one transaction around the changes and the cursor. `_receive` is the hardest function of the
   project (complexity 27). Its branches: known already; older than what we had before a restore; changed here, too; normal.
4. **`_push`.** Files first, then up to 20 items. After the answer: compare `edit`.
5. **`_send`.** One connection, used again. 502, 503, 504 become `Offline`: no error, just later.
6. **`supabase/migrations/20261226000002_functions.sql`, `sync_push`.** In order: person, limit, shape, lock, consent, then change by change.
7. **`…01_tables.sql`, `announce`.** The counter moved, so a message goes out with the commit.
8. **On the other device, `_listen`.** A WebSocket written by hand, about 40 lines, because the Python client should need no
   packages. `wake.set()`, and we're back at 2.

## The rest

| File | What to look at |
|---|---|
| `…01_tables.sql` | `calls`, one row per request, and why; triggers that queue the deletion of objects; the policies at the end |
| `…02_functions.sql` | `cloud.person`: five questions in one query. `within_limit`: a window in one statement. `file_begin` and `file_done`: order against contradictions |
| `…03_operations.sql` | `watch`: a problem must be seen several times before it's an incident. `admin`: one door, second factor, everything recorded |
| `functions/_shared/server.ts` | One frame for all three functions: limits, errors that never quote input, measuring |
| `functions/files/index.ts` | 25 lines: reserve, hash, store, confirm |
| `backup/cloud_backup.py` | `seal`: encrypted in pieces with number and "last" mark, so that none can be cut off or swapped. `backup`: one snapshot. `drill` |
| `clients/typescript/personal-cloud.ts` | The same protocol without threads: promises, `IndexedDB` |
| `clients/swift/.../Cloud.swift` | An `actor`: the compiler guarantees that only one task touches the state |
| `portal/portal.js` | `el()` inserts everything as text. No framework |
| `bridges/northflint.py` | Readings wait in a file while offline; a reading that isn't available is left out and never sent as zero |
| `tests/scenarios.py` | The client without network: `Direct` replaces one method and brings the accidents |

## Three languages, one protocol

| | Python | TypeScript | Swift |
|---|---|---|---|
| At the same time | threads and locks | one thread, `await` | `actor` |
| Local store | SQLite | IndexedDB, or a file in Node | SQLite |
| Danger | forgetting a lock | something changes during `await` | the same, "actor reentrancy" |

They're held together by the protocol, by `merge-cases.json`, and by a test in which all three work on one account over a bad network.

## Where I would criticise it

Read critically, that's what an interviewer does.

- `_receive` does too much. A table of cases would be easier to check. Random histories make up for that, but don't make it readable.
- `sync_push` is one function of 50 lines in PL/pgSQL, without a debugger.
- The three clients repeat 450 lines of logic each. One core in Rust would avoid it, and make building and using them harder.
- The portal polls and has no tests of its own; it was tried in a browser by hand.

## Exercise

Explain steps 1 to 8 aloud to someone, without looking. Where you get stuck, read again. Then change something small of your own (for
instance: `names()` with a prefix), in all three languages, with a test.

## Questions

1. Why does an item's id come from its name?
2. What happens if `announce` fails?
3. Why does `Direct` in the scenarios replace `_send` and not `sync`?

<details><summary>Answers</summary>

1. Otherwise two devices that create the same setting offline would make two items, and there would be nothing to merge.
2. Nothing bad. It runs inside the transaction, so an error would undo the write; therefore the function catches every error. A device that hears nothing asks by itself later. Saving matters more than telling.
3. Everything above the network should be the real code. The lower the cut, the more is tested.
</details>
