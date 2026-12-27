# PersonalCloud

A small cloud for my own applications: accounts, offline-first synchronisation with consent, files, configuration, monitoring, tested backups and one management portal. It runs on Supabase's Free plan and costs nothing.

An application saves locally first and works offline. Its changes reach the person's other devices about half a second after the server has them. If two devices change the same thing, both changes are kept where possible, and none is lost silently.

**Status, 27 December 2026:** live, private, no users. Registration is closed; a [private beta](docs/BETA.md) by invitation is prepared and not open. Nobody outside has reviewed it. What is verified and what isn't: [the audit](docs/FINAL_ENGINEERING_AUDIT.md).

```bash
scripts/dev.sh up              # a complete Supabase on this computer (needs Docker, Node 24, Python 3.12+)
scripts/dev.sh test            # 138 tests against it
scripts/dev.sh account ana     # a made-up account to try things with; "account boss admin" for the portal
node examples/notes/serve.mjs  # an example application; open it twice, the second time with ?device=2
scripts/dev.sh portal          # the management portal: http://127.0.0.1:8099
scripts/dev.sh down
```

| Further check | What it does |
|---|---|
| `python tests/scenarios.py` | 10,000 random histories of several devices: lost, repeated and late requests, crashes at bad moments. Repeatable by number |
| `python scripts/mutants.py` | Breaks 55 rules one at a time; the tests must notice each |
| `python -m pytest tests/live` | The live project over the internet, with throwaway accounts |
| `python scripts/load.py` | 100 devices at once; counts lost changes |
| `scripts/two-devices.sh` | Two real devices, one account: PASS or FAIL |

## Documents

| To | Read |
|---|---|
| Learn it from the beginning | [18 lessons](docs/learning/README.md) |
| Use it in an application | [Developer guide](docs/DEVELOPER_GUIDE.md), [API](docs/API.md), [connected applications](docs/INTEGRATIONS.md) |
| Understand it | [Specification](docs/TECHNICAL_SPECIFICATION.md), [architecture](docs/ARCHITECTURE.md), [database](docs/DATABASE.md), [synchronisation](docs/SYNCHRONIZATION.md) |
| Judge it | [Security](docs/SECURITY.md), [threat model](docs/THREAT_MODEL.md), [review checklist](docs/SECURITY_CHECKLIST.md), [benchmarks](docs/BENCHMARKS.md), [limitations](docs/KNOWN_LIMITATIONS.md) |
| Run it | [Private beta](docs/BETA.md), [operations](docs/OPERATIONS.md), [recovery](docs/DISASTER_RECOVERY.md), [deployment report](docs/DEPLOYMENT_REPORT.md), [Free plan](docs/FREE_PLAN.md) |
| Continue it | [Handoff](docs/PROJECT_HANDOFF.md) |

Clients: [Python](clients/python), [TypeScript](clients/typescript), [Swift](clients/swift). Problems: [how to report them](CONTRIBUTING.md).

The [earlier Azure version](docs/history/README.md) was retired on 27 December 2026; its code is under the tag `azure-final`.
