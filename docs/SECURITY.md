# Security model

| Threat | Protection | Checked by |
|---|---|---|
| One person reading another's data | Row-level security in PostgreSQL, under the queries; the API's role isn't an owner | `test_api_role_is_restricted_by_the_database`, isolation tests, planted bugs |
| Administrator reading synced content | No administrator policy exists on synced tables; the portal gets totals only | `test_admin_cannot_read_synced_items_even_in_the_database` |
| Guessed passwords | Argon2id, limits per address and per account, same answer for unknown accounts | `test_guessing_is_limited`, `test_registration_gives_nothing_away` |
| Stolen session | 15-minute tokens checked against the session each time; reuse of an old refresh token ends it | `test_refresh_rotates_and_reuse_ends_the_session` |
| Portal abuse | Administrator role, recent second factor, address allowlist, audit log the API can't change | `test_every_admin_route_is_guarded`, `test-deploy.sh` |
| Exposed database | No published port, a container network without a way out, passwords, separate role and database per application | `scripts/test-deploy.sh`, `test_only_the_web_ports_answer` over the internet |
| Leaked secrets | Key Vault through managed identity, only in memory on the server, never in Terraform state; pipeline signs in without a stored password | Running; strangers are refused by the vault and the storage (`tests/live`) |
| Erased or altered backups | AES-256-GCM per chunk; 14-day immutable storage | Tamper tests; daily restore of the off-server copy. Deleting and overwriting one with the server's own identity were both refused by Azure |
| Bad release | Checksum, health check, automatic return to the previous version | `scripts/test-deploy.sh` |

## Remaining risks

- The database runs on the server that faces the internet. Whoever takes over that server as root has the data and, through its identity, the keys. The worker connects as the database's superuser.
- The immutability policy isn't locked: the owner of the subscription can remove it, the server can't.
- SSH listens on the server, but the network blocks port 22, and nobody holds its key.
- Alerts by email say only that something is wrong; the details are in the portal. They come from the outside check ([operations](OPERATIONS.md)), up to about 40 minutes late. Azure's budget emails are separate.
- Accounts, metadata and all synced content are readable by whoever controls the server. No connected application encrypts on the device today; the server supports one that does (`sync_mode = 'encrypted'`).
- The row-level policies trust the API to say who is asking. They stop mistakes in queries, not an attacker who runs code inside the API.
- The student account that owns the subscription controls everything. Its own two-factor sign-in is the most important protection.
- Erased content stays in encrypted backups for up to 30 days, and file contents for 14 days.
- One server, one administrator, no outside review, no penetration test; load tests of at most five minutes.

## Before public registration opens

Checked on the deployed server on 26 December 2026. Registration stays closed until every box is ticked.

- [ ] Email verification and password reset arrive at a real mailbox, from a domain with SPF, DKIM and DMARC. *Needs a provider and a domain*
- [ ] Administrator sign-in with second factor, and recovery with a recovery code. *Works for a made-up ordinary account on the live server and for a made-up administrator locally; the real one needs the owner*
- [x] Rate limits count real client addresses; invented headers don't help
- [x] Isolation, forged tokens, administrator routes, closed ports, all from the internet
- [x] Restore drills, IntegrityCore (27 of 27 copies correct), and a full restore onto an empty database server
- [x] A five-minute load test within the CPU credits. *Hours or days: not done*
- [x] An outside check that notices a dead server: stopped the gateway, the alert opened. *The owner still has to confirm that the email arrived*
- [x] Export, second factor, replay of a stolen session, and deletion, with a made-up account on the live server
- [ ] A privacy notice, and a second person trying it
