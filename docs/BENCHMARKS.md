# Benchmarks

26 and 27 December 2026. Every program here can be run again; each prints its commit. Hosted project: Supabase Free, Canada. Local: Apple M5, 16 GB, Docker.

## Devices

| What | Result | Program |
|---|---|---|
| 100 devices of 10 people on the hosted project, 40 s | 1,568 requests, all answered; 0 changes lost | `scripts/load.py` |
| Push there | P50 44 ms, P95 105 ms, P99 133 ms | |
| Pull there | P50 44 ms, P95 71 ms, P99 105 ms; the slowest of all requests 1,390 ms | |
| The same locally | P50 7 ms, P99 12 to 15 ms | `scripts/load.py --local` |
| 100 devices of 10 people locally, **45 minutes** | 107,432 requests, every answer 200; 0 confirmed changes lost. Push P50 10 ms, P99 34 ms, worst 76 ms. Pull P50 9 ms, P99 34 ms, worst 79 ms | `scripts/load.py --local --seconds 2700` |
| Memory during it | database 170 to 218 MB, while 54,000 changes were written; the other parts stayed within 20 MB. Whether the database's would have levelled off wasn't measured | `docker stats` each minute |
| From one device to another: Mac and a Linux computer at GitHub | median 0.52 s, worst 0.73 s of 10; both offline edits kept | `scripts/two-devices.sh --github` |

## Correctness under accidents

| What | Result | Program |
|---|---|---|
| 10,000 random histories, 155,882 edits, 37,215 files saved | 0 failed. In them 22,032 requests that never left, 19,660 lost answers, 3,928 sent twice, 9,393 late, 11,705 crashes, 5,257 crashes in the middle of receiving, 6,024 edits during a push | `tests/scenarios.py --first 60000` (198 s) |
| The client before 27 December, 1,000 histories with files | **60 failed**: files mixed from two versions, devices that disagreed. Both repaired | the same, with `CLIENT` set to the old client |
| 55 rules broken on purpose | 55 noticed | `scripts/mutants.py` |

## Database

400,000 items: finding new changes 0.01 ms, ten times slower without its index. Details and plans in [DATABASE.md](DATABASE.md); `scripts/query-plans.py`.

## Backups

Made in 31 s, restored and compared in 2 to 3 s, database started for it in 99 s, all at GitHub; [more](DISASTER_RECOVERY.md).

## What these numbers don't say

- The client of the load program waits for each answer before the next request, so a pause of the server isn't counted for requests that would have been sent meanwhile.
- **No run was longer than 45 minutes**, and that one was local. A first attempt didn't count: the tool never renewed its sign-ins, which end after 15 minutes. The plan for 72 hours wasn't carried out: at the pace of the load test it would use more than the plan's monthly 5 GB of traffic. What runs all the time is
  the watching inside the database, once a minute, and it keeps its measurements for 14 days.
- 100 devices at once is the most that was tried.
- The hosted project shares its processor with others. Another hour may look different.
- On Azure, five minutes with 20 writers and 30 waiting devices were measured; [that report](history/AZURE_COMPLETION_REPORT.md) is about a system that has been replaced.
