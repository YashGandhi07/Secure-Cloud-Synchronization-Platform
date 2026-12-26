#!/bin/bash
# Builds a release archive: scripts/release.sh VERSION [linux/amd64|linux/arm64]. Prints its path and SHA-256.
set -euo pipefail
cd "$(dirname "$0")/.."
v=$1 platform=${2:-linux/amd64} work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
docker build -q --platform "$platform" --target release --build-arg VERSION="$v" -t "personal-cloud/platform:$v" platform >/dev/null
for i in caddy:2-alpine postgres:17-alpine; do docker pull -q --platform "$platform" $i >/dev/null; done
docker save --platform "$platform" -o "$work/images.tar" "personal-cloud/platform:$v" caddy:2-alpine postgres:17-alpine
cp deploy/compose.yml deploy/compose.azure.yml deploy/compose.db.yml deploy/Caddyfile "$work/"
mkdir -p .tools/releases; COPYFILE_DISABLE=1 tar --no-xattrs -czf ".tools/releases/$v.tar.gz" -C "$work" compose.yml compose.azure.yml compose.db.yml Caddyfile images.tar
tar -tzf ".tools/releases/$v.tar.gz" >/dev/null
echo "$PWD/.tools/releases/$v.tar.gz $(shasum -a 256 ".tools/releases/$v.tar.gz" | cut -d' ' -f1)"
