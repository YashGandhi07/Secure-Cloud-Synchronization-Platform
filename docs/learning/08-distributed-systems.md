# 8. Distributed systems

**Goal:** the few ideas behind all of this, and which promise we make.

## The hard part

Several computers, connected by a network that may lose, delay, repeat and reorder messages. Any of them may stop at any moment.
**If no answer comes, you can't know whether the other side did it.** Everything else follows from this sentence.

## Delivery

| | Means |
|---|---|
| At most once | Send and forget. May be lost |
| At least once | Repeat until confirmed. May arrive twice |
| Exactly once | Not possible for a message alone. Possible for the *effect*: at least once, plus idempotent |

We do the last: repeat, and recognise repetitions by version and content.

## CAP

When the network is cut (P), a system must choose: refuse (keeps consistency) or go on (keeps availability). The honest description
of PersonalCloud has two parts:

- **The server** is one PostgreSQL. It is consistent, and if it can't be reached, there is no server.
- **The devices** go on alone. As a whole the system is available, and the copies differ for a while.

What we promise is **eventual consistency with convergence**: when changes stop and all devices have synchronised, all hold the same. "Eventually" alone would be a weak promise, since they could agree on something wrong. So two more are
tested: no confirmed change is ever contradicted, and every field ever written is still there.

## Orders

- **Total order:** everything in one line. Our `seq` does this *per person and application*. It's cheap because one row is enough.
- **Causal order:** "this came after I had seen that". The base version expresses exactly this for one item: *I had seen version 3.*
- **Vector clocks** express it without a server, one number per device. With a server that numbers everything, one number is enough.

## A server that goes back in time

The nastiest case. The server is restored from yesterday's backup. A device believes "version 9 is confirmed", but the server is at 7
and will soon give out another 8 and 9. **The same number now means different things.** Version numbers alone can't show this.

So every pull carries `restored_at`. If it's new, the device forgets its cursor, compares everything, and sends what the server
lacks. Databases know the idea as "epoch" or "generation".

Turning sync off and on has the same shape: the server's copy was erased. There it's the time of consent.

## Who watches the watchman?

A monitor inside the system dies with it. So there are two: one inside with details, one outside that only asks "is the inner one alive?".
On Azure this was missing at first: incidents were stored in the database whose failure they should report.

## Why, and what else

| Decision | Alternative | Reason |
|---|---|---|
| One server gives the order | Devices talk to each other | Much simpler; devices are rarely on at the same time |
| No replication | Two servers | Budget. Devices are copies already |
| Eventual consistency | Refuse edits while offline | Working offline was the requirement |

## Exercise

`python tests/scenarios.py --only 7` runs one random history. Open the file and find: a lost request, a lost answer, a repeated one, one
that comes late. For each, say which line of `sync_push` makes it harmless.

## Questions

1. Why can't there be exactly-once delivery?
2. Is PersonalCloud CP or AP?
3. A restored server is at version 7, a device knows 9. What would happen without `restored_at`?

<details><summary>Answers</summary>

1. The last confirmation can always be lost, and its sender can't know. So one side must either repeat (maybe twice) or not (maybe never).
2. The server alone: CP. With devices, seen as a whole: AP. The question needs "which part?".
3. The device asks for changes after its old position and hears "nothing new". It never sends what was lost, and later different contents share one number.
</details>
