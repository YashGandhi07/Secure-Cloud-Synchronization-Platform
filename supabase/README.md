# Supabase project

| Path | Contents |
|---|---|
| `config.jsonc` | Settings of the local and the hosted project |
| `migrations/` | Tables, functions, operations, backup role and beta, applied in order |
| `functions/` | Edge Functions: `api`, `account` and `files`, with shared code in `_shared` |

`scripts/dev.sh up` starts everything locally; `scripts/deploy.sh PROJECT_REF` applies it to a hosted project. Never edit a migration that has been deployed: add a new one. Files with secrets, such as `functions/.env`, stay out of git.
