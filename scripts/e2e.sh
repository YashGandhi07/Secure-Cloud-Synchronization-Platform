#!/bin/bash
# Starts a throwaway copy of the whole stack with fresh secrets, tests it, and removes it. Your development stack isn't touched.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d); project=pc-e2e-$$
mkdir "$work/deploy" "$work/scripts"; cp deploy/compose*.yml deploy/Caddyfile "$work/deploy/"; cp scripts/dev.sh "$work/scripts/"; cp -R clients "$work/"
sed -i.bak "s/^name: personal-cloud/name: $project/" "$work/deploy/compose.yml"
export GATEWAY_BIND=127.0.0.1:${E2E_PORT:-8191} MAILBOX_PORT=${E2E_MAIL_PORT:-8125}
export PLATFORM_IMAGE=personal-cloud/platform:${E2E_TAG:-e2e}
docker build -q --target release -t "$PLATFORM_IMAGE" platform >/dev/null
( cd "$work" && sed -i.bak 's/^  up) docker build[^;]*; /  up) /; s/^  up) docker build.*>\/dev\/null//' scripts/dev.sh )
"$work/scripts/dev.sh" >/dev/null 2>&1 || true
dc="docker compose --env-file $work/deploy/.env -f $work/deploy/compose.yml -f $work/deploy/compose.dev.yml"
trap '[ -n "${KEEP:-}" ] || { $dc down -v >/dev/null 2>&1; rm -rf "$work"; }' EXIT
sed -i.bak 's/PLATFORM_HOST_NAME/PLATFORM_CHECK_SECONDS: "3"\n      PLATFORM_HOST_NAME/' "$work/deploy/compose.yml"
$dc up -d >/dev/null 2>&1 || { $dc logs --tail 40; exit 1; }
$dc exec -T worker python -m app.manage service platform-api platform http://api:8000/healthz >/dev/null
$dc exec -T db psql -qU platform_admin platform -c "update settings set value = 'true' where key = 'registration_open'"
export E2E_URL=http://$GATEWAY_BIND E2E_MAIL=http://127.0.0.1:$MAILBOX_PORT E2E_COMPOSE="$dc"
"${@:-platform/.venv/bin/pytest}" ${E2E_ARGS:--q -p no:cacheprovider tests/e2e --durations=5 -s}
