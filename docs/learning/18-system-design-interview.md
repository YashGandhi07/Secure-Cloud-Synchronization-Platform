# 18. The system design interview

**Goal:** design "sync for notes" on a whiteboard in 40 minutes, and talk about your own part honestly.

## A plan for 40 minutes

| Minutes | Do | For this system |
|---|---|---|
| 5 | Ask | How many people and devices? Offline? Size of an item? May anything be lost? Shared between people? |
| 5 | Estimate | below |
| 5 | Interface | `push(changes with base version)`, `pull(since)`, upload a piece |
| 10 | Drawing | device with a local database, API, database, file storage, live channel |
| 10 | Go deep | conflicts, the counter, lost answers |
| 5 | Break it | server lost, two devices at once, a hot person, a restore |

## An estimate, aloud

One million people, 3 devices each, 20 changes a day, 1 KB per change.

- 20 million changes a day: 230 a second, 1,000 at the busiest. One good PostgreSQL can do that.
- 20 GB a day of new data with history. After a month that's 600 GB: so limit history, or split.
- Live connections: 3 million, 30% at once: about a million. **That is the hard part**, not the database. Needs many machines just for connections.

## Growing

| At | What breaks | Then |
|---|---|---|
| 100 people | nothing | this project |
| 10,000 | free plan, live connections | a paid plan |
| 1 million | one database | Split by person. Easy here: no transaction ever touches two people. **The counter per person was the decision that allows it** |
| Several continents | distance | Each person lives in one region |

If data is shared between people, the counter belongs to the shared folder instead of the person. Say this yourself; it's the usual next question.

## Questions and short answers

- *Why not last-write-wins?* It loses data silently, and clocks are wrong.
- *Why a lock?* Numbers are given out before commit. Without it a reader can skip a change.
- *Doesn't it limit throughput?* Per person, to one write at a time, some milliseconds each. Nobody types that fast.
- *What if the answer is lost?* Send again. Same content at the next version: "applied".
- *How do you know backups work?* Each is restored and compared, and a separate program reads back data it invented.
- *How does a device know the server went back in time?* Each pull carries the time of the last restore. Version numbers can't tell, because they're used again.
- *How can you administer it without reading data?* The portal's one function returns totals only. Whoever owns the database could still read it; only encryption on the device would prevent that.
- *What did you measure?* 100 devices, P50 44 ms, P99 133 ms for a push, nothing lost. A minute, not days.
- *Production-ready?* No: one region, one person, no outside review, no long load test.
- *What next?* Encryption in the clients, an outside review, a long test. In that order, because the first concerns the biggest promise.
- *A bug you're proud of finding?* Choose one from the [handoff](../PROJECT_HANDOFF.md) and tell it as: what I saw, what I believed, what it was, how I know it's gone.

## What to say about your own part

It was built with an AI assistant. That is no disadvantage if you say it clearly and can explain the result. It is a big one if you claim
something else and the third question shows it.

**Yours**, and worth naming:

- The requirements: works offline, nothing without consent, costs nothing, nothing may be invented.
- Decisions with consequences: leaving Azure for Supabase; PostgreSQL on the same machine when Azure had no capacity, under conditions you set; never lifting the spending limit; approving each risky step.
- Limits you set: LYRA stays separate because of its privacy promise; the projects stay independent; tests use made-up data only.
- What you have read, changed, broken and repaired yourself. Make this list longer with the exercises.

**Not yours to claim:** "I wrote all of it by hand." "It has users." "It's secure."

A sentence that holds: *"I designed the requirements and made the decisions, had an AI assistant implement much of it, and then worked through the
code until I could explain and change it. For example …"* The last part must be true. That's what these lessons are for.

## Exercise

Set a clock to 40 minutes, take paper, and design it for *shared* lists (two people, one shopping list). Then compare: whose counter? Who may
remove whom? What does a removed person's device keep?

## Final check

You're done when you can do these without looking:

- [ ] Draw the system, and say for each box what happens when it fails
- [ ] Write `sync_push` in pseudocode
- [ ] Do a three-way merge with nested objects by hand
- [ ] Explain why a version number isn't enough after a restore
- [ ] Name three things the project can't do, and why
- [ ] Tell one bug from first sign to proof
- [ ] Say what is yours, in two honest sentences
