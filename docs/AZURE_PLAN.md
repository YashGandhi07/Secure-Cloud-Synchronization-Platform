# Azure: what exists and what it costs

Approved by the owner and created on 26 December 2026. All in `rg-pcloud-prod`, Illinois. Azure itself added a free `NetworkWatcher`.

## Read from the subscription on 26 December 2026

| Item | Result |
|---|---|
| Offer | Azure for Students (`AzureForStudents_2018-01-01`), enabled |
| Spending limit | **On** |
| Credit | US$100 until 26 December 2027, as the owner read it in the portal; not readable by command |
| Role, existing resources | Owner; none |
| Allowed regions | denmarkeast, germanywestcentral, northcentralus, westus2, westus3. **None in Canada** |
| VM and database sizes | B2ats v2 and PostgreSQL B1ms are both offered in northcentralus and denmarkeast only. In northcentralus Azure then refused B1ms six times for lack of capacity |
| Cost Management | Answers "not found" for this subscription. Budget emails and the portal's cost page may not work |
| Core quota, free-service meters | Not confirmed |

Six resource providers must be registered first, which is free. Azure requires multi-factor sign-in for changes.

## Cost

Microsoft's public prices in US dollars, 730 hours a month. The owner's portal lists the free amounts under "Free services": 750 hours of B2ats v2, two 64 GB P6 disks, 5 GB of blob storage and 10,000 Key Vault operations a month, for 12 months.

| Resource | List price a month | With the free amounts |
|---|---:|---:|
| VM B2ats v2 | 6.86 | 0 |
| 64 GB P6 disk | 10.21 | 0 |
| Fixed public address | 3.65 | 3.65 |
| Storage and Key Vault (my estimate) | about 0.20 | about 0.20 |
| **Total** | **about 21** | **about 4** |

At list price that is about US$0.70 a day, so 48 hours can use at most about US$1.40 and 14 days about US$10. The credit would last about 4.7 months. With the free amounts it is about US$0.13 a day. Keeping backups for 14 to 30 days costs cents.

**Measured:** on the evening of 26 December the portal showed C$143 of C$143 and December costs of C$0.01. That proves little: the figures can be a day late.

**Check on 27 and 28 December**, at portal.azure.com, Education, Overview (it shows Canadian dollars): about C$0.20 a day is as expected. Above C$0.50 a day, the free amounts aren't being applied. Then stop, and consider a smaller disk or switching the server off when unused.

## The outside check

Created on 26 December 2026 with the owner's approval. `uptime_monitor = true` adds a Logic App, its schedule and request, an alert rule and an email address, and registers `Microsoft.Logic` and `Microsoft.Insights`. Every half hour makes 2,976 actions in a 31-day month. By Microsoft's price list the first 4,000 actions and 10 alert rules a month cost nothing. Expected: $0. GitHub's own check every two hours uses about 370 of the 2,000 free minutes a month of a private repository.

## Guards

Only free-allowance VM sizes are accepted by the code and by an Azure policy. Budget emails go out at 50% and 80% of the limit and when the forecast reaches 100%, and the portal raises its own alerts. Budgets warn; only the spending limit stops.

## Removing everything

`terraform destroy`, after removing the immutability policy or waiting 14 days. The vault's name stays reserved for 7 days. Copy the secret first if any backup is to be kept.
