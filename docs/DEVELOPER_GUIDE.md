# Developer guide

How to use PersonalCloud from an application, and how to work on PersonalCloud itself.

## An application in ten lines

**Python** 3.11 or newer, one file, no other packages: copy `clients/python/personal_cloud.py`.

```python
from pathlib import Path
from personal_cloud import Cloud, CloudError

cloud = Cloud("https://PROJECT.supabase.co", "sb_publishable_...", "myapp", Path.home() / ".myapp")
cloud.put("theme", {"dark": True})          # works before anybody signs in, and offline
if cloud.sign_in(email, password):          # False: ask for the second factor and call again with it
    cloud.allow_sync("privacy-1")           # after the person said yes
    cloud.start(on_change=lambda _: redraw())
```

**TypeScript**, browser or Node 24, one file: `clients/typescript/personal-cloud.ts`; for Node also `node-store.ts`.

```ts
import { BrowserStore, Cloud } from "./personal-cloud.ts";

const cloud = await Cloud.open(url, key, "myapp", new BrowserStore("myapp"));
await cloud.put("theme", { dark: true });
if (await cloud.signIn(email, password)) { await cloud.allowSync("privacy-1"); cloud.start(redraw); }
```

**Swift** 6, macOS and iOS: add `clients/swift` as a package.

```swift
let cloud = try Cloud(url: url, key: key, app: "myapp", folder: folder, tokens: Keychain(account: "myapp"))
try await cloud.put("theme", ["dark": true])
if try await cloud.signIn(email: email, password: password) { try await cloud.allowSync("privacy-1") }
for await _ in cloud.changes() { redraw() }        // keeps in step while this runs
```

A complete application is `examples/notes`: `scripts/dev.sh account ana` makes a local account, then `node examples/notes/serve.mjs`, then open the address it prints twice, the second time with `?device=2`.

## The same in all three

| | Python | TypeScript | Swift |
|---|---|---|---|
| Sign in, out | `sign_in`, `sign_out` | `signIn`, `signOut` | `signIn`, `signOut` |
| Remove everything here; delete the account | use another folder; `DELETE /functions/v1/account` | `eraseDevice`, `deleteAccount` | as Python |
| Turn sync on, off | `allow_sync`, `stop_sync` | `allowSync`, `stopSync` | `allowSync`, `stopSync` |
| Data | `put`, `get`, `delete`, `names` | same | same |
| Files | `put_file`, `get_file` | `putFile`, `getFile` | `putFile`, `getFile` |
| Exchange once | `sync` | `sync` | `sync` |
| Keep in step | `start`, `stop` | `start`, `stop` | `for await … in changes()` |
| How far along | `pending`, `backed_up_until` | `pending`, `backedUpUntil` | same |
| Own rule for conflicts | `merge=` | `{ merge }` | `merge:` |

Errors: one type, `CloudError`, with the HTTP status and a sentence that can be shown. No network is a special case (`Offline` in Python and TypeScript, `offline` in Swift) and not a failure: the change is kept.

| Status | Do |
|---|---|
| 409 at sign-in | The device holds another account's data. Erase it, or use another folder |
| 401 | Ask the person to sign in again. Local data stays |
| 403 | Sync is off for this application, or the second factor is needed |
| 413, 422 | The change itself isn't acceptable; retrying won't help |
| 429 | The client waits by itself |

Rules: turn sync on only after a clear yes. Show the three states of [SYNCHRONIZATION.md](SYNCHRONIZATION.md). Never put the secret key in an application; the publishable key is meant for it.

## Registering an application

It needs a row in `cloud.apps`, added by a migration: an id, a name and whether its data is `plain` or `encrypted`. See the end of `20261226000001_tables.sql`.

## Versions

- The API is versioned by its paths (`/v1/`) and by function names. Within a version, fields and functions are only added. Clients ignore fields they don't know.
- A change that would break clients gets a new name next to the old one, which stays until no supported version uses it.
- `app_config` tells an application whether its version is still supported. Raise `min_version` in the portal to retire old ones.
- The three clients share a local format per language only. An update of the client keeps the local data.

## Working on PersonalCloud

Needs Docker, Node 24 and Python 3.12 or newer; for the Swift tests a Mac.

```bash
scripts/dev.sh up         # the whole platform on your computer
scripts/dev.sh test       # about two minutes
scripts/dev.sh test -k conflict
python tests/scenarios.py --count 1000            # random histories; --only N repeats one
python scripts/mutants.py                          # do the tests notice broken rules?
```

| Folder | |
|---|---|
| `supabase/migrations` | tables and all rules |
| `supabase/functions` | the three functions that need the secret key |
| `clients` | the three clients; `merge-cases.json` is the common truth about merging |
| `portal` | administration, plain HTML and JavaScript |
| `backup`, `scripts` | backups, deployment, measurements |
| `bridges` | NORTHFLINT |
| `tests` | `supabase`: against the local stack; `live`: against the hosted project; `scenarios.py`: random histories |

A new rule needs a test that fails without it, and an entry in `scripts/mutants.py`. A new public function must be added to the list in `test_operations.py`, on purpose.
