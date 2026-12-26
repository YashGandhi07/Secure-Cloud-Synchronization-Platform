# Completion report

26 December 2026. Release 2026.12.26-5 at https://pcloudprod1bpxbc.northcentralus.cloudapp.azure.com. Private use only: registration is closed, and only made-up accounts have been used.

## Verified on the live server

| What | Evidence |
|---|---|
| HTTPS | Let's Encrypt certificate, HTTP redirected, TLS 1.1 refused |
| Nothing else reachable | Only 80 and 443 answer of 14 ports; database, storage and vault refuse strangers |
| Portal hidden | 404 outside the owner's network |
| Two different computers | A Mac at home and a Linux program in Illinois, through the public address: both offline edits kept, 3 MB files identical, median 0.76 s from device to device, worst 0.78 s of 10. The Linux end ran on the server's own machine |
| Offline and conflicts | Five devices, 200 edits, 28 requests that never left and 16 lost replies: all devices identical, no edit lost |
| Killed client | Killed six times while writing, nothing lost |
| Account life | Second factor, used codes refused, recovery code once only, replayed session ended, export, deletion |
| Isolation | Other people's items, files and administration refused; forged tokens refused; guessing limited |
| Load | Five minutes, 20 writing and 30 waiting: 10,113 writes, 95% under 65 ms, worst 1.3 s, none lost. Short peak: 59 writes a second with 40 writing |
| Crashes (release 4) | PostgreSQL killed, all containers killed, server reset: longest outage 45 s, none of 320 changes lost |
| Release and rollback | `azure-deploy.sh` forward and back; 18 to 20 s without service each time |
| Backups | Hourly, encrypted, off the server, no failed run. Deleting and overwriting one were refused by Azure |
| Restore | Off-server copy restored and compared daily. Full restore onto an empty database server: 13 s, identical (release 4; a second container on the same VM) |
| IntegrityCore | 9 of 9 copies correct on release 5, 27 of 27 on release 4 |
| NORTHFLINT | 22 real readings of this Mac stored |
| Cost | Spending limit on. C$143 of C$143 left, December $0.00, six hours after creation; the figures can be a day late |

## Verified only on this Mac, with the real images

- The whole disaster: an older backup restored in place of the damaged database, and devices sending back everything that was newer.
- Automatic return from a broken release; moving to another PostgreSQL server.
- The outside check noticing a dead worker and a dead gateway.
- Every section of the portal, with a made-up administrator who set up a second factor. The live portal has never been signed in to.
- Email alerts and email codes, into a local mailbox.
- Adding a person, and replacing a lost second factor, by one-time code.

## Built, never run

- The GitHub workflows (no repository; a linter finds no errors) and the outside check in Azure (plan only).
- Managed PostgreSQL (Azure had no capacity) and the Cassandra laboratory.
- Restoring onto a new virtual machine.

## Blocked from outside

| What | Needs |
|---|---|
| Two of your own devices on different networks | You, with `scripts/device-test.py` |
| Real administrator | You: password and second factor |
| Alerts by email | Your approval of the outside check |
| Account emails, public registration | A mail provider and a domain |
| CI/CD | Your approval of a GitHub repository |
| Cost over 48 hours | Time: look on 27 and 28 December |

## Known defects and limits

- In one load test 14 of 169 waiting requests got no answer. The server logged no fault, and 1,216 later ones were all answered. Cause unknown; clients retry.
- Azure gives this subscription's costs to no program (404), so the portal can't show or limit them. The budget emails may be affected too.
- One server, up to an hour of changes at risk if it and every device are lost, no outside security review, nothing tested for longer than five minutes of load.
