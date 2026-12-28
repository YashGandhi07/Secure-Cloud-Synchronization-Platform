# Database

PostgreSQL 17 on Supabase. Everything is created by the files in `supabase/migrations/`; nobody changes the hosted database by hand.

## Tables

```mermaid
erDiagram
  AUTH_USERS ||--o{ AUTH_SESSIONS : "signs in"
  AUTH_SESSIONS ||--o| DEVICES : "is named by"
  AUTH_USERS ||--o| ADMINS : "may be"
  AUTH_USERS ||--o{ RECOVERY_CODES : has
  AUTH_USERS ||--o{ CONSENTS : gives
  APPS ||--o{ CONSENTS : "is allowed by"
  AUTH_USERS ||--o{ SYNC_HEADS : "one counter per application"
  AUTH_USERS ||--o{ SYNC_ITEMS : owns
  APPS ||--o{ SYNC_ITEMS : "belongs to"
  SYNC_ITEMS ||--o{ SYNC_HISTORY : "earlier versions"
  AUTH_USERS ||--o{ BLOBS : "file contents"
  APPS ||--o{ FLAGS : has
  APPS ||--o{ APP_CREDENTIALS : "machines use"
  APPS ||--o{ SOURCES : "machines report as"
  SOURCES ||--o{ METRICS : readings
  BACKUPS ||--o{ RESTORED_CANARIES : "proved by"
  CANARIES ||--o{ RESTORED_CANARIES : "read back"

  SYNC_ITEMS {
    uuid user_id PK
    text app PK
    uuid id PK
    text kind
    bytea body "JSON, or ciphertext"
    int version "plus 1 with every change"
    bigint seq "position in the person's order"
    boolean deleted "kept, so other devices learn of it"
    text_array blobs "SHA-256 of each piece"
  }
  SYNC_HEADS {
    uuid user_id PK
    text app PK
    bigint head "highest seq given out"
  }
  BLOBS {
    uuid user_id PK
    text app PK
    text sha256 PK
    uuid object "name in Storage"
    int bytes
    boolean ready "the contents have arrived"
  }
```

For the [beta](BETA.md): `beta_members`, `codes`, `feedback` belong to a person; `usage_days` to nobody.

Without a relation: `security_events`, `audit_log`, `error_logs`, `incidents`, `breaches`, `request_stats`, `sync_stats`, `calls`, `deployments`, `integrity_reports`, `object_deletions`, `rate_limits`, `settings`.

## Who can reach what

1. The schema `cloud` isn't served by the web API.
2. The functions in `public` are the only door. `test_only_the_listed_functions_can_be_called` holds the list, for visitors and for signed-in people.
3. Functions that write a person's data run with that person's rights, so row-level security applies to them as well. Those that need more are `security definer` with an empty `search_path`, and each checks the caller first.

## Transactions and locks

| Situation | What happens |
|---|---|
| Two devices of one person write | The second waits for the row in `sync_heads`. Isolation level `read committed` is enough, because every read that matters comes after the lock |
| The same, seen from the rate limiter | Its row per person is locked during a request as well, so one person's requests run one after the other. The lock on `sync_heads` is the one that is meant; the order must not depend on the limiter |
| Different people write | No common lock |
| Withdrawing consent during a write | Same lock; whichever comes second sees the result of the first |
| Uploads of one person | An advisory lock, so the quota is exact |
| Statistics | Only appended (`calls`), added up each minute. Counting in place made requests wait for each other |

Versions are optimistic concurrency control: a change carries the version it was made from, and nothing is locked while a person thinks.

## Indexes and what they give

`python scripts/query-plans.py` fills a local database with 400,000 items of 200 people (230 MB, about half of what the Free plan allows), runs the queries behind synchronisation, removes the index, and runs them again. Everything is rolled back. Medians of seven, 26 December 2026, Apple M5:

| Query | Time | Plan | Without the index on `(user_id, app, seq)` |
|---|---|---|---|
| Pull, nothing new | 0.01 ms | index scan | 0.12 ms |
| Pull, the last 20 changes | 0.02 ms | bitmap scan | 0.11 ms |
| Push, look up one item | 0.02 ms | primary key | 0.12 ms |
| Push, count a person's items | 0.20 ms | bitmap scan | 0.20 ms |

The index makes the most frequent question, "is there anything new?", about ten times cheaper. Even without it the primary key keeps the cost per person, not per table. The count of 0.2 ms is paid once per push. A stored counter would avoid it, but would be one more thing that can be wrong, so it stays.

`bytea` bodies are not indexed or searched: the server doesn't look inside.

## Growth and retention

| Data | Kept |
|---|---|
| Measurements | 14 days |
| Request and sync statistics | 35 and 30 days |
| Errors | 30 days |
| Security events | 180 days |
| Administrator actions, integrity reports | 400 days |
| Earlier versions | 10 per item, 90 days |
| File contents nothing refers to | 1 day |

`cloud.tidy()` does this hourly. An incident opens at 80% of 500 MB.

## Checking itself

`cloud.check_consistency()` runs once a day. It counts items ahead of their counter, items sharing a position, wrong earlier versions, items whose contents are missing, contents without a stored object of the right size, and stored objects nobody refers to. A finding opens an incident and is never repaired automatically. `test_disagreements_between_records_and_files_are_found` causes each of them.

## Changing the schema

- Add a file with a new number. Never edit one that has been deployed.
- Each migration runs in one transaction: if it fails, or the connection dies, nothing of it remains. `tests/supabase/test_deploy.py` does both.
- The database is updated before the functions, so a migration must work with the functions that are already running. Remove things one release after nothing uses them.
- Backups can only be restored into the same migrations they were made from; the archive names them. Check out that version first, restore, then migrate.
