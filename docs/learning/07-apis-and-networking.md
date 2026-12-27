# 7. APIs and networks

**Goal:** follow a request from the program to the database and back, and know what can go wrong at each step.

## The road

1. **DNS:** the name becomes an address.
2. **TCP:** a connection; three messages before any content.
3. **TLS:** both agree on keys, and the server proves its name with a certificate. From here nobody in between can read or change it.
4. **HTTP:** method, path, headers, body. Answer: a status and a body.

The first three cost round trips. The clients therefore keep one connection and use it again.

## Status codes as an agreement

| Status | Here it means | The client |
|---|---|---|
| 200, 204 | Done, committed | goes on |
| 401 | Session unknown or ended | renews once, then asks the person |
| 403 | Known, but not allowed (no consent, second factor missing) | tells the application |
| 409 | Not used for conflicts, see below | |
| 413, 422 | The request itself is wrong | doesn't repeat it |
| 429 | Too many | waits |
| 502, 503, 504, no answer | The network or server has a problem | keeps the change, tries later |

The important question is always: **may I send this again?** After 422 it's pointless, after 503 it's right.

Conflicts come in a normal 200 answer, since of 20 changes 19 may be applied and one not. One status can't say that.

## Repeating without damage: idempotence

An operation is idempotent if doing it twice has the effect of once. "Set the title to X on top of version 3" is; "add 5" isn't. If the
answer to a push gets lost, the client sends the same again. The server finds version 4 with the same content and answers "applied".

## Waiting between tries

1, 2, 4, 8 … up to 60 seconds (**exponential backoff**), times a random number between a half and one (**jitter**). Without the random
part, a hundred devices that lost the server together come back together, and it fails again. That's a "thundering herd".

## News from the server

| Way | How | Here |
|---|---|---|
| Asking again and again | Simple, wasteful, late | the fallback, every 5 s |
| Long polling | The server holds the answer back | on Azure, before |
| Server-sent events | One direction over HTTP | |
| WebSocket | Both directions, stays open | now, through Realtime |

An open connection can die without a sign. So both sides send a "heartbeat" every 20 seconds.

## Requests that were never answered

On Azure some waiting requests got no answer, and the server's log looked clean. The investigation:

1. Give each request an id, and compare what clients sent with what the server logged. The server had answered.
2. So the answer was lost in between. Look at the connection itself.
3. The first repair changed nothing. It was only recognised because the measurement was repeated.
4. The cause disappeared for good with the move: no more held requests, no gateway of ours. Load tests now count every request: 1,568
   sent, 1,568 answered.

The lesson: "the server answered" and "the client received" are different facts, and need different measurements.

## Exercise

Run `curl -v` against the live function `uptime` and name each line: DNS, TCP, TLS, request, answer. Then turn Wi-Fi off and call
`sync()` in Python. Which error do you get, and where is your change?

## Questions

1. Why is "delete item 7" idempotent and "delete the newest item" not?
2. 401 or 403: a valid token, but sync isn't allowed?
3. Why jitter, if there is exponential backoff already?

<details><summary>Answers</summary>

1. The second time, item 7 is still gone. But "the newest" is now a different item.
2. 403. We know who it is.
3. Backoff alone keeps the devices in step: all wait 1, then all 2. The random part spreads them.
</details>
