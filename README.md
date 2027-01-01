# PersonalCloud: Secure Cloud Synchronization Platform

An offline-first synchronisation backend for my own applications, built on PostgreSQL and Supabase.

Applications that keep data on several devices have to survive lost connections, repeated requests, crashes and edits made in two places at once. Many handle this by letting the last write win, which silently discards somebody's work. PersonalCloud saves every change on the device first, sends it when there is a connection, and never overwrites a version the device has not seen. If two devices changed the same item, their changes are merged field by field.

![Two devices, one of them offline for a while](docs/assets/demo/two-devices.gif)

*Two devices of one account in the example application, recorded in real time against the local stack ([video](docs/assets/demo/two-devices.mp4)).*

> **Status, 28 December 2026:** live and private, without users. Registration is closed. A [private beta](docs/BETA.md) by invitation is deployed but not open. Nobody outside the project has reviewed it.

## What it does

- **Synchronisation** with consent, live updates and field-by-field merging, through client libraries in Python, TypeScript and Swift that pass the same tests
- **Accounts** with a second factor, recovery codes, a list of signed-in devices, data export and deletion
- **Files** in pieces of up to 4 MB, whose SHA-256 the server computes itself
- **Backups** that count only after they have been restored and compared
- **Operations** in one portal: monitoring, incidents, backups, audit log, applications and invitations

## Results

| | Measured |
|---|---|
| Random histories of several devices with lost, repeated and late requests and crashes | 10,000, of which 0 lost or mixed a change |
| Load on the hosted project: 100 devices for 40 seconds | 1,568 requests, all answered; push P95 105 ms |
| Load on the local stack: 100 devices for 45 minutes | 107,432 requests, all answered; 0 confirmed changes lost |
| From one device to another, Mac to Linux over the internet | median 0.52 s |
| Rules broken on purpose, one at a time, to test the tests | 55 of 55 noticed |
| Last restored backup of the live project | 36 tables and 36,330 rows identical, 24 files intact |
| Running cost | $0, within the free plans of Supabase, GitHub and Vercel |

Programs, conditions and limits of these measurements are in [benchmarks](docs/BENCHMARKS.md).

## My decisions

I set the requirements for PersonalCloud and made the decisions that shaped it:

- **Offline first, and nothing syncs without consent.** An application has to be useful before anyone signs in.
- **No running cost.** I moved it from Azure to Supabase's free plan instead of raising a spending limit.
- **Nothing old is deleted until the new copy is proven.** The Azure version went only after every table and file had been compared.
- **Applications stay separate.** Each has its own repository and uses PersonalCloud through its API.

## Architecture

![Architecture](docs/assets/diagrams/architecture.png)

| Part | Technology |
|---|---|
| Database and rules | PostgreSQL 17, PL/pgSQL, row-level security, `pg_cron` |
| Platform | Supabase: Auth, Realtime, Storage, Edge Functions (TypeScript, Deno) |
| Clients | Python, TypeScript and Swift, with SQLite or browser storage |
| Portal and example application | HTML, CSS and JavaScript without a framework or a build step |
| Tests and operations | pytest, Docker, GitHub Actions |

The rules live in the database, because everything that reaches the data passes through it. Tables are in a schema that the web API does not serve; applications can call only the functions that a test lists by name. The reasons are in [architecture](docs/ARCHITECTURE.md).

### Synchronisation

![How a change reaches another device](docs/assets/diagrams/sync.png)

A change names the version it was based on. If that version is no longer current, the server writes nothing and returns its copy. If an answer is lost, the client sends again, and the server recognises the same content. Details are in [synchronisation](docs/SYNCHRONIZATION.md).

### Data model

![Database of synchronisation](docs/assets/diagrams/database.png)

All 33 tables are described in [database](docs/DATABASE.md).

## Install

You need Docker, Node 24 and Python 3.12 or newer. This starts a complete Supabase on your own computer; it does not touch the live project.

```bash
scripts/dev.sh up                  # database, accounts, storage, live updates and functions
scripts/dev.sh account ana         # a made-up account; prints its password once
node examples/notes/serve.mjs      # http://127.0.0.1:8100, and with ?device=2 a second device
scripts/dev.sh account boss admin  # an administrator
scripts/dev.sh portal              # http://127.0.0.1:8099
scripts/dev.sh down
```

The local stack needs no configuration. A hosted project is set up with `scripts/deploy.sh PROJECT_REF`, which applies the migrations, the settings in `supabase/config.jsonc` and the functions, and then checks that the project is healthy. See [operations](docs/OPERATIONS.md).

## Use it in an application

```python
from pathlib import Path
from personal_cloud import Cloud               # one file without other packages: clients/python/personal_cloud.py

cloud = Cloud(URL, PUBLISHABLE_KEY, "notes", Path.home() / ".notes")
cloud.put("groceries", {"text": "milk, eggs"})  # saved on this device at once: before signing in, and offline

if cloud.sign_in(email, password):              # False: ask for the second factor and call again with it
    cloud.allow_sync("privacy-1")               # after the person has agreed
    cloud.sync()                                # sends and receives; safe to repeat
    print(cloud.pending(), "changes waiting")
```

The [developer guide](docs/DEVELOPER_GUIDE.md) covers live updates, files, custom merging and the other two languages.

## Screenshots

| Management portal | Servers |
|---|---|
| ![Portal, overview](docs/assets/screenshots/portal-overview.png) | ![Portal, servers](docs/assets/screenshots/portal-servers.png) |
| **Synchronisation** | **Beta: conditions before anybody can be invited** |
| ![Portal, synchronisation](docs/assets/screenshots/portal-sync.png) | ![Portal, beta](docs/assets/screenshots/portal-beta.png) |

| Notes, the published page | Its privacy notice |
|---|---|
| ![Notes](docs/assets/screenshots/notes-live.png) | ![Privacy notice](docs/assets/screenshots/notes-privacy.png) |

*The portal shows the local stack under a load test with made-up accounts, not the live project. The notes were typed for the picture and never left the browser.*

## Performance

![Response time](docs/assets/charts/latency.png)

![Accidents that lost no change](docs/assets/charts/accidents.png)

## Security and reliability

- **Isolation:** row-level security on all 33 tables, tested by acting as one person against another's data, locally and on the live project.
- **Administration** needs a recent second factor. Every action of an administrator is in the audit log.
- **Invitations** are single-use codes of 80 random bits, stored as hashes, with limited attempts per address.
- **The readiness gate:** the database refuses to create an invitation until ten conditions hold, among them a restored backup and a second factor for every administrator.
- **Backups:** made every 12 hours, encrypted with AES-256-GCM, and restored each time.

![Backup and recovery](docs/assets/diagrams/backup.png)

The [threat model](docs/THREAT_MODEL.md) names what is not covered. Report problems as described in [contributing](CONTRIBUTING.md).

## Tests

```bash
scripts/dev.sh test            # 139 tests against the local stack
python tests/scenarios.py      # random histories with accidents; each can be repeated by its number
python scripts/mutants.py      # breaks 55 rules one at a time; the tests must notice each
python scripts/load.py --local # many devices at once; counts lost changes
python -m pytest tests/live    # the live project, with throwaway accounts
```

## Known limitations

- No client encrypts data on the device yet, so the operator and Supabase could read it.
- If two devices rewrite the same text, one version wins unless the application decides otherwise. The other stays in the history. The example application keeps both.
- The most devices tried at once is 100, and the longest load test ran for 45 minutes, locally.
- One region, one operator, a free plan without guarantees, and no outside review.
- A total loss can cost the server up to 12 hours of changes, or more if neither GitHub nor the Mac ran the backup. Devices send theirs again.

The full list, with reasons, is in [known limitations](docs/KNOWN_LIMITATIONS.md).

## Documentation

| To | Read |
|---|---|
| Judge it | [Engineering audit](docs/FINAL_ENGINEERING_AUDIT.md), [review guide](docs/REVIEW.md), [security](docs/SECURITY.md), [threat model](docs/THREAT_MODEL.md), [benchmarks](docs/BENCHMARKS.md) |
| Understand it | [Specification](docs/TECHNICAL_SPECIFICATION.md), [architecture](docs/ARCHITECTURE.md), [database](docs/DATABASE.md), [synchronisation](docs/SYNCHRONIZATION.md) |
| Use it | [Developer guide](docs/DEVELOPER_GUIDE.md), [API](docs/API.md), [connected applications](docs/INTEGRATIONS.md) |
| Run it | [Private beta](docs/BETA.md), [operations](docs/OPERATIONS.md), [recovery](docs/DISASTER_RECOVERY.md), [deployment report](docs/DEPLOYMENT_REPORT.md), [Free plan](docs/FREE_PLAN.md) |
| Learn from it | [18 lessons](docs/learning/README.md), [handoff](docs/PROJECT_HANDOFF.md) |

An [earlier version on Azure](docs/history/README.md) was retired on 27 December 2026; its code is under the tag `azure-final`.
