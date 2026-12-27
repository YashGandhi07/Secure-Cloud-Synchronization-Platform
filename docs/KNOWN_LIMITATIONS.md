# Known limitations

| Limitation | Why | Effect |
|---|---|---|
| No client encrypts by itself | The server supports such applications and refuses readable data for them, but handling keys across devices isn't written | Supabase can read the data |
| Registration is closed; no email verification for the public | Needs an email service and a domain. Supabase's own sender reaches only members of the project | People join with a code from the administrator, who also resets passwords |
| All applications of a person share one token | One Supabase project, one sign-in | Connect only applications you trust |
| Portal only on the owner's computer | Supabase serves no HTML on this plan | Free and unreachable for others, but not from a phone |
| 12 hours of changes, sometimes many more, can be missing on the server after a total loss | A backup every 12 hours, started by GitHub's schedule, which leaves out most turns, or by the timer on the Mac, which needs the Mac awake | Devices bring them back |
| No push while an application is closed | Paid Apple account | It catches up when opened |
| Text changed on two devices: one version wins, unless the application says otherwise | Fields are merged, not letters | The other version stays in the history |
| After sync was switched off and on, an old file on one device can win over a newer one from another | The server's copy and its version numbers were erased, so nothing says which is newer | The other one stays in the history |
| 2,000 items per person and application | A small database shared by all | |
| Deleting is final after 90 days | Retention | |
| One region, one administrator, no outside review | Budget | See [the threat model](THREAT_MODEL.md) |
| Processor and memory of the hosted database can't be read | Not on this plan | The portal shows answer times instead |
| Traffic, live messages and live connections aren't in the portal | Only in Supabase's dashboard | |
| Never tested: 72 hours of load, more than 100 devices at once, a new hosted project after a loss | Time and limits | See [the audit](FINAL_ENGINEERING_AUDIT.md) |
