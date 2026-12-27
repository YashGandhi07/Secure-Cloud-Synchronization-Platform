# 11. Security

**Goal:** think like an attacker, in order, and know which wall stops what.

## Method

1. What is worth something? People's data, sessions, keys, backups.
2. Where does trust change? Each arrow in the drawing of the [threat model](../THREAT_MODEL.md).
3. At each border, six questions (STRIDE): can somebody **s**poof an identity, **t**amper with data, **r**epudiate an action, get **i**nformation,
   **d**eny service, **e**levate their rights?
4. For each yes: prevent it, notice it, or accept it *in writing*.

## Walls behind each other

Example: Bob wants Ana's note.

| Wall | Bob tries | Result |
|---|---|---|
| 1. No parameter for the person | sends `user_id` of Ana | there is none |
| 2. The function filters by person | asks for the id of Ana's note | "not found" |
| 3. Row-level security | finds a bug in the function | the database returns no rows |
| 4. Schema isn't served | asks for the table directly | 404 |
| 5. Storage policy | guesses the file's address | refused |

"Defence in depth" means that one mistake isn't enough. Tests check wall 3 *without* wall 2, otherwise nobody would notice if it were gone.

"Not found" rather than "forbidden": the second would confirm that the note exists.

## Classic attacks

- **SQL injection.** `"… where name = '" + name + "'"` with the name `' or true --`. Remedy: parameters; the value never becomes part of
  the command.
- **XSS.** A device named `<img src=x onerror=…>` appears in the portal and runs there with the administrator's rights. Remedies: insert
  as text, plus a content policy that forbids inline scripts.
- **CSRF.** Another page makes your browser send a request with your cookie. We use no cookies; a token in a header isn't sent by itself.
- **Trying passwords.** Rate limits, slow hashes, second factor.
- **Stolen secrets in repositories.** Every commit was scanned. A secret that was ever pushed counts as stolen: replacing it is the
  remedy, deleting the commit isn't.
- **Supply chain.** Someone else's package does harm. Few dependencies (the Python client has none), exact versions, a weekly check
  against known holes, GitHub Actions named by commit and not by tag.

## Least privilege

Each credential does one thing. GitHub's database login for backups can only read. A machine's credential can send readings for its application and
nothing else. If one leaks, count what it opens: that is its "blast radius".

## Encryption, exactly

| | Protects from | Doesn't protect from |
|---|---|---|
| In transit (TLS) | People on the network | The server |
| At rest (the provider's disks) | A stolen disk | Whoever may query the database |
| Backups (AES-256-GCM, our key) | GitHub, a thief with the archive | Whoever has the key |
| End to end | The provider and me | Losing the key |

The fourth isn't there. The server supports it, but no client does. Say this in an interview before you are asked.

**GCM** encrypts *and* notices changes. Its rule: never use the same nonce twice with a key. Look in `encrypt` (`backup/cloud_backup.py`) for how that is avoided.

## What security is not

A list of green tests. 42 rules were broken on purpose, and tests noticed all of them; still, nobody from outside has looked. "Not
independently reviewed" is in the documents because it's true.

## Exercise

Do the first ten points of the [checklist](../SECURITY_CHECKLIST.md). Then remove one of the walls (`alter policy own on cloud.sync_items using (true)`)
in the local database and find out which test complains.

## Questions

1. Why is hiding the portal not enough, and why is it still good?
2. The publishable key leaks. The secret key leaks. What do you do?
3. An archive is in the wrong hands. What do they have?

<details><summary>Answers</summary>

1. Secrecy of a place isn't protection; it needs sign-in with a second factor. But what can't be reached also can't be attacked with a hole nobody knows yet.
2. Nothing; it's public. Replace at once, deploy the functions again, read the logs, consider what could have been read.
3. Bytes, as long as they don't have the key. That is why the two are never kept together.
</details>
