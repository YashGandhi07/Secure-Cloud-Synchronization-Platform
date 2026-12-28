# Threat model

26 December 2026. Written by the project itself. **No outside security review or penetration test has been done.** Method: STRIDE for each trust boundary.

## What is worth protecting

| Asset | Worst case |
|---|---|
| People's synchronised data and files | Read by others, changed, or lost |
| Passwords, second factors, sessions | Somebody acts as this person |
| Supabase account and secret key | Everything above, for everybody |
| Backup key and archives | All data, offline |
| Machine credentials | False readings or reports; asking for checks |
| Availability | Applications go on offline; nothing new is exchanged |

## Boundaries

```mermaid
flowchart LR
  subgraph Untrusted
    X[Internet]
  end
  subgraph Person's device
    C[Application and client]
  end
  subgraph Supabase
    G[Gateway] --> F[Functions in public]
    G --> E[Edge Functions, secret key]
    F --> D[(schema cloud, row-level security)]
    E --> D
    E --> S[(Storage)]
  end
  subgraph Owner
    P[Portal on own computer]
    H[GitHub: backup key, read-only database login]
    K[Mac: keychain, archives]
  end
  X -->|1| G
  C -->|2 token| G
  P -->|3 administrator, second factor| G
  H -->|4 credential| E
  H -->|4 read-only| D
```

## Attacks

| # | Attack | Control | Left |
|---|---|---|---|
| 1 | **Spoofing.** Guessing passwords | Supabase limits attempts per address; 12 characters at least | No check against leaked passwords on the Free plan |
| | Guessing recovery codes | 80 random bits, ten attempts in 15 minutes | |
| | Guessing an invitation or password code | 80 random bits, one use, 7 days or 1 day, 20 attempts an hour per address | The address comes from Cloudflare's header; that a forged one changes nothing is tested on the live project after deployment |
| | A stranger uses a tester's invitation first | Hand it over privately; the tester then notices that it is used up, and the account can be deleted | The code isn't bound to an address |
| | Somebody pretends to be a tester who forgot the password | The portal asks whether you made sure; every device is signed out; a second factor stays | The administrator can be fooled: call back |
| | Forged or foreign token | Signature checked by Supabase; the session is looked up for every call | |
| | Stolen token | 15 minutes; ends at once when the device is signed out. A refresh token used twice ends the session | Malware on a device can do what the person can |
| 2 | **Tampering.** Writing over somebody's change | Versions; person from the token, never from the request | |
| | SQL injection | Parameters only; the two places that build SQL quote names, and take them from the catalogue | |
| | File with false contents | The server computes the hash. Files are never run or shown by the server | No virus scan: contents are private to one person |
| | Changing an archive | AES-256-GCM per piece with position and length; restore compares hashes | |
| 3 | **Repudiation.** An administrator denies an action | `audit_log`, with reason | The owner of the database could change it |
| 4 | **Information disclosure.** One person reading another | Functions filter; row-level security below; live channels private; storage policy | |
| | One application reading another's data | Each call names one application | All applications of a person share one token. Connect only those you trust |
| | Administrator reading content | The portal's function returns totals and shortened addresses only | Whoever owns the Supabase project can read the tables |
| | Script in the portal | Text is inserted as text, a strict content policy, tokens in memory only, no public address | |
| | Secret in the repository | Every commit since the start was scanned; keys are in Vault, GitHub secrets and the keychain | |
| | Error messages | Never quote what was sent | |
| 5 | **Denial of service.** Many requests | Limits per person and credential; body size; at most 200 rows per answer | An attacker with many addresses can use up the month's allowance of the Free plan. Then the service stops; it doesn't cost |
| | Filling the storage | Per person and in total | |
| 6 | **Elevation of privilege.** Becoming administrator | A row only the owner can add; second factor within 12 hours | |
| | Calling an internal function | Rights removed from everybody, then given one by one; a test compares the list | |
| | Leaked machine credential | Only its hash is stored; one scope; can be revoked; can't read people's data | The one for backups can read stored files |

## Accepted risks

1. Supabase can read the data. Only encryption on the device would change that, and no client does it yet.
2. One person holds the Supabase account, GitHub and the Mac. Two-factor sign-in on the first two is the strongest protection there is.
3. Backups can be deleted by whoever owns those accounts.
4. Erased content remains in encrypted archives for 7 days at GitHub, and on the Mac until deleted.

## What Supabase's own check says

`scripts/supabase.sh db advisors --remote --type security`, 28 December 2026: no errors, 15 warnings.

| Warning | Times | Answer |
|---|---|---|
| Signed-in people can call functions with higher rights | 11 | Intended: these functions *are* the interface, and each checks who is calling first. A test holds the list |
| The same without signing in | 1 | Intended: `app_config` tells an application its public settings |
| Passwords aren't checked against lists of leaked ones | 1 | Not on the Free plan (risk 1) |
| `cloud.refuse` has no fixed search path | 1 | It has no higher rights and only raises an error |
| `pg_net` is in the schema `public` | 1 | Where Supabase installs it. Left, since moving it means installing it again under the minute job |

Not in that list: until 28 December 2026 the hosted database also accepted connections without encryption. It now refuses them (`scripts/supabase.sh ssl-enforcement get --remote --experimental`). Tried before and after through the pooler, which is what our programs use. The direct address has only IPv6 and wasn't tried.

## Reviewing it again

Use [SECURITY_CHECKLIST.md](SECURITY_CHECKLIST.md) after every new function, table or connected application.
