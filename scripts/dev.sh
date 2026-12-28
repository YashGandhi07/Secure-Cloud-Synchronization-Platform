#!/usr/bin/env bash
# The whole platform on this computer, in Docker: scripts/dev.sh up | test [pytest arguments] | account NAME [admin] | portal | down
set -euo pipefail
cd "$(dirname "$0")/.."
python() { [ -x .venv/bin/python ] || { python3 -m venv .venv; .venv/bin/pip install --quiet --no-deps -r backup/requirements.txt; .venv/bin/pip install --quiet pytest==9.2.0 ruff==0.17.8; }; .venv/bin/python "$@"; }
up() { scripts/supabase.sh start -x studio,imgproxy,mailpit,logflare,vector,supavisor,postgres-meta >/dev/null; }
case "${1:-}" in
  up) up; scripts/supabase.sh migration up ;;
  test) up; scripts/supabase.sh db reset >/dev/null; python -m ruff check --config ruff.toml .; python -m pytest -q --durations=5 tests/test_expire.py tests/supabase "${@:2}" ;;
  account) python scripts/local-account.py "${@:2}" ;;                    # to try the example and the portal; every test run erases it
  portal) python portal/serve.py --local ;;
  down) scripts/supabase.sh stop ;;
  *) sed -n 2p "$0"; exit 2 ;;
esac
