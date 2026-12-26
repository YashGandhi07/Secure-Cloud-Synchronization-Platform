# Architecture

```mermaid
flowchart LR
  subgraph Devices
    P[Python apps<br/>personal_cloud.py] ; N[NORTHFLINT<br/>bridge, outgoing only] ; I[IntegrityCore<br/>independent verifier] ; O[Owner's browser]
  end
  subgraph VM[One VM, app subnet]
    G[Gateway: Caddy<br/>TLS, portal allowlist] --> A[API: FastAPI<br/>role platform_api] ; W[Worker<br/>checks, alerts, backups]
  end
  P & N & I & O -->|HTTPS 443| G
  A & W --> D[(PostgreSQL<br/>same VM, internal network)]
  A & W --> S[(Blob storage<br/>files, backups)]
  W -.->|once a provider is set| E[Email alerts]
  U[Outside check] -->|/v1/uptime| G
  X[(Cassandra lab<br/>separate network, normally absent)]
```

| Decision | Reason | What it costs |
|---|---|---|
| One VM with containers, no Kubernetes | The free sizes have 1 GiB of memory; gateway, API and worker used about 120 MB together when measured | One server is one point of failure |
| Own small identity service, not Keycloak or Entra External ID | Keycloak needs more memory than the VM has; no third-party dependency | I must maintain it; hence the tests |
| API and worker are separate processes | Only the worker holds the owner's database login and the backup key | Two containers |
| PostgreSQL does rate limits, queue and locks | No Redis to run or pay for | Fine at this size, not for thousands of requests a second |
| PostgreSQL on the VM | Azure had no capacity for the free managed size (six refusals on 26 December 2026). No extra cost | Shares 1 GB of memory; no point-in-time restore, so up to an hour of changes can be lost with the server. Moving later is rehearsed |
| Address of the database is a setting, its password a secret | Moving it never touches encryption keys | URLs are put together on the server |
| The transaction ends before the reply is sent | FastAPI does it the other way round by default, so a device could hear "saved" too early | One explicit option, guarded by a test |
| Two connection pools and a queue | A request that holds one connection and waits for another can lock everyone out | At most 8 long and 6 short connections |
| Long polling, not WebSocket or push | Works through anything; changes arrived in about 1 s in tests | An open request per connected device; nothing arrives while an app is closed |
| Telemetry is ours, not Azure Monitor | Log ingestion is billed | 14 days of history |
| Cassandra isn't part of the platform | It needs several GB and exists only for experiments | Created on demand |

## Synchronisation

Each item has a **version**; each person and application has one increasing **sequence**.

1. A device saves locally first, then sends the change with the version it was based on.
2. The server locks that person's sequence row. If the version is current it stores the change and gives it the next number. Otherwise it returns its own copy as a conflict and changes nothing.
3. The device merges (three-way, field by field for JSON) and sends again.
4. Other devices ask for everything after their last number.

The lock matters. Without it, two writers could commit out of order and a reader could move past a change it never saw. Removing it makes the four-device test fail. Deletions are kept as markers, so an offline device learns about them. Ten earlier versions are kept, for up to 90 days.

**After a restore from a backup**, the server is older than its devices. Every pull carries the moment of the restore. A device that hasn't seen that moment compares everything again: what the backup holds in an older version it replaces, what is missing it sends, and what someone edited since the restore it merges. A file's contents can only come from a device that has them. One case can't be decided: a device that was away for the restore, and finds an item re-edited but with a lower version number than its own, keeps its own values; the other edit stays in the version history.

Files are split into pieces of at most 4 MB, named by their hash and referenced by an item. Interrupted uploads resume, and unused pieces are collected after a day.

## Limits I know of

One region, one server: an outage of either stops sync, while applications keep working offline. A person has at most 2,000 items per application and 200 MB of files. Growing means a larger VM first, then several API servers behind a load balancer (the API keeps no state in memory except request counts), then PostgreSQL high availability. None of that is free or tested.

Load over the internet against the Azure server, 26 December 2026: 40 devices writing while 60 waited gave 59 writes and 59 reads a second for 40 s. 95% of writes took under 160 ms, the slowest 1.9 s. The API then used about 85% of one core, so **this is near the limit of this server**. No acknowledged change was lost. In that run 14 of 169 waiting requests got no answer, because quiet connections died on the way. The gateway now sends keep-alives every 2 s; two repeats under the same load answered all 449, at 61 and 63 writes a second.

Five minutes at a third of that rate (20 writing, 30 waiting): 10,113 writes, 95% under 65 ms, none lost, all 629 waiting requests answered, processor 26% on average, memory 59%.

The VM earns CPU credits slowly and is throttled when they run out, so this rate can't be kept up for long.
