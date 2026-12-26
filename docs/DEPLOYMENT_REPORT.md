# Completion report

26 December 2026. Release 2026.12.26-7 at https://pcloudprod1bpxbc.northcentralus.cloudapp.azure.com. Private use only: registration is closed, and only made-up accounts have been used.

## Verified on the live server

| What | Evidence |
|---|---|
| HTTPS | Let's Encrypt certificate, HTTP redirected, TLS 1.1 refused |
| Nothing else reachable | Only 80 and 443 answer of 14 ports; database, storage and vault refuse strangers |
| Portal hidden | 404 outside the owner's network |
| Two different computers | A Mac at home and a Linux program in Illinois, through the public address: both offline edits kept, 3 MB files identical, median 0.76 s from device to device, worst 0.78 s of 10. The Linux end ran on the server's own machine (release 5). Two clients on this Mac, release 7: median 0.90 s, worst 1.11 s of 12 |
| Offline and conflicts | Five devices, 200 edits, 28 requests that never left and 16 lost replies: all devices identical, no edit lost |
| Killed client | Killed six times while writing, nothing lost |
| Account life | Second factor, used codes refused, recovery code once only, replayed session ended, export, deletion |
| Isolation | Other people's items, files and administration refused; forged tokens refused; guessing limited |
| Quiet connections | 360 of 360 waits of 3 to 15 s answered, and 449 of 449 under full load, after the repair described below |
| Load | Five minutes, 20 writing and 30 waiting: 10,113 writes, 95% under 65 ms, worst 1.3 s, none lost. Short peak: 61 to 63 writes a second with 40 writing |
| Crashes (release 4) | PostgreSQL killed, all containers killed, server reset: longest outage 45 s, none of 320 changes lost |
| Release and rollback | `azure-deploy.sh` forward and back; 18 to 20 s without service each time |
| Backups | Hourly, encrypted, off the server, no failed run. Deleting and overwriting one were refused by Azure |
| Restore | Off-server copy restored and compared daily. Full restore onto an empty database server: 13 s, identical (release 4; a second container on the same VM) |
| IntegrityCore | 9 of 9 copies correct on release 5, 27 of 27 on release 4 |
| NORTHFLINT | 22 real readings of this Mac stored |
| Outside check | Azure asks every 30 minutes. With the gateway stopped on purpose, the run failed, the alert opened, and the check succeeded again after the restart. Whether the email arrived, only the owner can see. GitHub asks every two hours; its first run passed |
| CI on GitHub | Private repository, scanned for secrets first. All five jobs pass: API, whole system, deployment script, infrastructure, dependencies. The first run failed on Linux only (cleanup of files owned by root) and was repaired |
| Cost | Spending limit on. Evening of 26 December: C$143 of C$143 left, December costs C$0.01. The figures can be a day late |

## Verified only on this Mac, with the real images

- The whole disaster: an older backup restored in place of the damaged database, and devices sending back everything that was newer.
- Automatic return from a broken release; moving to another PostgreSQL server.
- The outside check noticing a dead worker.
- Every section of the portal, with a made-up administrator who set up a second factor. The live portal has never been signed in to.
- The server's own alert emails and email codes, into a local mailbox.
- Adding a person, and replacing a lost second factor, by one-time code.

## Built, never run

- The GitHub deployment workflow. It needs an identity in Azure that GitHub may use; releases are made from this Mac with `scripts/azure-deploy.sh`.
- Managed PostgreSQL (Azure had no capacity) and the Cassandra laboratory.
- Restoring onto a new virtual machine.

## Blocked from outside

| What | Needs |
|---|---|
| Two of your own devices on different networks | You, with `scripts/two-devices.sh` |
| Real administrator | You: password and second factor |
| Proof that the alert email arrives | You: look for "PersonalCloud needs attention" in the Guelph mailbox, 26 December, about 18:18 |
| Account emails, public registration | A mail provider and a domain |
| Deployment from GitHub | Your approval of a deployment identity in Azure |
| Cost over 48 hours | Time: look on 27 and 28 December |

## Known defects and limits

- **Repaired in release 7: some quiet connections never got their answer.** Seen once as 14 of 169, then reproduced: in seven runs of 120 waits, 17 to 40 got no answer, all of them waits of 8 or 15 s and none of 3 s. The server answered on time, but its packets were never acknowledged. Keep-alives every 2 s from the second second on ended it; an interval alone did not, because the first one still came after 15 s. Which device between Azure and this Mac drops quiet connections isn't known. A change was never lost: the client asks again.
- Azure gives this subscription's costs to no program (404), so the portal can't show or limit them. The budget emails may be affected too.
- One server, up to an hour of changes at risk if it and every device are lost, no outside security review, nothing tested for longer than five minutes of load.
