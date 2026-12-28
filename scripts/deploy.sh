#!/usr/bin/env bash
# Puts this version on Supabase: scripts/deploy.sh PROJECT_REF. Needs "scripts/supabase.sh login" once, or SUPABASE_ACCESS_TOKEN.
# With DEPLOY_TOKEN (a credential with the scope "deployments") the portal shows the deployment.
set -euo pipefail
cd "$(dirname "$0")/.."
ref=${1:?project reference} version=$(git describe --always --dirty)
api=https://$ref.supabase.co/functions/v1/api
tell() { [ -z "${DEPLOY_TOKEN:-}" ] || curl -sS -o /dev/null -X POST "$api/v1/ingest/deployments" -H "Authorization: Bearer $DEPLOY_TOKEN" -H 'Content-Type: application/json' -d "{\"version\":\"$version\",\"status\":\"$1\"}" || true; }
trap 'tell failed' ERR
scripts/supabase.sh link --project-ref "$ref"
scripts/supabase.sh db push --remote --yes                 # every migration in one go or none of it; earlier data stays
scripts/supabase.sh config push --yes
scripts/supabase.sh ssl-enforcement update --enable-db-ssl-enforcement --remote --experimental --yes   # refuse unencrypted connections
scripts/supabase.sh functions deploy --use-api --yes
for _ in 1 2 3 4 5 6; do
  if curl -fsS --max-time 20 "$api/healthz" | grep -q '"database":true'; then tell deployed; echo "$version is live at $api"; exit 0; fi
  sleep 5
done
tell failed; echo "$version doesn't answer" >&2; exit 1
