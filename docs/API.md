# API, version 1

JSON over HTTPS under `/v1`. Outside production, the full schema is at `/docs`. Within v1, fields are only added, so old applications keep working; anything incompatible becomes `/v2` beside it. `GET /v1/apps/{app}/config` tells an application whether its version is still supported. Every response carries `X-Trace-Id`; send `traceparent` to choose it.

| Who | Credential |
|---|---|
| A person | `Authorization: Bearer <access token>`, 15 minutes, renewed with a refresh token that changes on every use |
| An application acting for a signed-in person | `POST /v1/sso/token {"app"}`: an Ed25519 token only that application accepts. Check signature (`/.well-known/jwks.json`), `iss`, `aud` and `exp` |
| A machine or program | A credential made in the portal, with scopes `metrics`, `errors`, `integrity`, `deployments`, `verify` |

| Area | Endpoints |
|---|---|
| Account | `POST /auth/register, verify, login, refresh, logout, reset/request, reset`; `GET /me`, `/me/sessions`, `/me/export`; `DELETE /me`; `POST /me/mfa/setup, confirm` |
| Consent | `PUT` and `DELETE /me/consents/{app}`. Withdrawing erases the server's copy |
| Sync | `POST /sync/{app}` (at most 50 changes), `GET /sync/{app}?since=&wait=`, `GET /sync/{app}/items/{id}/versions`, `POST /sync/{app}/report` |
| Files | `PUT` and `GET /files/{app}/{sha256}` |
| Configuration | `GET /apps/{app}/config?version=1.2.3&install=<random>`: public, never put secrets in it |
| Reports | `POST /ingest/metrics, errors, integrity, deployments` |
| Health | `GET /healthz`: the database answers. `GET /uptime`: 503 when monitoring is silent or a critical incident is open; for a check from outside |
| Administration | `/admin/*`: administrator with a second factor used in the last 12 hours |

A change is `{"id": uuid, "kind": "setting", "base_version": 0, "body": base64 or null, "blobs": []}`. The answer has `applied`, `conflicts` (the server's copies) and `cursor`. A pull also returns `restored_at`, normally null: when it changes, the server came back from a backup and the device must compare everything again. `401` sign in, `403` no consent, `413` storage full, `422` refused content, `429` wait for `Retry-After`.

## Contract for an independent verifier (scope `verify`)

IntegrityCore uses this. The verifier makes up the data and keeps its own copy, so it never has to trust this platform.

| Call | Meaning |
|---|---|
| `POST /verify/canaries` with 1 byte to 64 KB | Stores them in the database and in object storage. Returns `id`, `created_at`, and `expired` ids (the newest 50 are kept) |
| `GET /verify/canaries/{id}/database`, `/objects` | The live copies |
| `GET /verify/canaries/{id}/restored` | The copy read out of the latest restored backup; `X-Drill` names the drill. 404 until one ran |
| `POST /verify/drill` | Asks for a restore drill, at most six an hour |
| `POST /ingest/integrity` (scope `integrity`) | Files a report; the same record is stored once |

PersonalCloud never calls IntegrityCore and works the same without it.
