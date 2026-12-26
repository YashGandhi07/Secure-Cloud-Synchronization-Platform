"""Copies every database to another PostgreSQL server and proves the copy is identical. The source is only read.

    python -m app.move HOST[:PORT]        same administrator name and password as here; MOVE_OPTIONS adds e.g. ?sslmode=verify-full

Stop the API first, or changes made during the copy stay behind. Refuses a target that already holds the platform.
docs/OPERATIONS.md has the whole procedure."""
import json
import os
import subprocess
import sys

import psycopg
from psycopg.conninfo import conninfo_to_dict

from .backup import _env, _on, fingerprint
from .provision import APPS, provision


def move(source: str, target: str, passwords: dict[str, str]) -> list[str]:
    provision(target, passwords)
    report = []
    for database in ("platform", *APPS):
        with _on(target, database) as there, _on(source, database) as here:
            if fingerprint(there):
                raise RuntimeError(f"the target's {database} database isn't empty")
            there.rollback()
            here.execute("set transaction isolation level repeatable read, read only")
            snapshot = here.execute("select pg_export_snapshot()").fetchone()[0]
            dump = subprocess.Popen(["pg_dump", "--format=custom", f"--snapshot={snapshot}"], stdout=subprocess.PIPE, env=_env(source, database))
            load = subprocess.run(["pg_restore", "--exit-on-error", "--single-transaction", f"--dbname={database}"], stdin=dump.stdout, env=_env(target, database))
            dump.stdout.close()
            if dump.wait() or load.returncode:
                raise RuntimeError(f"copying {database} failed; the source is unchanged")
            before, after = fingerprint(here), fingerprint(there)
            if before != after:
                raise RuntimeError(f"{database} differs after copying; the source is unchanged")
            report.append(f"{database}: {len(after)} tables, {sum(v[0] for v in after.values())} rows identical")
    return report


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    host, _, port = sys.argv[1].partition(":")
    owner = conninfo_to_dict(os.environ["PLATFORM_OWNER_URL"])
    url = f"postgresql://{owner['user']}:{owner['password']}@{host}:{port or 5432}/postgres{os.environ.get('MOVE_OPTIONS', '')}"
    try:
        print("\n".join(move(os.environ["PLATFORM_OWNER_URL"], url, json.loads(os.environ["PLATFORM_ROLE_PASSWORDS"]))))
    except psycopg.Error as e:
        sys.exit(f"{type(e).__name__}: {e.diag.message_primary or 'connection failed'}")
