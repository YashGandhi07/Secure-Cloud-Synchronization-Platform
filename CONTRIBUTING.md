# Reporting a problem

Open an issue with the form "Problem". The most useful thing is a way to repeat it:

- a random history: the number printed by `tests/scenarios.py`, and the commit
- or the steps, what you expected and what happened
- `scripts/dev.sh test` output, if you ran it

**Security problems:** don't open an issue. Write to the owner privately through GitHub (Security, Report a vulnerability). Never include real data, passwords or keys.

Changes: one topic per pull request, with a test. CI must be green. See [the developer guide](docs/DEVELOPER_GUIDE.md).
