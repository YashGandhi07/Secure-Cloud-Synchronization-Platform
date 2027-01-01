# 1. What PersonalCloud does

**Goal:** explain the project in one minute to somebody who doesn't program, and in five to somebody who does.

## In one sentence

PersonalCloud lets my own applications keep the same data on all of a person's devices, also after they were offline, without losing
or silently overwriting anything.

## An example

You write a note on the laptop, on a train without internet. The application saves it on the laptop at once. In the evening
the laptop finds a network and sends the note. The desktop hears "something changed" and fetches it, about half a second later.
Meanwhile you had changed another field of the same note on the desktop. Both changes survive.

Three facts are kept apart, because they aren't the same promise:

| The person sees | It means |
|---|---|
| Saved here | It survives if this program crashes |
| On the server | It survives if this device is lost |
| In a tested backup | It survives if the server is lost |

## The parts

| Part | What it is | Where |
|---|---|---|
| Client library | Saves locally, sends, receives, merges. In Python, TypeScript and Swift | inside each application |
| Database with rules | Decides who may do what, and in which order | Supabase, Canada |
| File storage | Pieces of files | Supabase |
| Portal | One page for the administrator, without anybody's content | your own computer |
| Backups | Encrypted copies, each restored and compared | GitHub and your Mac |
| Watchers | One inside, one outside | database and GitHub |

NORTHFLINT sends readings of computers to it. IntegrityCore checks from outside that it returns what was stored. [Avenure](https://github.com/YashGandhi07/AI-Driven-Personal-Management-Platform)
is not connected: it has its own server, and its sync is optional.

## Why build it, when iCloud exists?

Honestly: for daily life iCloud is better. The reasons here were one backend for several own applications on any platform, control
over the rules, zero cost, and learning how such a thing works. In an interview, say the last one aloud. It is a good reason.

## Exercise

Make an account (`scripts/dev.sh account ana`), start the example (`node examples/notes/serve.mjs`) and open it twice, the second time with
`?device=2`. Sign in in both. Switch one to offline (the browser's developer tools, Network, Offline), change the same note in both, and go online again. Predict first what you will see.

## Questions

1. What is the difference between "on the server" and "in a backup"?
2. What can a person do while the server is down?
3. An interviewer asks: "So it's Dropbox?" Your answer?

<details><summary>Answers</summary>

1. The server is one place. A mistake in it, or its loss, destroys what is there. A backup is a second place, and only counts once it has been restored successfully.
2. Everything, on their own device. Only the exchange with other devices waits.
3. Dropbox moves whole files and keeps two copies on a conflict. This moves small records, understands their fields, and can merge. Files are a second feature.
</details>
