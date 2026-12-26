#!/bin/bash
# Deletes the made-up accounts (synthetic-...@test.invalid) that tests/live created on the Azure server, with their data.
set -euo pipefail
cd "$(dirname "$0")/.."
echo 'echo "$B" | base64 -d | dc exec -T -e SEED=unused worker python - remove' | scripts/vm.sh "B=$(base64 < tests/live/accounts.py | tr -d '\n')"
