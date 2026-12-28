# Architecture

As a picture: [diagram](assets/diagrams/architecture.png), [synchronisation](assets/diagrams/sync.png), [data model](assets/diagrams/database.png), [backup](assets/diagrams/backup.png).

```mermaid
flowchart LR
  subgraph Devices
    A[Application<br/>+ client library<br/>+ local SQLite]
    P[Portal<br/>served on your own computer]
  end
  M[NORTHFLINT bridge<br/>IntegrityCore]
  subgraph Supabase["Supabase, Canada"]
    AU[Auth<br/>passwords, second factor, tokens]
    R[REST: functions in schema public]
    RT[Realtime<br/>private channels]
    ST[Storage<br/>private bucket]
    E[Edge Functions<br/>api, files, account]
    DB[(PostgreSQL<br/>schema cloud, row-level security<br/>pg_cron, Vault)]
  end
  subgraph GitHub
    W[Watch, hourly by plan<br/>uptime, backup, restore drill]
    B[Encrypted archives, 7 days]
  end
  Mac[Encrypted archives<br/>on your Mac]
  A --> AU & R & E
  A -. listens .-> RT
  A -- downloads --> ST
  P --> AU & R
  M --> E
  R --> DB
  E --> DB & ST
  DB -- something changed --> RT
  DB -- delete these objects --> E
  W --> E & DB
  W --> B
  DB --> Mac
```

There is no server of our own. The rules live in the database, as functions and policies in `supabase/migrations/`, because everything that reaches the data passes through it.

| Part | Decision and reason |
|---|---|
| Tables | In schema `cloud`, which the web API doesn't serve. Applications can only call the functions in `public` that a test lists by name |
| Who is asking | Every call looks up the session, so signing out a device works at once. A person with a second factor must have used it |
| Ordering | Each person and application has one counter row, locked for every write. A device's cursor can't skip a change that commits late |
| Conflicts | A change names the version it was based on. If that isn't current, nothing is written: the device gets the server's copy, merges field by field, and sends again |
| Live updates | A committed write sends "something changed" on a private channel, without content. The device then pulls. Without the channel it asks every 5 seconds |
| Files | In pieces of up to 4 MB named by their SHA-256. The function `files` computes the hash itself; downloads go straight to Storage under its policy |
| Deleting files | Only the Storage API can. The database keeps a queue and calls the function `api` through `pg_net`; a failure just leaves the queue for the next minute |
| Monitoring | `cloud.watch()` each minute: measures, compares with limits, opens and closes incidents. GitHub watches from outside that it still runs |
| Statistics | Calls are appended and added up each minute, so counting never makes two requests wait for each other |
| Backups | Made outside Supabase, because the Free plan has none. Each one is restored and compared before it counts |

## One write, step by step

1. The application calls `put`. The client stores it in SQLite and marks it as waiting. It works the same offline.
2. `sync` first pulls what is new and merges it, then calls `sync_push` with the waiting items and their base versions.
3. The database checks the session, the rate limit, the consent and the content, locks the counter, writes, keeps the old version, and commits.
4. The trigger's message leaves with the commit. Other devices of this person wake up and pull.
5. If the answer is lost, the client sends again. The server recognises the same content and says "applied".

## What changed from the Azure version

| Azure | Supabase |
|---|---|
| FastAPI server, worker, gateway | PostgreSQL functions, `pg_cron`, three small Edge Functions |
| Requests held open for live updates | Realtime |
| Own accounts, Argon2id | Supabase Auth, bcrypt. Recovery codes are our own, since Supabase has none |
| A separate signing key and token per application | One Supabase token for all of a person's applications |
| Files encrypted by us before storage | Encrypted at rest by Supabase only |
| Backups that nobody could delete for 14 days | Archives on GitHub and on the Mac, which their owner can delete |
| Email for alerts and codes | GitHub's email when a check fails; no email to other people (needs a sender and a domain) |
