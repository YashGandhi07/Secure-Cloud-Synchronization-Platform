# 6. Who are you, and what may you do?

**Goal:** tell the two apart and follow both through the code.

- **Authentication:** who is this? Password, second factor, token.
- **Authorization:** may this person do that? Rules.

## Signing in

```mermaid
sequenceDiagram
  participant D as Device
  participant A as Supabase Auth
  participant DB as Database
  D->>A: email, password
  A-->>D: access token (15 min), refresh token
  Note over D: Has a second factor? Then this token isn't enough yet
  D->>A: six digits from the authenticator app
  A-->>D: new tokens with "aal2"
  D->>DB: sync_pull, access token
  DB->>DB: cloud.person(): session alive? not suspended? second factor used?
  DB-->>D: changes
  Note over D: 15 minutes later
  D->>A: refresh token
  A-->>D: new pair. The old refresh token is used up
```

**Passwords** are stored as a bcrypt hash: slow on purpose and salted, so that a stolen table is expensive to try.

**The access token** is a JWT: readable content plus a signature. Whoever has the public key can check it without asking anybody.
That's its strength and its weakness: it is valid until it expires, even if you sign the device out. Therefore `cloud.person()` looks up
the session on every call. One small query buys "signed out means now".

**The refresh token** works once. If the same one comes twice, either a thief or a lost answer is behind it. Supabase allows a
short time for the second, then ends the session. Our first server got this wrong and threw out people with bad connections.

**The second factor** (TOTP): the server and the phone share a secret; both compute six digits from it and the time.

**Recovery codes** are ours, since Supabase has none: ten codes with 80 random bits, only their hashes stored, each works once.

## Rules

| Who | May | Checked where |
|---|---|---|
| Visitor | Ask for an application's configuration | the list of public functions |
| Person | Their own data, for applications they allowed | `cloud.person()`, `cloud.consented()`, row-level security |
| Administrator | Totals and actions, never contents | `public.admin()`: row in `cloud.admins`, second factor in the last 12 hours |
| Machine | One application, one scope (`metrics`, `verify`, `backup` and so on) | `public.machine()`: hash of the credential |

**The person never comes from the request.** There is no parameter `user_id`. It comes from the token, always. This removes the most
common hole in web applications, "insecure direct object reference": changing `?user=7` to `?user=8`.

**Consent is a rule, too.** Being signed in doesn't mean the application may upload. Without a row in `cloud.consents` the server
refuses with 403.

## Why, and what else

| Decision | Alternative | Reason |
|---|---|---|
| Supabase Auth | Our own, as on Azure | Less of our code guarding passwords. Lost: one key per application, Argon2id |
| Session lookup for each call | Trust the token until it expires | Fifteen minutes is long after a phone is stolen |
| Machine credentials separate from people | A "service account" with a password | One scope each, can be revoked alone |

## Exercise

Take an access token from a test, decode its middle part at the command line (base64), and find `session_id`, `aal`, `exp`. Change one
character and send it. Which part of the system refuses?

## Questions

1. Name authentication and authorization in "the bouncer checks your ticket, and your ticket says row 5".
2. Why not make the access token valid for 30 days?
3. A person signs out a stolen laptop. What stops the laptop's still valid token?
4. Why store only the hash of a credential that is random anyway?

<details><summary>Answers</summary>

1. Checking the ticket is genuine: authentication (loosely; it proves a right). Row 5: authorization.
2. It can't be taken back by itself; a stolen one would work for 30 days.
3. `cloud.person()` finds no session and answers 401. The data already on the laptop stays there.
4. Who reads the table (a leaked backup, for instance) still can't use them. No salt is needed because 256 random bits can't be guessed.
</details>
