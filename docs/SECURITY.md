# Security model

| Threat | Protection | Checked by |
|---|---|---|
| One person reading another's data | Every function filters by the signed-in person, and row-level security holds even if one forgot | `test_other_people_see_and_change_nothing`, `test_the_database_itself_separates_people` |
| Calling something that wasn't meant to be public | No table is served by the web API. Callable functions are listed by name in a test, for visitors and for signed-in people | `test_only_the_listed_functions_can_be_called`, `test_every_table_is_protected` |
| One application reading another's data | Each function takes the application and filters by it. All of a person's applications share one token, though: see below | `test_files` |
| Administrator reading synced content | The portal has one function, which returns totals and masked addresses | `test_the_portal_shows_what_is_there` |
| Guessed passwords and codes | Supabase's limits per address; our own for recovery codes and deletion | `test_recovery_codes_cannot_be_guessed_at_length` |
| Joining without an invitation, twice with one, or beyond the places | Codes of 80 random bits, stored as hashes; used up in the transaction that makes the account | `test_beta.py` |
| Two people on one device | Signing in is refused while the device holds another account's data | `test_a_device_never_mixes_two_peoples_data` |
| Stolen session | Tokens last 15 minutes and are checked against the session on every call. A refresh token used twice ends the session | `test_devices_can_be_seen_and_signed_out_at_once`, `test_a_replaced_refresh_token_doesnt_work_for_long` |
| Portal abuse | Administrator role, a second factor used in the last 12 hours, every change recorded | `test_administration_needs_...`, `test_an_administrators_second_factor_must_exist_and_be_recent` |
| Someone listening to live updates | Private channels, checked by policy; messages carry no content | `test_live_channels_are_private` |
| Forged file contents | The server computes the hash; people can't write to storage | `test_only_the_server_writes_to_storage`, `test_file_refusals` |
| Leaked machine credential | Only its hash is stored; scopes; can be revoked | `test_credentials_work_only_for_their_scope_until_revoked` |
| Altered or cut-off backups | AES-256-GCM per piece; each backup is restored and compared | `test_drills_compare_everything_and_notice_damage` |

Each of these rules was also broken on purpose, one at a time, to see that a test notices (`scripts/mutants.py`).

## Where the secrets are

| Secret | Where |
|---|---|
| Supabase secret key | Only inside Supabase's functions. Never in a client, the portal or GitHub |
| Address and credential for deleting files | Supabase Vault |
| Backup key, read-only database password, backup credential | GitHub Actions secrets, and this Mac's keychain |
| Supabase access token for deploying from GitHub | Not stored. It would open the whole account; deploy from the Mac instead |

## Where the data is

| What | Where | Checked |
|---|---|---|
| Database, accounts, stored files | Supabase, `ca-central-1` (Canada) | project settings, 27 December 2026 |
| Edge Functions | where the caller is nearest: `ca-central-1` for a caller in Canada, another region for one abroad | header `x-sb-edge-region` |
| Twice-daily backup | made and test-restored on a GitHub machine, usually in the USA. While it is tested it exists there readable, in a machine that is destroyed afterwards. The kept archive is encrypted | `watch.yml` |
| Copy on the Mac | with the owner | |

So the data **rests** in Canada, but it isn't guaranteed never to leave it. Supabase and GitHub are companies of the USA and subject to its law, and [Supabase places functions near the caller](https://supabase.com/docs/guides/functions/regional-invocation).
Strict residency would need backups made only on a machine in Canada, functions bound to one region, and a contract; none of that is claimed here.

## Remaining risks

- Supabase can read everything that isn't encrypted on the device. No connected application encrypts there today; the server supports one that does (`sync_mode = 'encrypted'`).
- An application holds a token that works for all of the person's applications here. The old version had one per application. Only connect applications you trust.
- Whoever gets into the Supabase account controls everything. Two-factor sign-in there is the most important protection.
- Backups on GitHub and on the Mac can be deleted by whoever owns those accounts.
- Rate limits for sign-in count addresses as Supabase sees them. We can't test them on the live project beyond a few attempts.
- Erased content stays in encrypted backups: 7 days on GitHub, at most 90 on the Mac and its disk ([how](BETA.md)).
- One administrator, no outside review, no penetration test.
