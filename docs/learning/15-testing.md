# 15. Testing

**Goal:** know which kind of test finds which kind of mistake, and how to test the tests.

## Kinds

| Kind | Here | Finds |
|---|---|---|
| Example | `test_merge` | What you thought of |
| Integration | almost all of `tests/supabase`, against the real thing | Wrong ideas about PostgreSQL, Auth, Storage |
| Concurrency | hold a transaction open, look whether the other waits | Races, repeatably |
| Random histories | `tests/scenarios.py` | What you did *not* think of |
| Killing parts | `test_a_part_of_the_server_dies` | Wrong handling of failure |
| Mutation | `scripts/mutants.py` | Missing tests |
| Live | `tests/live` | Differences between local and hosted |
| Load | `scripts/load.py` | Waiting in line |

There are hardly any mocks. A fake database behaves as you believe the real one does, and that belief is what needs testing.

## Properties instead of examples

You can't write down the right result of a random history. But you can say what must be true at the end:

1. All devices hold the same, and so does the server.
2. Nothing waits to be sent.
3. **Every field ever written is there.** This needs a record of its own, outside the system.

Each history has a number, and the number is the seed of all chance in it. History 4711 is always the same. A failure that can be
repeated is half repaired.

## Who tests the tests?

A green test proves nothing until it has been seen red. Mutation testing breaks one rule at a time (35 in the database, 7 in the
client) and expects a failure.

A story from writing these lessons. The exercise in lesson 4 said "remove this lock, and that test will fail". Trying it out, the
test stayed green. The rate limiter happened to lock a row per person as well. Then the question was asked for the client, too, and two
rules turned out to have no test at all:

- The position must be stored together with the data. (Crash in between: changes skipped for ever.)
- An edit during a push must stay "unsent".

The code was right in both cases. But anyone could have broken it without noticing. Now the histories crash in the middle of receiving
and edit during a push, and 109 and 89 of 300 histories fail if you break these rules. **Coverage would not have shown this:** both lines
were executed all along.

## Coverage

92% of the Python client's lines run in tests. That says 8% are never tried. It says nothing about whether the results of the 92% are checked.

## Flaky tests

A test that sometimes fails has a cause: a race in the test, or in the program. Never repeat it until it's green. One of ours failed only on
GitHub: files left by earlier tests. It now makes its own starting point. Another failed once in dozens of runs: emptying the tables met the
job that runs every minute, and the two waited for each other (a **deadlock**). It was proved by running that job all the time: 9 deadlocks in 51 tries.
Only then was the repair, starting again, worth believing.

## Never against real data

The suite empties the database. So it refuses every address except 127.0.0.1. Live tests use throwaway accounts and don't destroy anything.

## Exercise

1. Add a rule of your own to `CLIENT` in `scripts/mutants.py` and run `python scripts/mutants.py "part of its name"`.
2. If it survives, write the accident into `scenarios.py` that would notice it.

## Questions

1. 100% coverage and a serious bug: how?
2. How do you test "B waits for A" without luck?
3. Why does each random test need a seed?

<details><summary>Answers</summary>

1. The line ran, but nobody compared its result, or only one order of events was tried.
2. Open A's transaction by hand and leave it open; start B; check that B hasn't finished; commit A; check B's result.
3. Without it, you know that something is wrong, but can't show it to anyone, not even yourself.
</details>
