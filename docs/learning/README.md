# PersonalCloud from A to Z

Eighteen lessons, from "what is a server?" to a system design interview. They explain this system, with its real code and its real
mistakes. An hour each, exercises included.

| Beginner | Intermediate | Advanced |
|---|---|---|
| [1 What it does](01-what-personalcloud-does.md) | [5 Supabase](05-supabase-architecture.md) | [9 Sync algorithms](09-sync-algorithms.md) |
| [2 The original problem](02-the-original-problem.md) | [6 Who are you, what may you do?](06-authentication-and-authorization.md) | [10 Conflicts](10-conflict-resolution.md) |
| [3 Cloud basics](03-cloud-fundamentals.md) | [7 APIs and networks](07-apis-and-networking.md) | [12 Data integrity](12-data-integrity.md) |
| [4 PostgreSQL](04-postgresql-internals.md) | [8 Distributed systems](08-distributed-systems.md) | [13 Backup and recovery](13-backup-and-recovery.md) |
| | [11 Security](11-security.md) | [14 Performance](14-performance.md) |
| | [15 Testing](15-testing.md) | [17 The source, file by file](17-source-walkthrough.md) |
| | [16 CI/CD](16-ci-cd.md) | [18 System design interview](18-system-design-interview.md) |

**How to use them.** Read, then answer the questions aloud before you open the answers. Do the exercise: what you have broken and
repaired yourself, you can explain. For the exercises you need the local system: `scripts/dev.sh up`. They change your copy only;
`git checkout .` brings everything back.

**Exercises that change a rule in the database:** edit the file in `supabase/migrations/`, run `scripts/supabase.sh db reset`, then
the test. Afterwards `git checkout supabase` and reset again. Never edit a migration for real once it has been deployed.
