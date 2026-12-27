# What the Free plan can and can't do

Limits read from supabase.com/pricing on 26 December 2026. The portal's page Limits shows the use that can be measured. The organisation has no payment method, so nothing can be charged; at a limit, the service refuses or is paused.

| Limit | What happens here |
|---|---|
| 500 MB database | An incident opens at 80%. Beyond the limit Supabase makes the database read-only. Statistics are deleted after 14 to 35 days |
| 1 GB files, 50 MB each | Pieces of 4 MB; 200 MB per person; no uploads beyond 900 MB in total |
| 5 GB traffic a month | Not measurable from inside. Look at the dashboard, Usage |
| 500,000 function calls a month | Counted. Sync itself doesn't use them, only uploads and machines. One machine reporting every 30 seconds uses 86,400 |
| 200 live connections, 2 million messages | Beyond that, devices ask every 5 seconds instead |
| Paused after a week without use | The check from GitHub every 2 hours is use. GitHub itself stops schedules after 60 days without a commit, so commit or press "Run workflow" now and then. A paused project is started again in the dashboard |
| No backups | We make our own, see [operations](OPERATIONS.md) |
| Logs for one day | Our own security events are kept 180 days, administrator actions 400 days |
| Shared processor, 500 MB memory | See the measured times in the [completion report](DEPLOYMENT_REPORT.md) |

## Not possible on this plan

| Missing | Because | Alternatives |
|---|---|---|
| Portal on a public address | Supabase serves HTML from functions and storage as plain text unless you pay for a custom domain | Now: served on your own computer, free and reachable by nobody else. Later, if you want: Cloudflare Pages or Vercel Hobby, both free, both another provider. GitHub Pages needs a public repository on a free account |
| Backups that can't be deleted | Needs storage with a retention lock | GitHub and Mac copies are separate accounts and devices, so one theft doesn't reach both |
| Email to other people | Supabase's own sender only reaches members of the organisation, 2 an hour | An email service with a free allowance, and a domain. Until then registration stays closed |
| Backups every hour | Each takes minutes of GitHub's 2,000 free minutes a month | Every 12 hours, or when asked. What a server loses in between comes back from the devices |
| Refusing known leaked passwords | Pro plan | At least 12 characters |
| A second region or standby | Pro plan and more | None; restoring into a new project is the plan for a disaster |
| Company certificates (SOC 2), point-in-time recovery | Team and Pro plans | None |
