#!/bin/bash
# Lint and tests inside the production base image, against a throwaway PostgreSQL. Touches no other database.
set -euo pipefail
cd "$(dirname "$0")/../platform"
name=pc-test-$$
trap 'docker rm -f $name-db >/dev/null 2>&1; docker network rm $name >/dev/null 2>&1' EXIT
docker build -q --target test -t personal-cloud/platform:test . >/dev/null
docker network create "$name" >/dev/null
docker run -d --name $name-db --network "$name" --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD=throwaway postgres:17-alpine >/dev/null
until docker exec $name-db pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 0.3; done
docker run --rm --network "$name" -e TEST_ADMIN_URL="postgresql://postgres:throwaway@$name-db/postgres" personal-cloud/platform:test \
  sh -c "ruff check --no-cache --output-format concise app tests && pytest -q -p no:cacheprovider --durations=3 ${*:-}"
