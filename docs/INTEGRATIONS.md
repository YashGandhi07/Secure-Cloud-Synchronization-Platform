# Applications

Each application is its own repository, uses only the documented API, and keeps working when this platform is away.

| Application | Connected how | State |
|---|---|---|
| NORTHFLINT | `bridges/northflint.py` runs its collector and sends CPU and memory readings. NORTHFLINT isn't changed and stays loopback-only | **Connected**, with its own credential (`metrics`). Runs while you run it |
| IntegrityCore | `integritycore cloud URL` in its own repository, over the [verifier contract](API.md) | **Connected**: 24 copies correct, 0 wrong, 0 missing on 27 December 2026 |
| Notes | `examples/notes`, the reference application, and what beta testers use | Live at https://yash-notes-beta.vercel.app; nobody is invited yet ([beta](BETA.md)) |
| [Avenure](https://github.com/YashGandhi07/AI-Driven-Personal-Management-Platform) (AI-Driven Personal Management Platform) | Not connected. It has its own server and its own optional sync | Independent |

## Running NORTHFLINT's bridge

```bash
PC_TOKEN=$(cat .tools/northflint-token) python3 bridges/northflint.py --cloud https://euvbdriwwzyowwziirxg.supabase.co/functions/v1/api --name macbook
```

Without a connection, readings wait in a file with their time and are sent later, up to 24 hours. A reading that isn't available is left out, never sent as zero.
On the Windows PC: copy the file, add `--backend PATH\TO\NORTHFLINT\backend`, and use another `--name` and its own credential (portal, Applications). Graphics card readings aren't sent, because
the collector's JSON doesn't contain them. Showing cloud data inside NORTHFLINT isn't built: it would change NORTHFLINT.

## Running IntegrityCore's check

In the IntegrityCore folder:

```bash
INTEGRITYCORE_CLOUD_TOKEN=$(cat ../personal-cloud/.tools/integrity-token) integritycore cloud https://euvbdriwwzyowwziirxg.supabase.co/functions/v1/api --publish --wait 0 --backup-hours 26
```

It also writes three new items. They are in no backup until the next one, so without `--backup-hours` it calls them missing.

Reports, old and new, are in the portal under Data. To let GitHub do it daily, set the variable `CLOUD_URL` and the secret `INTEGRITYCORE_CLOUD_TOKEN` in IntegrityCore's
repository; the commands are in its audit. PersonalCloud never calls it, and all of PersonalCloud's tests run without it.
