# Applications

Each application is its own repository, uses only the documented API, and keeps working when this platform is away. A new one needs a row in `apps` (a migration), a sync mode, and a client library or the plain API.

| Application | Connected how | State |
|---|---|---|
| NORTHFLINT | `bridges/northflint.py` runs its collector and sends CPU and memory readings every 30 s. NORTHFLINT isn't changed and stays loopback-only | **Connected to Azure** with its own credential (scope `metrics`), 26 December 2026: real readings of this Mac in the portal under Servers. Runs while you run it |
| IntegrityCore | `integritycore cloud URL` in its own repository, over the [verifier contract](API.md) | **Connected to Azure**: every copy correct in the database, in storage and in a restored backup |
| LYRA | Not connected, by the owner's decision. The server refuses to synchronise it | Independent. Nothing in LYRA was changed |

## Running NORTHFLINT's bridge

```bash
PC_TOKEN=$(cat .tools/northflint-token) python3 bridges/northflint.py --cloud https://SERVER --name macbook
```

On the Windows PC: copy `bridges/northflint.py`, add `--backend PATH\\TO\\NORTHFLINT\\backend`, and use another `--name` and its own credential (portal, Applications, New credential). If a machine stops reporting for ten minutes, a warning opens; a sleeping laptop does that too. Graphics card readings aren't sent: the collector's JSON output doesn't contain them.

Showing cloud metrics inside NORTHFLINT isn't built. It would change NORTHFLINT, which was to stay as it is.

## Running IntegrityCore's check

In the IntegrityCore folder, with its environment active:

```bash
INTEGRITYCORE_CLOUD_TOKEN=$(cat ../personal-cloud/.tools/integrity-token) integritycore cloud https://SERVER --publish
```

It exits with an error if any copy is wrong. Run it after every release, restore or move. PersonalCloud never calls it: all of PersonalCloud's own tests run without it installed.

## Later, and why not now

| Feature | Needs |
|---|---|
| Push notifications | Apple Developer Program, paid. Open applications already update in about a second |
| Email to real people | A provider and a domain. Until then registration stays closed |
| Browser-based sign-in for third-party apps (OpenID Connect) | More work; own apps use `/sso/token` |
| Staging in Azure, second region, high availability | More than the credit allows |
| Spans across services | Trace ids are recorded; a trace viewer isn't built |
