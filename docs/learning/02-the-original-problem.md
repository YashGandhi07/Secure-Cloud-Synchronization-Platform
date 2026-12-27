# 2. The original problem

**Goal:** see why "just save it on a server" isn't enough.

## The simple solution, and how it fails

```text
save(note):  POST /notes/7  {"text": "..."}
load(note):  GET  /notes/7
```

Four things go wrong, one after the other:

1. **No network.** The program can't save. So it must save locally, and then there are two copies.
2. **Two devices.** Laptop and desktop both change note 7. The later request wins, the earlier change is gone, and nobody is told.
   That's a *lost update*.
3. **A lost answer.** The request arrived, but the answer didn't. Did it work? If the program sends again, "add 5 to the balance"
   happens twice.
4. **A crash in the middle.** Half of it is saved.

Every part of PersonalCloud answers one of them:

| Problem | Answer | Lesson |
|---|---|---|
| No network | Local database first | 9 |
| Two devices | Versions, conflicts, merging | 9, 10 |
| Lost answer | The same change twice has the effect of one | 8 |
| Crash | Transactions, on both sides | 4 |
| Someone else asks for note 7 | Sign-in, and rules in the database | 6, 11 |
| The server is lost | Tested backups, and devices that send again | 13 |

## Why the clock doesn't help

"Take the newer one" sounds easy. But a laptop's clock can be ten minutes wrong, and then its old change beats a newer one. Even
with perfect clocks, "newer wins" throws the older change away. In this system no decision about ordering uses a device's clock. The
server numbers the changes instead.

One exception deserves honesty: after a restore from a backup, the client compares two times, `updated_at` and `restored_at`. Both
come from the server's clock, so they can be compared.

## The history of the project

First it ran on one Azure machine with a server program written in Python. It worked and was tested. But the student credit would
end, so it moved to Supabase's free plan: 25,499 rows in 15 tables and 12 files, each compared after the move. What survived without change was
the idea of the protocol: versions, one counter per person, conflicts returned to the device. **Good protocols outlive their servers.**

## Exercise

Write 20 lines of Python: a dictionary as the "server", two "devices" that read, change a field and write the whole note back. Make
them lose an update. Then add a version number and refuse the write that is based on an old one. You have now built the core of
`sync_push`.

## Questions

1. What is a lost update?
2. Why does numbering by the server work when clocks don't?
3. Which of the four failures can happen with only one device?

<details><summary>Answers</summary>

1. Two read the same value, both write; the second write erases the first without anyone noticing.
2. There is one place that gives out numbers, and it does so one at a time. The numbers say in which order the server accepted things, which is all that is needed.
3. No network, the lost answer and the crash.
</details>
