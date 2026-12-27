# 3. Cloud basics

**Goal:** know what "the cloud" is made of, and who is responsible for what.

## Someone else's computer, in layers

| You rent | You take care of | Example |
|---|---|---|
| A machine (IaaS) | System, updates, database, backups, firewall | PersonalCloud's first version: a virtual machine on Azure |
| A platform (PaaS, BaaS) | Data model, rules, backups where the plan has none | Now: Supabase |
| A finished program (SaaS) | Your settings | GitHub |

Moving from the first to the second row removed a lot: no system updates, no gateway, no certificates, no worker process. The price
is less control. We can't read the processor's load, can't add an extension the provider doesn't offer, and must accept its limits.

**What never moves to the provider:** who may read what, whether the data model is right, and whether you can restore.

## Words you need

- **Region:** where the machines are. Ours is Canada. One region means: if it fails, we wait.
- **Scaling up / out:** a bigger machine / more machines. Programs without memory of their own scale out easily; databases don't.
- **Serverless / Edge Functions:** a program that starts when a request arrives. No cost while idle. The first request after a pause
  is slower ("cold start").
- **Object storage:** files under a name, over HTTP. Cheap, no folders, no changing in the middle.
- **Quota:** the limit of a plan. **Free means limited**: 500 MB of database, 1 GB of files, 5 GB of traffic a month, and a pause after a
  week without use. See [FREE_PLAN.md](../FREE_PLAN.md).
- **Infrastructure as code:** machines described in files, so they can be made again. Then: OpenTofu. Now: `supabase/config.jsonc` and
  the migrations.

## The decision

| Choice | For | Against | |
|---|---|---|---|
| Azure machine | Full control, everything already built | About US$4 a month beyond the free parts; ends with the credit | left |
| Supabase Free | $0, PostgreSQL, sign-in, storage, live channel | Limits, one region, no backups | **chosen** |
| Firebase Free | $0, very good clients | Its own database without SQL; hard to leave | |
| A computer at home | $0, full control | Reachable from the internet, power cuts, updates by hand | |

The strongest argument for Supabase was that it's PostgreSQL. All rules are SQL. If Supabase ends its free plan, the same
migrations run on any PostgreSQL, though sign-in and storage would need a replacement.

## Exercise

Look at `supabase/config.jsonc`. For each setting ask: what would happen with the opposite value? Start with `enable_signup`.

## Questions

1. Who is responsible if a person can read another's notes on Supabase?
2. Why is "pauses after a week" a problem, and what prevents it here?
3. What does "vendor lock-in" mean for this project?

<details><summary>Answers</summary>

1. We are. The provider keeps the platform safe; the rules are ours. ("Shared responsibility.")
2. The first person after the pause finds a dead service. The check from GitHub every two hours counts as use.
3. The rules are plain PostgreSQL and move. Sign-in, storage and the live channel are Supabase's and would have to be replaced, inside three client libraries and three functions.
</details>
