#!/usr/bin/env bash
# The Supabase CLI, in the version this project was tested with. Installed inside the project; nothing global.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=3.8.0 BIN=.tools/supabase/node_modules/.bin/supabase
if [ ! -x "$BIN" ] || [ "$("$BIN" --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)" != "$VERSION" ]; then
  npm install --silent --no-fund --no-audit --prefix .tools/supabase "supabase@$VERSION" >&2
fi
exec "$BIN" "$@"
