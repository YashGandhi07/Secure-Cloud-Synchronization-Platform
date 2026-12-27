# 5. How Supabase is built, and how we use it

**Goal:** know which part answers a request, and why our tables aren't reachable.

## The parts

```mermaid
flowchart LR
  C[Client] --> G[Gateway: checks the project key]
  G --> A[Auth: accounts, tokens]
  G --> P[PostgREST: tables and functions as a web API]
  G --> R[Realtime: messages over WebSocket]
  G --> S[Storage: files]
  G --> E[Edge Functions: our TypeScript, in Deno]
  A & P & R & S --> D[(PostgreSQL)]
  E --> D & S
```

Everything is around one PostgreSQL. The tables of Auth and Storage are in it too, in their own schemas, and that's why a row in
`cloud.sync_items` can refer to `auth.users`, and an account's deletion removes everything belonging to it.

## The road of a request

1. The client calls `POST /rest/v1/rpc/sync_pull` with the publishable key and its access token.
2. The gateway checks the key. This key is not a secret: it names the project.
3. PostgREST checks the token's signature, takes the database role `authenticated`, stores the token's content where SQL can read it
   (`auth.uid()`, `auth.jwt()`), and calls the function.
4. The function asks `cloud.person()` who this is, and works.
5. The result goes back as JSON.

An error raised as `PT429` becomes HTTP 429; that is PostgREST's convention.

## The usual way, and ours

Supabase tutorials put tables into `public` and protect them with policies; clients read and write rows directly. We don't:

| | Tables open, with policies | Functions only (ours) |
|---|---|---|
| Write a feature | Quick | Slower |
| "Push 20 changes, all or none, with a lock" | Not possible directly | Natural |
| A forgotten policy | Data is open | The table isn't reachable anyway |
| What can be called from outside | Hard to see | A list, checked by a test |

Policies exist underneath as a second wall. If a function had a bug, row-level security still separates people.

## The other pieces

- **Realtime.** The trigger `announce` calls `realtime.send` when a person's counter moves. The message leaves with the commit. It
  contains only the new position: a device pulls anyway, so there is one way for data to travel, and a missed message costs seconds, not data.
- **Storage.** Clients may read objects under their own id by a policy. They may not write: only our function `files` does, after computing the hash.
- **Edge Functions.** For what SQL can't do: holding the secret key, computing hashes of uploads, deleting objects, answering machines.
- **pg_cron** runs `watch()` each minute, `tidy()` each hour. **pg_net** lets the database call our function. **Vault** keeps the
  credential for that call encrypted.

## Two keys

| Publishable | Secret |
|---|---|
| In every application | Only in Edge Functions, set by Supabase itself |
| Allows what anybody may do | Ignores row-level security |
| Leaked: nothing happens | Leaked: everything is open. Replace it at once |

## Exercise

Look at the table as its owner: `docker exec -it supabase_db_personal-cloud psql -U postgres -c 'select * from cloud.sync_items'`. Then try to read it as a client, with the publishable key from `scripts/supabase.sh status`:
`curl "http://127.0.0.1:54321/rest/v1/sync_items" -H "apikey: <publishable key>"`. Explain the answer.

## Questions

1. Why is it fine that the publishable key is in the browser?
2. What happens to synchronisation if Realtime is down?
3. Why does the message contain no data?

<details><summary>Answers</summary>

1. It identifies the project and gives no rights to data. Rights come from the person's token and the rules.
2. Clients ask every five seconds instead. Slower, nothing lost.
3. Messages can get lost or arrive in another order. If data came that way, there would be two ways to keep right. Also less is exposed.
</details>
