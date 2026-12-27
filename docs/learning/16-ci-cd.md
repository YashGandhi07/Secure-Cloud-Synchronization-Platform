# 16. From a change to the running system

**Goal:** describe what happens between "I changed a line" and "it's live", and what can go wrong.

```mermaid
flowchart LR
  B[Branch] --> P[Pull request]
  P --> C{CI: tests, 1,000 new histories,<br/>types, known holes}
  C -- red --> B
  C -- green --> M[Merge into main]
  M --> D[scripts/deploy.sh]
  D --> D1[1 migrations] --> D2[2 settings] --> D3[3 functions] --> D4[4 health check]
  D4 --> L[tests/live]
```

**CI** (continuous integration): each change is tested by a machine that isn't yours. "Works on my computer" isn't an answer any more; twice
something passed on the Mac and failed on Linux.

**CD** (delivery or deployment): the way to the live system is a script, the same each time. Here it's started by hand, from the Mac.
GitHub could do it, but would need the key to everything. For one developer the hand is safer.

## Database first

The new database meets the old functions for a few seconds, or for hours if step 3 fails. So a migration must work with the old
functions: **expand, then contract.** Renaming a column takes three releases: add the new one; use it; remove the old one.

## Migrations

Numbered files, each run once, in order, each in one transaction. If one fails, nothing of it stays. This is tested by letting one
fail and by killing the connection in the middle. Never edit one that has run: other databases already have the old text.

Rolling back code means checking out the earlier commit. A database isn't rolled back that way, since new data has come in. You write a
new migration that goes forward to the state you want.

## The pipeline is a target, too

- Actions are named by commit hash. A tag can be moved to something else.
- Each workflow gets the smallest rights (`permissions: contents: read`).
- Secrets only where needed. The backup job has a login that can only read.
- A weekly run finds new holes in old dependencies, without any commit.

## Costs

Private repositories get 2,000 free minutes a month. A Mac minute counts tenfold, so the Swift tests run only when Swift files change.

## Git, honestly

Small commits that say *why*. One topic per pull request. History shows when something was really done; dates aren't changed.
Rewriting published history needs agreement, since others may have built on it.

## Exercise

1. Open the last run of "CI" on GitHub. Which job takes longest, and which step in it?
2. Write a migration that adds a column `color` to `cloud.apps`, run `scripts/dev.sh up`, then the tests. Which one complains, and why? Remove it again.

## Questions

1. Why must the database be updated before the functions, and what does that ask of migrations?
2. What is the danger in `uses: someone/action@v3`?
3. A migration deleted a column by mistake. What now?

<details><summary>Answers</summary>

1. New functions need the new columns. In between, old functions run on the new database, so nothing they use may disappear.
2. Whoever controls that repository can move the tag, and their code runs with your secrets.
3. Stop deploying. The data is in the last backup: restore it locally, take the column from there, bring it back with a migration. Devices also still have their own data.

Exercise 2: perhaps none. An extra column with a default is an "expand" step; that is the point.
</details>
