# Security review checklist

For an outside reviewer, or for yourself after a change. Each line says how to check it.

- [ ] No secret in the repository: `git log -p | grep -E 'sb_secret_|eyJhbGciOi|pca_[A-Za-z0-9]{20}'` finds only made-up test values
- [ ] Every table in `cloud` has row-level security: `test_every_table_is_protected`
- [ ] The list in `test_only_the_listed_functions_can_be_called` is short, and you know why each entry is there
- [ ] Every `security definer` function has `set search_path = ''` and calls `cloud.person()` or checks a credential before anything else
- [ ] Functions called only by the server can't be called by `anon` or `authenticated`
- [ ] With two accounts, try each function with the other's ids. Expect "not found", never "forbidden", so nothing is confirmed
- [ ] Change one character of a token's payload; replay an old refresh token; use a token after signing the device out
- [ ] Open `sync:<somebody else>:<app>` as a live channel
- [ ] Fetch a stored file's address without a token, and with another person's
- [ ] Portal: sign in as an ordinary person; as an administrator without a second factor
- [ ] Put `<img src=x onerror=alert(1)>` in a device name and look at the portal
- [ ] `python scripts/mutants.py`: all caught. Then add a rule of your own to break
- [ ] `config.jsonc`: registration closed, only `public` served, tokens of 15 minutes
- [ ] Dependencies: the job "dependencies" in CI is green
- [ ] Supabase and GitHub accounts have two-factor sign-in

Please report what you find as described in [CONTRIBUTING.md](../CONTRIBUTING.md).
