# Private beta

For 5 to 10 invited adults who use the Notes application. Live since 28 December 2026, at https://yash-notes-beta.vercel.app. **Not open: no invitation exists, nobody has joined, and the portal refuses to make a code until the administrator has a second factor and has confirmed the rest below.** Numbers about use come only from the table described below; none is ever estimated or made up.

## How it works

| Part | How |
|---|---|
| Joining | The administrator makes a code in the portal (Beta, Invite somebody) and hands it over. It works once, for 7 days. Registration itself stays closed |
| Places | 10, counting open invitations. The database decides while the account is made, so two requests at once can't pass (`cloud.joined`) |
| Agreement | 18 or older, and the [privacy notice](../examples/notes/privacy.html), whose version is stored |
| Forgotten password | Portal, Accounts, Password code. Works once, for a day, and signs every device out. **Make sure who is asking**: call them |
| Feedback | In Notes; at most 10 a day each. Portal, Beta |
| Use | Four totals a day (`cloud.count_usage`): testers, testers who saved something, records, records changed. Only people who joined with a code count. A total with fewer than three people behind it is never stored |
| Leaving | "My data" in Notes: download, stop syncing, delete the account |

Decided by the owner on 27 December 2026: notes are readable on the server and the notice says so (instead of encryption on the device, where a lost passphrase loses the notes); the page is served by Vercel's free plan, an exception to "no further hosting providers". Vercel gets no notes and no secret.

## Limits per person

| What | Limit | Ten people |
|---|---|---|
| Records | 10 MB, each counted with 200 bytes extra | 100 MB |
| Earlier versions | 10 MB; the oldest go first, saving is never refused for them | 100 MB |
| Files (Notes has none) | 50 MB | 500 MB of 900 |
| Requests | 300 a minute | |

Measured on the Mac: saving takes 2 ms for a nearly empty account and 6 ms (worst 20) for one near both limits.

The free plan has 500 MB for the database. Not limited per person: function calls (500,000 a month for the whole project; a stranger can use them up, too) and traffic. An incident opens at 80% of the calls. At a limit the service stops; it never costs anything.

## Before the first invitation

The portal refuses to make one until every line under Beta, "Ready?" is true. The database checks six itself: monitoring, incidents, a restored backup, consistency, space, second factors of administrators. You confirm four:

1. `scripts/beta-check.py https://WEB-PAGE` passed. It looks from outside and changes nothing.
2. Supabase, GitHub and Vercel ask you for a second factor.
3. The backups are on a disk away from the Mac, their key in the password manager.
4. You have read the privacy notice and will keep to it.

### The owner's steps, about half an hour

1. **Portal.** `.venv/bin/python portal/serve.py`, open http://127.0.0.1:8099, sign in. It shows a key for your authenticator app, asks for one code, then shows ten recovery codes **once**: put them in your password manager. If you don't know the password, set one in Supabase's dashboard under Authentication, Users.
2. **Supabase, GitHub, Vercel.** In each account's settings, under security or authentication, switch on two-factor sign-in and keep its recovery codes in the password manager, too. If you sign in to Supabase or Vercel with GitHub, GitHub's second factor is the one that protects them; switch it on first.
3. **Key.** `scripts/recovery-secret.sh copy`, paste into a new entry of the password manager within a minute, then copy it from there and run `scripts/recovery-secret.sh verify`. Without this key no backup can be read.
4. **Disk.** `scripts/mac-backup.sh` (Docker has to run). Connect the disk, then with its name for `DISK`:

   ```bash
   rsync -a --delete ~/PersonalCloud-Backups/ /Volumes/DISK/PersonalCloud-Backups/
   diff -r ~/PersonalCloud-Backups /Volumes/DISK/PersonalCloud-Backups && echo identical
   ```

   Unplug it and keep it somewhere else. The archives are encrypted; the key must not be on the disk.
5. **Privacy notice.** Read https://yash-notes-beta.vercel.app/privacy as if you were a tester. It is a promise in your name.
6. **Confirm** the four lines in the portal under Beta. Only then "Invite somebody" works.

### Putting a change live

1. Merge, then at once `scripts/deploy.sh euvbdriwwzyowwziirxg`: the restore test on GitHub needs `main` and the live project to have the same migrations. Then `python -m pytest tests/live`. It proves among other things that a forged address gets no more attempts at codes, and so uses up those of your own network for an hour: invite people after that.
2. The page: `CLOUD_URL=https://euvbdriwwzyowwziirxg.supabase.co CLOUD_KEY=<publishable key> node examples/notes/serve.mjs build FOLDER`, then in that folder `vercel deploy --prod` (project `personal-cloud-notes`). **The address is `yash-notes-beta.vercel.app`. `personal-cloud-notes.vercel.app` belongs to a stranger**: always send the whole link, and run `scripts/beta-check.py https://yash-notes-beta.vercel.app` after each deployment; it compares the page file by file. Leave Vercel's analytics off: the notice says there is none.
3. Portal, Beta: confirm, invite one person, wait a day, then the others.

### Whom to invite, and what to write

Real people you know, 18 or older, who would use a notes application anyway. Send the code to one person, privately. For example:

> I'm testing a small notes application I built, and I'd like you to try it for a few weeks. It's free, and there is no obligation. Please read the privacy notice first: PAGE/privacy. The important part: I could technically read your notes, so write nothing sensitive.
> Open PAGE, choose the invitation code, and enter CODE. It works once, for 7 days. Tell me what annoys you with "Send feedback". You can download or delete everything yourself at any time.

Never invite made-up people to fill the places, and write "0 testers" for as long as that is true.

## What you promise, and what it takes

| The notice says | You do |
|---|---|
| Erased data leaves all backups within 90 days | `scripts/mac-backup.sh` once a month: it deletes copies older than 30 days. **Replace** what is on the disk each time, don't add to it |
| You don't read notes | Never open `sync_items` out of curiosity |
| You tell them if data is exposed | See below |
| Two weeks' warning before the end | Then delete the accounts, and wait 90 days for the backups |

## If data may be exposed

1. Stop it: suspend the account, or `scripts/credentials.py REF` for keys. Pausing the project in the dashboard stops everything.
2. Write down when and what, before logs age out (Supabase keeps a day).
3. Tell everybody affected the same day: what happened, which data, what they should do.
4. Look up whether it has to be reported (in Canada: the Office of the Privacy Commissioner). This project has had **no legal advice**.

After restoring a backup, ask the testers whether somebody had deleted their account since it was made, and delete it again: the backup can't know.

## Every week

Portal, Beta: feedback and use. Overview: space. Afterwards write down what you changed because of feedback; with ten people, their words are worth more than the numbers.

## Not done

- No email: an address isn't verified, and a reset needs you.
- The page needs a connection to open; once open, it works without.
- Nobody outside has reviewed the security or the notice.
