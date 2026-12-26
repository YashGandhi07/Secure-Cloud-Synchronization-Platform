#!/bin/bash
# On the server, as root: pcloud-deploy VERSION SHA256 | rollback | start | compose ARGS
# A release is images, compose files and gateway settings in one archive. A version becomes current only after it has
# answered its health check; otherwise the previous one is started again.
set -euo pipefail
umask 077
: "${ROOT:=/opt/personal-cloud}" "${SETTINGS:=/etc/personal-cloud/settings}" "${RUN:=/run/personal-cloud}" "${HEALTH_SECONDS:=120}"
mkdir -p "$ROOT/releases" "$RUN"
set -a; . "$SETTINGS"; set +a

token() { curl -sf -H Metadata:true "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&client_id=$IDENTITY&resource=$1" | jq -er .access_token; }

environment() {   # Settings plus Key Vault secrets, in memory-backed /run only; gone when the server stops.
  local secret
  secret=$(curl -sf -H "Authorization: Bearer $(token https://vault.azure.net)" "${VAULT}secrets/platform-env?api-version=7.4" | jq -er .value)
  # Where the database is, is a setting; its passwords are secrets. Moving it therefore never touches a key.
  secret=$(jq -c --arg at "@${DB_HOST:-db}:${DB_PORT:-5432}" --arg q "${DB_OPTIONS:-}" '. + {ADMIN_URL: "postgresql://pcadmin:\(.DB_PASSWORD)\($at)/postgres\($q)",
    OWNER_URL: "postgresql://pcadmin:\(.DB_PASSWORD)\($at)/platform\($q)", API_URL: "postgresql://platform_api:\(.ROLE_PASSWORDS | fromjson | .platform_api)\($at)/platform\($q)"}' <<<"$secret")
  { grep -E '^[A-Z_]+=' "$SETTINGS" | grep -vE '^(VAULT|RELEASES|IDENTITY)='; jq -r "to_entries[] | \"\(.key)='\(.value)'\"" <<<"$secret"; } > "$RUN/env.new"
  mv "$RUN/env.new" "$RUN/env"
}

compose() {
  local v=$1 files=(-f "$ROOT/releases/$1/compose.yml" -f "$ROOT/releases/$1/compose.azure.yml"); shift
  [ "${DB_HOST:-db}" != db ] || files+=(-f "$ROOT/releases/$v/compose.db.yml")
  PLATFORM_IMAGE=personal-cloud/platform:$v docker compose --env-file "$RUN/env" "${files[@]}" "$@"
}

healthy() {
  local end=$((SECONDS + HEALTH_SECONDS))
  while [ $SECONDS -lt $end ]; do
    [ "$(compose "$1" exec -T api python -c 'import json,urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/healthz", timeout=3))["version"])' 2>/dev/null)" = "$1" ] && return 0
    sleep 2
  done
  return 1
}

start() { compose "$1" up -d --remove-orphans && healthy "$1"; }
current() { cat "$ROOT/current" 2>/dev/null || true; }

record() {        # Best effort: the outcome is in the exit status either way.
  compose "$(current)" exec -T worker python -m app.manage deployment "$1" "$2" >/dev/null 2>&1 || true
}

activate() {
  local new=$1 old; old=$(current)
  if start "$new"; then
    [ "$old" = "$new" ] || echo "$old" > "$ROOT/previous"
    echo "$new" > "$ROOT/current"
    echo "running $new"
    return 0
  fi
  echo "$new failed its health check" >&2
  compose "$new" logs --tail 30 api setup 2>&1 | sed 's/postgresql:[^ ]*/[hidden]/g' >&2 || true
  if [ -n "$old" ] && start "$old"; then echo "back on $old" >&2; else compose "$new" down >&2 || true; echo "nothing is running" >&2; fi
  return 1
}

case "${1:-}" in
  start) v=$(current); [ -n "$v" ] || { echo "no release yet"; exit 0; }; environment; start "$v" ;;
  rollback) v=$(cat "$ROOT/previous"); [ -n "$v" ] || { echo "no previous version" >&2; exit 1; }; environment; activate "$v" && record "$v" rolled_back ;;
  compose) shift; compose "$(current)" "$@" ;;
  "") sed -n 2,4p "$0"; exit 2 ;;
  *)
    v=$1 sum=${2:?give the SHA-256 of the release}
    [[ $v =~ ^[A-Za-z0-9._-]{1,80}$ && $sum =~ ^[0-9a-f]{64}$ ]] || { echo "unusable version or checksum" >&2; exit 2; }
    file=$(mktemp -p "$ROOT"); trap 'rm -f "$file"' EXIT
    curl -sf -H "Authorization: Bearer $(token https://storage.azure.com/)" -H "x-ms-version: 2023-11-03" -o "$file" "$RELEASES/$v.tar.gz"
    echo "$sum  $file" | sha256sum -c --quiet || { echo "the release doesn't match its checksum" >&2; exit 1; }
    mkdir -p "$ROOT/releases/$v"
    tar -xzf "$file" -C "$ROOT/releases/$v" --no-same-owner compose.yml compose.azure.yml compose.db.yml Caddyfile images.tar
    docker load -q -i "$ROOT/releases/$v/images.tar"; rm "$ROOT/releases/$v/images.tar"
    environment
    if activate "$v"; then record "$v" deployed; else record "$v" failed; exit 1; fi
    # Keep the current and previous versions only: the disk is small.
    for d in "$ROOT"/releases/*/; do n=$(basename "$d"); [ "$n" = "$(current)" ] || [ "$n" = "$(cat "$ROOT/previous" 2>/dev/null)" ] || { rm -rf "$d"; docker rmi "personal-cloud/platform:$n" >/dev/null 2>&1 || true; }; done ;;
esac
