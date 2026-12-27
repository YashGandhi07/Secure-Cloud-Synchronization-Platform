# Synchronisation

## Three states a person can be shown

| State | Meaning | How an application knows |
|---|---|---|
| Saved here | In the local database, safe from a crash of the program | `put` returned |
| On the server | Committed; other devices will get it | `pending()` is 0 |
| In a tested backup | An archive that was restored and compared contains it | the change is older than `backed_up_until()` |

The reference application shows exactly these three.

## A normal change

```mermaid
sequenceDiagram
  participant A as Device A
  participant S as Server
  participant B as Device B
  A->>A: put: written to SQLite, marked "waiting"
  A->>S: sync_pull(since 41)
  S-->>A: nothing new
  A->>S: sync_push(item, base_version 3)
  Note over S: lock the person's counter<br/>version is 3, so write version 4, position 42<br/>commit
  S-->>A: applied, version 4
  A->>A: marked "sent"
  S-)B: "something changed" (no content)
  B->>S: sync_pull(since 41)
  S-->>B: item, version 4
```

## Two devices change the same item

```mermaid
sequenceDiagram
  participant A as Device A (was offline)
  participant S as Server
  Note over A: based on version 3
  Note over S: device B has already made version 4
  A->>S: sync_push(item, base_version 3)
  S-->>A: conflict, with version 4. Nothing was written
  A->>A: merge(last common value, mine, theirs)
  A->>S: sync_push(merged, base_version 4)
  S-->>A: applied, version 5
  Note over S: version 4 stays in the history
```

The rule, the same in all three clients and tested against one list of cases (`clients/merge-cases.json`):

| Both changed | Result |
|---|---|
| Different fields of an object | Both changes |
| The same field | This device's value. The other stays in the server's history |
| One deleted a field, the other changed it | The change |
| One deleted the item, the other changed it | The item lives, with the change |
| A file | This device's file as a whole; never a mixture of two. The other stays in the history |
| A list or text as a whole | This device's value. An application can pass its own rule, as `examples/notes` does to keep both texts |

So no conflict is dropped without a trace: either both changes are in the result, or the losing value is an earlier version which `sync_versions` returns.

## When things go wrong

| What | Result |
|---|---|
| The request never arrives | The change stays "waiting" and is sent again |
| The answer is lost | Sent again; the server sees the same content at the next version and says "applied" |
| Two copies of a request | The same |
| Changes arrive late | The device's cursor only moves over what it has stored |
| The program is killed | Local changes and the cursor are in one transaction |
| The server is killed in the middle | PostgreSQL rolls back what had no answer |
| The session ended | The person signs in again; local data stays usable |
| Sync was turned off and on elsewhere | The time of consent differs: the device sends everything again |
| The server came back from a backup | `restored_at` differs: the device pulls all, compares, and sends what the server lost |
| An older application version | `app_config` says it isn't supported any more |
| Failure at the server | The next try waits longer each time, up to a limit, with some randomness so that devices don't return together |

```mermaid
sequenceDiagram
  participant D as Device
  participant S as Server, restored from yesterday
  D->>S: sync_pull(since 90)
  S-->>D: restored_at is new to me
  D->>S: sync_pull(since 0), page by page
  D->>D: which confirmed items does the server lack or hold in an older version?
  D->>S: sync_push(those, on top of the server's versions)
  Note over S: complete again, as far as any device has it
```

## Files

A file is cut into pieces of up to 4 MB, named by their SHA-256. The device asks the server to store each; pieces it has already are skipped, which makes an interrupted upload continue where it stopped. Only then is the item written that lists the pieces, and the server refuses an item whose pieces aren't there. So a file is either complete for other devices or not there at all. A download is checked against the names before it replaces anything.

## Background

`start()` keeps a program in step while it runs: a live channel says "changed", otherwise it asks every five seconds. An operating system may stop a program in the background, above all on phones. The clients can't change that; they catch up at the next start.

## Why this design

| Alternative | Why not |
|---|---|
| Last write wins by clock | Loses edits silently, and device clocks are wrong |
| CRDTs (Automerge, Yjs) | Best for people typing in one document. They keep the whole history, and the server couldn't check quotas or types. Settings and records don't need it |
| Operational transformation | Needs a server that understands every edit |
| Full logical replication | Shows the database's structure to clients, and a device isn't a trusted replica |
| Firebase, CloudKit, PowerSync, ElectricSQL | Work well. Each ties applications to a provider or adds a server; none offers the tested restore with devices healing the server. And building it was the point |
