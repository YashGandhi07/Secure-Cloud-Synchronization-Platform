# Operations and recovery

Locally: `scripts/dev.sh compose ...` and `scripts/dev.sh manage ...`. On the server there is no SSH; a script goes in through Azure:

```bash
export PATH="$PWD/.tools/az/bin:$PATH"                          # after: az login
echo 'dc ps; free -m' | scripts/vm.sh                           # dc is docker compose for the running release
scripts/account-code.sh you@example.org                         # set or reset the administrator's password
scripts/account-code.sh you@example.org lost-second-factor      # the same, and turn the second factor off
scripts/account-code.sh friend@example.org person               # an ordinary account, while registration is closed
echo 'dc exec -T worker python -m app.backup drill platform' | scripts/vm.sh
```

Azure can run such a script again if the server restarts while it runs. Don't send one that mustn't happen twice.

To release, set `GROUP`, `VM` and `RELEASES` from `terraform output`, then `scripts/azure-deploy.sh deploy VERSION`. If your home address changes, the portal answers 404: put the new one in `ADMIN_CIDRS` in `/etc/personal-cloud/settings` on the server and in `infra/environments/prod.tfvars`, apply, and run `pcloud-deploy start` on the server.

| Situation | What to do | Tried on Azure |
|---|---|---|
| PostgreSQL dies | Nothing: it restarts and replays its log. Clients retry | Yes; two requests failed |
| All containers die | Nothing | Yes, 3 s |
| Server resets | Nothing | Yes, 45 s |
| Bad release | Automatic. By hand: `scripts/azure-deploy.sh rollback`. **Migrations aren't undone** | By hand: yes, 18 s away. Automatic: locally |
| Data damaged, server fine | Fetch a backup, restore it under a new name, compare, then rename the databases with the API stopped. Devices send what is missing | Restore yes; the swap locally, by `scripts/e2e.sh` |
| Server lost | See below | Restore yes, new VM no |
| Lost second factor | A recovery code, or `scripts/account-code.sh EMAIL lost-second-factor` | Recovery code yes; the script's command locally |
| Leaked platform secrets | Raising `secrets_version` makes new ones, **including the data and backup keys**: old files and backups then can't be read. Copy the old secret first. Re-encryption isn't built | No |

## Server lost

At most an hour of changes is missing on the server. Devices notice that it came back from a backup and send what it lost, once people have signed in again. Only changes whose every device is also gone are lost.

1. `terraform apply` makes a new server; deploy the last release. It creates empty databases.
2. On it: `dc stop api worker`, then rename the empty one: `alter database platform rename to platform_empty`.
3. In the worker's image: `python -m app.backup fetch NAME`, then `python -m app.backup restore FILE platform`, which also tells devices to compare. Names are in the `backups` container.
4. `pcloud-deploy start`, which also sets the roles' permissions again. Run IntegrityCore.

**Keep a copy of the secret `platform-env` away from Azure**, for example in a password manager. Without `BACKUP_KEY` and `DATA_KEY`, backups and files can't be read. You must do this yourself; no copy exists yet.

## Backups and monitoring

Every hour each database is dumped, encrypted and copied to storage that refuses changes for 14 days; copies are deleted after 30. Once a day the stored copy is downloaded, restored and compared table by table. 24 stay on the server.

Recorded every 15 to 60 seconds: processor, time withheld by Azure, memory, swap, disk, network, connections, database size, answer time, longest transaction, blocked sessions. An incident opens on: two failed checks, an unreachable database, a failed or overdue backup, disk over 85%, short memory, five busy minutes, a slow or stuck database, many connections, unusual sign-in failures, a replayed session, repeated errors, or cost. They appear in the portal; email needs a provider.

## The check from outside

The worker raises all alerts, so nothing on the server can report that the server, or the worker, is dead. `GET /v1/uptime` answers 503 when monitoring has been silent for five minutes or a critical incident is open. It says yes or no only, and ignores security incidents, because a stranger can cause those on purpose.

| Way | State |
|---|---|
| `python3 scripts/uptime.py https://SERVER` by hand; also checks the certificate | Works |
| `infra/uptime.tf`: Azure asks every 30 minutes and emails the alert address when it fails. Within the free amounts by Microsoft's price list. On with `uptime_monitor = true` | Running. Tested by stopping the gateway: the alert opened |
| `.github/workflows/uptime.yml`: GitHub asks every two hours; a failed run emails you. Independent of Azure. On while the repository variable `CLOUD_URL` is set | Running; first run passed |

Expect up to about 40 minutes until an email. When the student credit ends, the Azure check stops together with the server.

## Two real devices

Run `scripts/two-devices.sh`. It makes a throwaway account and the folder `device-test` on your desktop, and takes the part of the first device. Copy the folder to the second computer (Windows, Mac or Linux with Python 3.10 or newer; best on another network, such as a phone's hotspot) and run `python device-test.py` in it. Both end in PASS or FAIL, and the account is removed.

## The recovery secret

Without the secret `platform-env` no backup can be read, and it lives in Azure together with them. `scripts/recovery-secret.sh save` keeps a copy in this Mac's keychain and `check` compares it with Azure. `copy` puts it on the clipboard for your password manager; `verify` then checks what you stored there. Repeat after any change of keys.

## Moving to managed PostgreSQL

Rehearsed by `scripts/test-deploy.sh` with a second server whose administrator isn't a superuser, as at Azure. Not yet done at Azure itself. Allow about 15 minutes of downtime; devices keep working offline.

1. Set `managed_database = true` in `prod.tfvars`. Check the plan (server, DNS zone, link; nothing destroyed), its cost, then apply. If Azure answers `RegionalAllocationFailed`, there is still no capacity. The password is read from Key Vault, so no key changes.
2. `dc exec -T worker python -m app.backup drill platform`, then `dc stop api worker`.
3. Run `python -m app.move HOST` in the platform image, attached to both container networks, with `PLATFORM_OWNER_URL`, `PLATFORM_ROLE_PASSWORDS` and `MOVE_OPTIONS='?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt'`. It copies every database, compares every row and only reads the old one.
4. `pcloud-deploy compose down`, which keeps the old data. In the settings: `DB_HOST=HOST` and the same string as `DB_OPTIONS`, in single quotes. `pcloud-deploy start`.
5. Run a drill and IntegrityCore. To go back before new changes arrive: `compose down`, `DB_HOST=db`, start.
6. After a week, remove the volume `personal-cloud_pgdata`.
