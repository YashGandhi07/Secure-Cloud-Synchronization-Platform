#!/bin/bash
# Tests synchronisation between this Mac and another computer of yours, with a throwaway account on the Azure server.
# It makes the folder ~/Desktop/device-test: copy that to the other computer and run there:  python device-test.py
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
kit=$HOME/Desktop/device-test url=$(.tools/bin/terraform -chdir=infra output -raw address) seed=$(openssl rand -hex 24)
[ ! -e "$kit" ] || { echo "$kit exists already; remove it first" >&2; exit 1; }
program=$(base64 < tests/live/accounts.py | tr -d '\n')
echo "Making a throwaway account ..."
echo 'echo "$B" | base64 -d | dc exec -T -e SEED="$SEED" worker python - make 1' | scripts/vm.sh "B=$program" "SEED=$seed" >/dev/null
trap 'echo "Removing the account ..."; scripts/remove-test-accounts.sh; rm -f "$kit/account.json"' EXIT
mkdir "$kit"; cp scripts/device-test.py clients/python/personal_cloud.py "$kit/"
python3 - "$url" "$seed" > "$kit/account.json" <<'P'
import hashlib, json, sys
url, seed = sys.argv[1:]
d = lambda what: hashlib.sha256(f"{seed}:{what}:0".encode()).hexdigest()
print(json.dumps({"url": url, "email": f"synthetic-{d('name')[:12]}@test.invalid", "password": d("password")}))
P
echo "Copy the folder $kit to the other computer (Windows, Linux or Mac with Python 3.10 or newer), then run there:"
echo "    python device-test.py"
echo "For a stronger test, put that computer on another network, such as a phone's hotspot. Waiting up to 30 minutes."
python3 "$kit/device-test.py" "$kit/account.json" one
