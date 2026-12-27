"""Moves the records of the Azure server into the Supabase project: move-from-azure.py ARCHIVE.pcbak [--check]

ARCHIVE is one of the Azure server's own encrypted backups. It's restored into a throwaway PostgreSQL, copied from there in one
transaction, and every table is then compared. Environment: OLD_BACKUP_KEY, TARGET_DB_URL, and TARGET_URL + TARGET_SECRET_KEY for the
objects. --check only restores and counts. Accounts aren't moved: the script stops if there are any, because their passwords use
another hash than Supabase's."""
import argparse
import io
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backup"))
import base64

from cloud_backup import IMAGE, decrypt

# In the order the references between them need. Left out: what described the old server itself (services, costs, queued emails).
TABLES = ["sources", "metrics", "backups", "canaries", "restored_canaries", "app_credentials", "flags", "audit_log", "security_events", "error_logs", "incidents",
          "deployments", "integrity_reports", "request_stats", "sync_stats"]
MUST_BE_EMPTY = ["users", "sync_items", "blobs", "consents"]


def columns(conn, schema: str, table: str) -> list[str]:
    return [r[0] for r in conn.execute("select column_name from information_schema.columns where table_schema = %s and table_name = %s and is_generated = 'NEVER' order by ordinal_position", (schema, table))]


def digest(conn, schema: str, table: str, names: list[str]) -> tuple:
    return conn.execute(sql.SQL("select count(*), coalesce(sum(('x' || left(md5(row({})::text), 15))::bit(60)::bigint::numeric), 0)::text from {}")
                        .format(sql.SQL(", ").join(map(sql.Identifier, names)), sql.Identifier(schema, table))).fetchone()


def copy(old, new) -> None:
    for table in MUST_BE_EMPTY:
        if n := old.execute(sql.SQL("select count(*) from {}").format(sql.Identifier(table))).fetchone()[0]:
            sys.exit(f"{table} has {n} rows: this move doesn't cover accounts and their data")
    for conn in (old, new):
        conn.execute("set local timezone = 'UTC'")                 # so that both sides write times and fractions alike
        conn.execute("set local extra_float_digits = 3")
    new.execute("lock table cloud.settings in exclusive mode")
    if new.execute("select exists (select 1 from cloud.settings where key = 'moved_from_azure')").fetchone()[0]:
        sys.exit("already moved")
    apps = [r[0] for r in new.execute("select id from cloud.apps")]
    for a in old.execute("select id, min_version, latest_version, config from apps where id = any (%s)", (apps,)).fetchall():
        new.execute("update cloud.apps set min_version = %s, latest_version = %s, config = %s where id = %s", (a[1], a[2], psycopg.types.json.Jsonb(a[3]), a[0]))
    new.execute("update cloud.settings set value = %s where key = 'maintenance_notice'", (psycopg.types.json.Jsonb(old.execute("select value from settings where key = 'maintenance_notice'").fetchone()[0]),))
    # Counters of an app that the new project doesn't have. "old" is the throwaway copy; the archive keeps them.
    if n := old.execute("delete from sync_stats where app <> all (%s)", (apps,)).rowcount:
        print(f"sync_stats: {n} rows of apps that don't exist here left out")
    total = 0
    for table in TABLES:
        names = [c for c in columns(new, "cloud", table) if c in columns(old, "public", table)]
        # The new project has already begun to write its own rows into some tables; those stay and are left out of the comparison.
        before = new.execute(sql.SQL("select count(*) from {}").format(sql.Identifier("cloud", table))).fetchone()[0]
        if before and "id" in names and table not in ("sources", "app_credentials"):
            sys.exit(f"cloud.{table} has rows already: move into a new project")
        listed = sql.SQL(", ").join(map(sql.Identifier, names))
        new.execute(sql.SQL("create temp table incoming on commit drop as select {} from {} limit 0").format(listed, sql.Identifier("cloud", table)))
        with old.cursor().copy(sql.SQL("copy {} ({}) to stdout").format(sql.Identifier(table), listed)) as out, new.cursor().copy(sql.SQL("copy pg_temp.incoming ({}) from stdin").format(listed)) as into:
            for piece in out:
                into.write(piece)
        a = digest(old, "public", table, names)
        b = new.execute(sql.SQL("select count(*), coalesce(sum(('x' || left(md5(row({})::text), 15))::bit(60)::bigint::numeric), 0)::text from pg_temp.incoming").format(listed)).fetchone()
        identity = new.execute("select exists (select 1 from information_schema.columns where table_schema = 'cloud' and table_name = %s and is_identity = 'YES')", (table,)).fetchone()[0]
        stored = new.execute(sql.SQL("insert into {} ({}) {} select {} from pg_temp.incoming").format(sql.Identifier("cloud", table), listed, sql.SQL("overriding system value" if identity else ""), listed)).rowcount
        if a != b or stored != a[0]:
            sys.exit(f"{table}: {a[0]} rows there, {stored} here, or different contents; nothing was changed")
        if identity:
            new.execute(sql.SQL("select setval(pg_get_serial_sequence({}, 'id'), greatest((select coalesce(max(id), 0) from {}), 1))").format(f"cloud.{table}", sql.Identifier("cloud", table)))
        new.execute("drop table pg_temp.incoming")
        total += stored
        print(f"{table:18} {stored:7} rows identical")
    new.execute("insert into cloud.audit_log (actor, action, detail) values ('move from Azure', 'data.moved', jsonb_build_object('rows', %s::int))", (total,))
    new.execute("insert into cloud.settings (key, value) values ('moved_from_azure', to_jsonb(now()))")
    print("total", total)


def objects(new) -> None:
    k = os.environ["TARGET_SECRET_KEY"]
    auth = {"apikey": k} if k.startswith("sb_") else {"apikey": k, "Authorization": f"Bearer {k}"}
    rows = new.execute("select object, body from cloud.canaries").fetchall()
    for name, body in rows:
        r = urllib.request.Request(f"{os.environ['TARGET_URL']}/storage/v1/object/files/canaries/{name}", body, {**auth, "Content-Type": "application/octet-stream", "x-upsert": "true"}, method="POST")
        urllib.request.urlopen(r, timeout=60).close()
    print(len(rows), "objects stored")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("archive", type=Path)
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    dump = io.BytesIO()
    with open(a.archive, "rb") as f:
        decrypt(f, dump, base64.b64decode(os.environ["OLD_BACKUP_KEY"]))
    name, password = f"pc-move-{os.getpid()}", os.urandom(12).hex()
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--tmpfs", "/var/lib/postgresql/data", "-e", "POSTGRES_PASSWORD", "-p", "127.0.0.1::5432", IMAGE], check=True, capture_output=True, env={**os.environ, "POSTGRES_PASSWORD": password})
    try:
        port = subprocess.run(["docker", "port", name, "5432/tcp"], check=True, capture_output=True, text=True).stdout.strip().rsplit(":", 1)[1]
        url = f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
        for _ in range(100):
            try:
                psycopg.connect(url, connect_timeout=2).close()
                break
            except psycopg.Error:
                time.sleep(0.3)
        r = subprocess.run(["docker", "exec", "-i", name, "pg_restore", "-U", "postgres", "--no-owner", "--no-privileges", "--exit-on-error", "-d", "postgres"], input=dump.getvalue(), capture_output=True)
        if r.returncode:
            sys.exit("the archive can't be restored: " + r.stderr.decode()[:300])
        with psycopg.connect(url) as old:
            if a.check:
                for t in [*MUST_BE_EMPTY, *TABLES]:
                    print(f"{t:18} {old.execute(sql.SQL('select count(*) from {}').format(sql.Identifier(t))).fetchone()[0]:7}")
                return
            with psycopg.connect(os.environ["TARGET_DB_URL"]) as new:
                copy(old, new)
            with psycopg.connect(os.environ["TARGET_DB_URL"]) as new:
                objects(new)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


if __name__ == "__main__":
    main()
