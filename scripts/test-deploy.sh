#!/bin/bash
# Runs the real server script with real images on this Docker: first release, a broken one, a tampered one, a manual
# rollback and a restart. Only Azure's own endpoints are replaced, by a small stand-in for curl.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(cd "$(mktemp -d)" && pwd -P) p=pc-deploy-$$
cleanup() { local code=$?; set +e; docker ps -aq --filter "label=com.docker.compose.project=$p" | xargs docker rm -f >/dev/null 2>&1; docker rm -f $p-db >/dev/null 2>&1; docker volume ls -q --filter "label=com.docker.compose.project=$p" | xargs docker volume rm >/dev/null 2>&1; docker network ls -q --filter "label=com.docker.compose.project=$p" | xargs docker network rm >/dev/null 2>&1; docker network rm $p-move >/dev/null 2>&1; docker rmi personal-cloud/platform:t1 personal-cloud/platform:t2-broken personal-cloud/platform:t3 >/dev/null 2>&1; wipe run root; rm -rf "$work"; exit $code; }
wipe() { docker run --rm -v "$work:/w" -w /w postgres:17-alpine rm -rf "$@"; }    # made by root in a container
trap cleanup EXIT
mkdir -p "$work/blobs" "$work/bin" "$work/etc" "$work/root"
host=host.docker.internal bind=127.0.0.1; [ "$(uname)" = Linux ] && host=172.17.0.1 bind=172.17.0.1    # how containers reach this computer
docker run -d --name $p-db -p $bind::5432 -e POSTGRES_PASSWORD=pw postgres:17-alpine >/dev/null    # stands in for a managed server, used at the end
port=$(docker port $p-db 5432 | cut -d: -f2)
for v in t1 t3; do docker build -q --target release --build-arg VERSION=$v -t personal-cloud/platform:$v platform >/dev/null; done
printf 'FROM personal-cloud/platform:t1\nENV PLATFORM_VERSION=t2-broken\nCMD ["python", "-c", "raise SystemExit(1)"]\n' | docker build -q -t personal-cloud/platform:t2-broken - >/dev/null
sed "s/^name: .*/name: $p/" deploy/compose.yml > "$work/compose.yml"
printf 'services:\n  gateway:\n    ports: !override ["127.0.0.1::80"]\n' > "$work/compose.azure.yml"; cp deploy/Caddyfile deploy/compose.db.yml "$work/"
for v in t1 t2-broken t3; do docker save -o "$work/images.tar" personal-cloud/platform:$v; COPYFILE_DISABLE=1 tar --no-xattrs -czf "$work/blobs/$v.tar.gz" -C "$work" compose.yml compose.azure.yml compose.db.yml Caddyfile images.tar; done
python3 - > "$work/secret.json" <<'P'
import base64, json, os, sys
key = b"-----BEGIN PRIVATE KEY-----\n" + base64.b64encode(bytes.fromhex("302e020100300506032b657004220420") + os.urandom(32)) + b"\n-----END PRIVATE KEY-----\n"
roles = {r: os.urandom(8).hex() for r in ["platform_api"] + [f"{a}_{k}" for a in ("northflint", "integritycore") for k in ("owner", "app")]}
b = lambda x: base64.b64encode(x).decode()
print(json.dumps({"value": json.dumps({"DB_PASSWORD": "pcpw" + os.urandom(12).hex(), "HMAC_KEY": os.urandom(24).hex(), "DATA_KEY": b(os.urandom(32)), "BACKUP_KEY": b(os.urandom(32)), "SIGNING_KEY": b(key), "ROLE_PASSWORDS": json.dumps(roles)})}))
P
cat > "$work/bin/curl" <<P
#!/bin/bash
for a in "\$@"; do case "\$prev" in -o) out=\$a ;; esac; prev=\$a; url=\$a; done
case "\$url" in *169.254.169.254*) echo '{"access_token":"t"}' ;; *secrets/platform-env*) cat $work/secret.json ;; *.tar.gz) cp "$work/blobs/\$(basename "\$url")" "\$out" ;; *) exit 22 ;; esac
P
chmod +x "$work/bin/curl"
printf "VAULT=https://v/\nRELEASES=https://r\nIDENTITY=i\nPLATFORM_ENV=staging\nPLATFORM_ISSUER=https://x\nSITE=:80\nADMIN_CIDRS='203.0.113.7/32 198.51.100.0/24'\nDB_HOST=db\n" > "$work/etc/settings"
cp deploy/server-deploy.sh "$work/bin/pcloud-deploy"
docker build -q -t $p-host - >/dev/null <<'P'
FROM docker:cli
RUN apk add --no-cache bash jq coreutils tar
P
on() { docker run --rm --add-host host.docker.internal:host-gateway -v /var/run/docker.sock:/var/run/docker.sock -v "$work:$work" -e ROOT="$work/root" -e SETTINGS="$work/etc/settings" -e RUN="$work/run" -e HEALTH_SECONDS="${H:-60}" -e PATH="$work/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" $p-host pcloud-deploy "$@"; }
sum() { shasum -a 256 "$work/blobs/$1.tar.gz" | cut -d' ' -f1; }
serving() { curl -sf "http://$(docker port $p-gateway-1 80)/healthz" | grep "\"version\":\"$1\"" >/dev/null; }
until docker exec $p-db pg_isready -q -h 127.0.0.1 -U postgres; do sleep 0.3; done
check() { if "${@:2}"; then echo "ok    $1"; else echo "FAIL  $1"; exit 1; fi; }
refused() { ! "$@" >"$work/log" 2>&1; }
check "first release runs" on t1 "$(sum t1)"
check "and is the one serving" serving t1
check "portal is hidden from other networks" test "$(curl -s -o /dev/null -w '%{http_code}' "http://$(docker port $p-gateway-1 80)/admin")" = 404
check "tampered release is refused" refused on t3 "$(sum t1)"
H=25 check "broken release is refused" refused on t2-broken "$(sum t2-broken)"
check "and the old one is back" serving t1
check "no secret was printed" bash -c "! grep -q pcpw '$work/log'"
check "good release replaces it" on t3 "$(sum t3)"
check "and serves" serving t3
check "manual rollback" on rollback
check "serves the previous version" serving t1
docker ps -q --filter "label=com.docker.compose.project=$p" | xargs docker kill >/dev/null; wipe run
check "comes back after a crash and reboot" on start
check "with the same version" serving t1
history=$(docker exec $p-db-1 psql -U pcadmin platform -Atc "select string_agg(version || ':' || status, ' ' order by id) from deployments")
check "history: $history" test "$history" = "t1:deployed t2-broken:failed t3:deployed t1:rolled_back"
sql() { docker exec $p-db-1 psql -U pcadmin platform -Atc "$1"; }
check "database has no published port" test -z "$(docker port $p-db-1)"
check "and no way out" bash -c "! docker exec $p-db-1 nc -w 3 -z 1.1.1.1 443"
check "and checksums its pages" test "$(sql 'show data_checksums')" = on
check "passwords are required on the network" bash -c "! docker exec -e PGPASSWORD=wrong $p-db-1 psql -h $p-db-1 -U pcadmin platform -c 'select 1' 2>/dev/null"
# Moving to a managed server: its administrator isn't a superuser, as at Azure.
password=$(jq -r '.value | fromjson | .DB_PASSWORD' "$work/secret.json")
docker exec $p-db psql -qU postgres -c "create role pcadmin login createdb createrole password '$password'"
sql "insert into metrics select 's', 'n', now() - n * interval '1 second', n from generate_series(1, 5000) n" >/dev/null 2>&1 || sql "insert into sources (id, app) values ('s', 'platform'); insert into metrics (source, name, at, value) select 's', 'n', now() - n * interval '1 second', n from generate_series(1, 5000) n" >/dev/null
on compose stop api worker >/dev/null 2>&1
moved=$(docker network create $p-move >/dev/null; docker network connect $p-move $p-db; docker network connect $p-move $p-db-1; docker run --rm --network $p-move -e PLATFORM_OWNER_URL="postgresql://pcadmin:$password@$p-db-1/platform" -e PLATFORM_ROLE_PASSWORDS="$(jq -r '.value | fromjson | .ROLE_PASSWORDS' "$work/secret.json")" personal-cloud/platform:t1 python -m app.move $p-db 2>&1; docker network disconnect $p-move $p-db-1) || true
echo "$moved"
check "every database moved, identical" test "$(grep -c identical <<<"$moved")" = 3
on compose down >/dev/null 2>&1                   # keeps the volume, so going back means only changing the setting back
sed -i.bak "s/^DB_HOST=db/DB_HOST=$host\nDB_PORT=$port/" "$work/etc/settings"
check "and the platform runs on the other server" on start
check "without the old one" bash -c "! docker inspect $p-db-1 >/dev/null 2>&1"
check "and serves" serving t1
check "with everything there" test "$(docker exec $p-db psql -U postgres platform -Atc "select count(*) from metrics where source = 's'")" = 5000
docker rmi $p-host >/dev/null 2>&1 || true
