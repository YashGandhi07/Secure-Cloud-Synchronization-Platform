# API

Two doors, both HTTPS and JSON. `PROJECT` is `https://<reference>.supabase.co`.

## For applications acting for a person

Headers: `apikey: <publishable key>` (not a secret) and `Authorization: Bearer <access token>`, which lasts 15 minutes.

| Area | Call |
|---|---|
| Sign in | `POST PROJECT/auth/v1/token?grant_type=password` and `...=refresh_token`; second factor: `/auth/v1/factors/{id}/challenge`, `/verify` (Supabase Auth) |
| Everything else | `POST PROJECT/rest/v1/rpc/<function>` with the arguments as a JSON object |

| Function | Arguments | Answer |
|---|---|---|
| `me`, `export_me` | | The account; everything held about it |
| `device_hello`, `devices`, `device_end` | `name, app`; none; `id` | Names this device; lists them; signs one out at once |
| `recovery_codes_new` | | Ten codes, shown once. Needs the second factor |
| `consent_give`, `consent_withdraw` | `app, policy_version`; `app` | Withdrawing erases the server's copy |
| `sync_push` | `app, changes` (1 to 50) | `applied`, `conflicts` with the server's copies, `cursor` |
| `sync_pull` | `app, since` | `changes` (at most 200), `cursor`, `more`, `restored_at` |
| `sync_versions` | `app, id` | Up to 10 earlier versions |
| `sync_report` | `app, failure` | `offline`, `refused`, `storage`, `decrypt` or `other` |
| `file_path` | `app, sha256` | Where to download it: `GET PROJECT/storage/v1/object/authenticated/files/<path>` |
| `app_config` | `app, version, install` | Public, no account. Versions, flags, notice. Never put secrets in it |
| `feedback_send` | `app, kind, message` | `problem`, `idea` or `other`; at most 10 a day |
| `admin`, `beta` | `what, args` | The portal's doors |

- Upload a piece: `PUT PROJECT/functions/v1/files/{app}/{sha256}`, at most 4 MB.
- With a code from the administrator, not signed in: `POST PROJECT/functions/v1/account/join {"code", "email", "password", "notice", "adult": true}`, `POST .../account/reset {"code", "password"}`.
- Lost authenticator: `POST PROJECT/functions/v1/account/recover {"code"}`. Delete the account: `DELETE PROJECT/functions/v1/account {"password"}`.
- Live: join the private Realtime channel `sync:<user id>:<app>`; the event `changed` means "pull now".

A change is `{"id": uuid, "kind": "setting", "base_version": 0, "body": base64 or null, "blobs": []}`. When `restored_at` changes, the server came back from a backup and the device must compare everything again. `401` sign in, `403` no consent or no second factor, `413` storage full, `422` refused content, `429` too many.

`clients/python/personal_cloud.py` does all of this in one file without other packages.

## For machines and programs

Base `PROJECT/functions/v1/api`, with `Authorization: Bearer <credential>` made in the portal. The paths don't change within a version.

| Scope | Call |
|---|---|
| `metrics`, `errors`, `integrity`, `deployments` | `POST /v1/ingest/<scope>` |
| `verify` | See below |
| `backup` | `GET /v1/backup/state`, `GET /v1/backup/object/{path}`, `POST /v1/backup/done` |
| `collect` | `POST /v1/collect`: the database's own request to delete files |
| none | `GET /healthz`, `GET /v1/uptime` (503 when something is wrong), `GET /v1/apps/{app}/config?version=1.2.3` |

## Contract for an independent verifier (scope `verify`)

IntegrityCore uses this. The verifier makes up the data and keeps its own copy, so it never has to trust this platform.

| Call | Meaning |
|---|---|
| `POST /v1/verify/canaries` with 1 byte to 64 KB | Stores them in the database and in file storage. Returns `id`, `created_at`, and `expired` ids (the newest 50 are kept) |
| `GET /v1/verify/canaries/{id}/database`, `/objects` | The live copies |
| `GET /v1/verify/canaries/{id}/restored` | The copy read out of the latest restored backup; `X-Drill` names the drill. 404 until one ran |
| `POST /v1/verify/drill` | Asks for a restore drill, at most six an hour. It runs when GitHub next looks: hourly by plan, often later |

PersonalCloud never calls IntegrityCore and works the same without it.
