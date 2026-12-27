# 14. Performance

**Goal:** measure honestly, read percentiles, and find what is slow before changing anything.

## Percentiles

100 requests: 99 take 10 ms, one takes 1,000 ms. The average, 20 ms, describes none of them. **P50** (half are quicker) is the normal case,
**P95** and **P99** are what people complain about. Someone whose application makes 50 requests meets the P99 in four of ten sessions
(1 − 0.99⁵⁰ = 0.39).

## Our numbers

| What | P50 | P95 | P99 | Conditions |
|---|---|---|---|---|
| Push, live | 44 ms | 105 ms | 133 ms | 100 devices of 10 people, 1,568 requests with pulls, from a Mac to the region in Canada |
| Pull, live | 44 ms | 71 ms | 105 ms | the same; the worst request took 1,390 ms |
| Device to device | 0.5 s | | | Mac and a computer at GitHub, 10 changes, worst 0.73 s |
| Finding changes in SQL | 0.01 ms | | | 400,000 items, local |

Look at the first and last line: the database needs a hundredth of a millisecond, the request 44. The rest is network, TLS, gateway and
the check of the token. **Making the query faster would change nothing.** (Amdahl's law: you can only win the part you improve.)

## Measuring without fooling yourself

- State the conditions: machine, amount of data, number of devices, duration.
- Repeat, use the median, say how much it varies.
- Send at a fixed pace. If a client waits for a slow answer before sending the next request, it sends fewer just when it's slow, and
  the numbers look better than reality. This is called *coordinated omission*. Our load program does wait, so
  the numbers describe 100 devices working, not a fixed rate.
- Check that nothing was lost. Quick and wrong is easy.
- Compare with and without the thing you praise. The index was removed to see what it is worth: tenfold.

## Little's law

*Requests in progress = rate × duration.* 40 requests a second at 50 ms: two at a time. That's why a small database is enough. If something
holds each for 5 seconds, it's 200, and the connections run out.

Just that happened on Azure: 110 requests failed while the processor was idle. Each held a database connection while waiting for
something else. The remedy: don't hold one resource while waiting for another.

## Hot rows

The first version counted requests with `update … set n = n + 1`. All requests wanted the same row and waited for each other. Now each one appends a row of its own, and once a minute they are added up. The most common performance bug isn't slow work but waiting in line.

## Limits, known and unknown

Tested: 100 devices for a minute. Not tested: 72 hours, thousands of devices. Free plan: 5 GB of traffic a month. A pull without news
is under 1 KB, so asking every 5 seconds would be some 17,000 requests a day per device. That's why the live channel exists.

## Exercise

`python scripts/load.py --local --devices 20 --people 2 --seconds 20`, then with `--devices 200 --people 20`. What grows first: P50, P95 or errors? Say what is in line, and for what.

## Questions

1. Why is an average of response times nearly useless?
2. Processor at 5%, requests time out. Where do you look?
3. Why does an index make writing slower?

<details><summary>Answers</summary>

1. Few very slow requests move it a lot, and it doesn't tell how many people suffer.
2. What do requests wait for? Locks (`pg_stat_activity`), a pool of connections, another service.
3. Each insert must also be sorted into the index, and that must be logged, too.
</details>
