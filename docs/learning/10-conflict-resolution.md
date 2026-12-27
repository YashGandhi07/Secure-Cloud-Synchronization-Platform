# 10. Resolving conflicts

**Goal:** do a three-way merge in your head, and know what it can't do.

## Three values, not two

| | Before (base) | Mine | Theirs | Result |
|---|---|---|---|---|
| title | "Milk" | "Milk" | "Oat milk" | theirs: only they changed it |
| done | false | true | false | mine: only I changed it |
| note | "2 l" | "3 l" | "1 l" | both changed: mine. "1 l" stays in the history |
| tag | "shop" | (deleted) | "food" | the edit beats the deletion |
| color | – | "red" | – | mine: new |

This is `merge()` in every client: about 20 lines, and it calls itself for objects inside objects. The rules are the same in Python,
TypeScript and Swift, and one file, `clients/merge-cases.json`, tests all three.

## Why does "mine" win when both changed the same field?

One has to, and there's no right answer without asking. "Mine" means the device that synchronises second. The reasons:

- The person at this device sees the result now and can correct it. The other person is perhaps not there.
- The server never decides about content, which also works for encrypted data.
- Nothing is lost for good: `sync_versions` returns the other value for 90 days.

An application that knows better passes its own rule. `examples/notes` does: if both changed the text, it keeps both, one below the other.

## Do all devices end up the same?

Yes, although "mine wins" gives a different answer on each device, because the server puts merges in a line:

1. A and B both changed version 3. A pushes first: version 4 is A's.
2. B gets a conflict, merges (B's value wins), pushes on top of 4: version 5.
3. A pulls 5 and has no change of its own. It takes it.

Merging needn't be commutative here because only one device merges each time. In a CRDT it must be, since devices merge without a server.

## Rules that the machine can't know

A merge field by field can break a rule that spans fields. `{from: 9:00, to: 10:00}`: one device changes `from` to 9:45, another `to`
to 9:30. The merge ends before it begins. Remedies: put both into one value that is replaced as a whole, or check in your own `merge`.

**Counters** are the same trap: 5, both devices add 1, result 6 and not 7. Store events ("added 1") as items of their own and add
them up.

## A bug we had

The first version dropped an edit if the other side had deleted that field. It was found by trying all combinations of *unchanged,
edited, deleted* on both sides: nine cases, not three. **When a function takes few kinds of input, test all of them.**

## Why, and what else

| Decision | Alternative | Reason |
|---|---|---|
| Merge on the device | On the server | The server needn't read data, and applications can have their own rule |
| Fields | Letters, with a CRDT | Records are the common case. A shared text editor would need the other |
| Decide, and keep the loser | Ask the person each time | People click such questions away |

## Exercise

1. Merge on paper: base `{a:1, b:{x:1,y:1}}`, mine `{a:2, b:{x:1}}`, theirs `{a:3, b:{x:5,y:1}, c:0}`. Check with
   `python -c "from personal_cloud import merge; print(merge(...))"` in `clients/python`.
2. Write a `merge` for the calendar example that never lets an appointment end before it begins.

## Questions

1. Why does an edit beat a deletion?
2. When would you choose a CRDT?
3. How would you make "both added 1" give 7?

<details><summary>Answers</summary>

1. A wrong deletion can't be seen; something that came back can be deleted again. The cheaper mistake is chosen.
2. Several people typing in one text at the same time, or no server at all.
3. One item per addition, or one counter per device and the sum of them. The second is a simple CRDT, the "G-counter".

Exercise 1: `{a:2, b:{x:5}, c:0}`. `y`: I deleted it, they left it alone, so it is gone.
</details>
