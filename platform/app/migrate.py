"""Applies migrations/*.sql in order, each once, as the owner role. A changed, already applied file is refused."""
import hashlib
import os
import sys
from pathlib import Path

import psycopg

FOLDER = Path(__file__).resolve().parents[1] / "migrations"


def migrate(url: str) -> list[str]:
    done = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(727274)")
        conn.execute("create table if not exists schema_migrations (name text primary key, sha256 text not null, at timestamptz not null default now())")
        applied = dict(conn.execute("select name, sha256 from schema_migrations").fetchall())
        for file in sorted(FOLDER.glob("*.sql")):
            sql = file.read_text()
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if file.name in applied:
                if applied[file.name] != digest:
                    raise SystemExit(f"{file.name} changed after it was applied; add a new migration instead")
                continue
            with conn.transaction():
                conn.execute(sql)
                conn.execute("insert into schema_migrations (name, sha256) values (%s, %s)", (file.name, digest))
            done.append(file.name)
    return done


if __name__ == "__main__":
    print("applied:", ", ".join(migrate(os.environ["PLATFORM_OWNER_URL"])) or "nothing new")
    sys.exit(0)
