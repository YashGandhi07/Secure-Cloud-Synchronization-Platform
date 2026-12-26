#!/bin/bash
# The whole platform on this Mac: scripts/dev.sh up | down | logs | manage ARGS...
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f deploy/.env ]; then
  umask 077
  r() { openssl rand -hex 24; }
  admin=$(r) api=$(r)
  roles="{\"platform_api\":\"$api\""
  for a in northflint integritycore; do roles+=",\"${a}_owner\":\"$(r)\",\"${a}_app\":\"$(r)\""; done
  cat > deploy/.env <<EOF
# Local development secrets, generated on this Mac. Never committed; different from every cloud secret.
DB_ADMIN_PASSWORD=$admin
ADMIN_URL=postgresql://platform_admin:$admin@db:5432/postgres
OWNER_URL=postgresql://platform_admin:$admin@db:5432/platform
API_URL=postgresql://platform_api:$api@db:5432/platform
ROLE_PASSWORDS='$roles}'
SIGNING_KEY=$(python3 -c "import os,base64;d=bytes.fromhex('302e020100300506032b657004220420')+os.urandom(32);p=b'-----BEGIN PRIVATE KEY-----\n'+base64.b64encode(d)+b'\n-----END PRIVATE KEY-----\n';print(base64.b64encode(p).decode())")
DATA_KEY=$(openssl rand -base64 32)
HMAC_KEY=$(r)
BACKUP_KEY=$(openssl rand -base64 32)
PLATFORM_ISSUER=http://127.0.0.1:8090
SMTP_HOST=mailbox
SMTP_PORT=1025
SMTP_TLS=false
MAIL_FROM=cloud@localhost.test
ALERT_TO=owner@localhost.test
EOF
fi
dc() { docker compose --env-file deploy/.env -f deploy/compose.yml -f deploy/compose.dev.yml "$@"; }
case "${1:-}" in
  up) docker build -q --target release -t personal-cloud/platform:dev platform >/dev/null; dc up -d --remove-orphans
      dc exec -T worker python -m app.manage service platform-api platform http://api:8000/healthz ;;
  down) dc down ;;
  logs) dc logs --tail 100 "${@:2}" ;;
  manage) dc exec worker python -m app.manage "${@:2}" ;;
  compose) dc "${@:2}" ;;
  *) echo "scripts/dev.sh up | down | logs | manage ARGS | compose ARGS"; exit 2 ;;
esac
