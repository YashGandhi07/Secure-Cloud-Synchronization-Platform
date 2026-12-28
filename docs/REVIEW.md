# For a reviewer

Everything needed to judge this project without asking its author. No keys or personal data are in the repository; the whole history was scanned with gitleaks.

| | |
|---|---|
| Repository | `https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform` (private: ask the owner for read access, or for an archive made with `git archive`) |
| Version | the tag `v1.0.0`; the [beta](BETA.md) came after it |
| CI | [Actions](https://github.com/YashGandhi07/Secure-Cloud-Synchronization-Platform/actions/workflows/ci.yml): lint, all tests on a complete local Supabase, 1,000 new random histories, dependency and secret scan |
| Live | `https://euvbdriwwzyowwziirxg.supabase.co/functions/v1/api/v1/uptime` answers without an account. Registration is closed |
| How it was made | with an AI assistant, from the owner's requirements |

## Read in this order

1. [Architecture](ARCHITECTURE.md) with diagrams, [synchronisation](SYNCHRONIZATION.md), [database](DATABASE.md)
2. The code that matters most: `supabase/migrations/20261226000002_functions.sql` (`sync_push`, `sync_pull`), `clients/python/personal_cloud.py` (`_pull`, `_settle`, `merge`), `backup/cloud_backup.py`
3. [Threat model](THREAT_MODEL.md), [known limitations](KNOWN_LIMITATIONS.md), [audit](FINAL_ENGINEERING_AUDIT.md)

## Try it

Docker, Node 22 and Python 3.13 or newer; nothing here touches the live project.

| Command | Expect | About |
|---|---|---|
| `scripts/dev.sh test` | 139 passed; without Swift one is skipped | 2 min, longer at first |
| `.venv/bin/python tests/scenarios.py --count 1000` | `failed: 0` | 20 s to 90 s |
| `.venv/bin/python scripts/mutants.py` | `55 of 55 caught`: each rule is broken on purpose, and a test must notice | several minutes |
| `.venv/bin/python scripts/load.py --local --seconds 60` | `acknowledged changes lost: 0` | 1 min |
| `scripts/recovery-exercise.py FOLDER` | `different: none`. **Erases the local Supabase.** Needs an archive and its key, which only the owner has | 10 s |

## Where to look hardest

- `_settle` in three languages: what a device does when its version meets the server's. Two defects were found there on the last day, by letting the random histories contain files.
- The isolation of people rests on `security definer` functions checking `cloud.person()`; the policies are a second layer.
- Backups are tested on a GitHub machine, where they exist unencrypted for about a minute.
- The portal's page has no automatic tests.
