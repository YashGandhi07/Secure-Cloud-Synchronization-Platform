# 9. Synchronisation algorithms

**Goal:** explain push and pull so precisely that somebody could write them.

## What a device stores

| Field | Meaning |
|---|---|
| `value` | what the person sees |
| `version` | the server's version this is based on; 0: never sent |
| `base` | the value at that version, the common ancestor |
| `dirty` | changed here and not confirmed |
| `edit` | counts edits here |
| cursor (once) | the highest position received |

## Pull

```text
repeat:
  answer = sync_pull(cursor)                    # up to 200 changes, in order
  in one local transaction:
    for each change: receive(change)
    cursor = answer.cursor
until not answer.more
```

**The cursor moves in the same transaction as the data.** If it were saved first and the program crashed, those changes would be
skipped for ever. If saved after, they'd come twice, which is harmless.

`receive`: is the version not newer than ours? Ignore it. Is the item unchanged here? Take theirs. Changed here? Merge (lesson 10); the
result is `dirty` again, on top of the new version.

## Push

```text
changes = dirty items, each with its version as base_version
answer = sync_push(changes)
for each applied:  version = its version; base = what was sent;
                   dirty = (edited meanwhile?)          # compare the edit counter
for each conflict: receive(the server's copy)           # merge, stays dirty
repeat until nothing was applied and nothing in conflict
```

**Why `edit`?** The person types while the request is under way. When the answer comes, clearing `dirty` would forget the new letters. The
counter says: this isn't what I sent any more.

## On the server

```text
lock the person's counter
for each change:
  if the item's version == base_version:  keep the old one, write version + 1, position = ++counter
  else if the content is the same:        applied          # a repetition
  else:                                   conflict, with the server's copy
commit
```

Compare-and-swap, the same idea as an atomic instruction of a processor: *write only if it is still what I saw.*

## Deleting

A deleted item stays as a **tombstone**: `deleted`, no content, with a position. If the row just vanished, a device that was offline
would never hear of it, and would even bring the item back.

## Does it end?

Each round either applies something or learns a newer version. Two devices can disturb each other, but one of them always succeeds, because
the server takes one at a time. (The property is called lock-free progress.) The client still stops after 20 rounds and continues later.

## Compared with others

| Method | Idea | Good for |
|---|---|---|
| Last write wins | Highest time wins | caches; loses data |
| **Versions, server orders, client merges** | this one | records, settings, small teams |
| Operational transformation | Server rewrites edits against each other | Google Docs |
| CRDT | Data types that merge in any order | collaborative editors, no server needed |
| Log shipping | Send the database's log | replicas you control |

Git is a good comparison: a version based on a parent, "rejected, fetch first", three-way merge.

## Exercise

1. In `_pull`, move the line that stores the cursor before the loop and commit there. Which test fails?
2. Draw the message sequence: device A sends, the answer is lost, B changes the item, A sends again.

## Questions

1. Why a common ancestor, when both current values are known?
2. Why is the pull before the push?
3. What if the same push arrives an hour late?

<details><summary>Answers</summary>

1. From `{a:1}` and `{a:1,b:2}` alone you can't tell whether one side added `b` or the other deleted it.
2. It finds conflicts early and saves a round. Correctness doesn't depend on it.
3. Its base version is old. Same content as now: "applied". Otherwise: a conflict, nothing written.

Exercise 2: A's second push has base 3, the server is at 5 (4 was A's own, 5 is B's). Conflict. A merges its value with version 5 using base 3, and pushes on top of 5. Nothing is applied twice, since a merged value is a state and not an addition.
</details>
