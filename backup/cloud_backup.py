"""Encrypted backups of the Supabase project, kept elsewhere. The Free plan makes none of its own.

    cloud_backup.py backup FOLDER [--files-limit BYTES]   database archive, plus every stored file not in FOLDER yet
    cloud_backup.py drill FOLDER                          restores the newest archive into the local scratch Supabase, compares every table and file
    cloud_backup.py restore FOLDER/NAME.pcbak             into an EMPTY project (TARGET_DB_URL, and TARGET_URL + TARGET_SECRET_KEY for the files)
    cloud_backup.py key                                   a new key for BACKUP_KEY

Environment: BACKUP_KEY (32 bytes, base64), SOURCE_DB_URL, API_URL (.../functions/v1/api) and BACKUP_TOKEN; for a drill SCRATCH_DB_URL.
Needs Docker for pg_dump and pg_restore 17.

File: "PCBAK1\\n", a 16-byte id, then chunks of [length][nonce][AES-256-GCM ciphertext]. Each chunk authenticates the id, its
position and whether it is last, so a changed, missing, reordered or truncated chunk is refused. Plaintext is never written to disk."""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import secrets
import struct
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

IMAGE = "postgres:17-alpine"
# Accounts with their password hashes and second factors. Sessions are left out: everybody signs in again after a restore.
AUTH = ("users", "identities", "mfa_factors")
MAGIC, CHUNK = b"PCBAK1\n", 1 << 20


def _aad(file_id: bytes, index: int, last: bool) -> bytes:
    return file_id + struct.pack(">Q?", index, last)


def encrypt(src, dst, key: bytes) -> None:
    aes, file_id = AESGCM(key), secrets.token_bytes(16)
    dst.write(MAGIC + file_id)
    index, chunk = 0, src.read(CHUNK)
    while True:
        following = src.read(CHUNK)
        nonce = secrets.token_bytes(12)
        ct = aes.encrypt(nonce, chunk, _aad(file_id, index, not following))
        dst.write(struct.pack(">I", len(ct)) + nonce + ct)
        if not following:
            return
        index, chunk = index + 1, following


def decrypt(src, dst, key: bytes) -> None:
    if src.read(len(MAGIC)) != MAGIC:
        raise ValueError("not a backup file")
    aes, file_id, index = AESGCM(key), src.read(16), 0
    header = src.read(4)
    while True:
        if len(header) < 4 or (size := struct.unpack(">I", header)[0]) > CHUNK + 16:
            raise ValueError("damaged or truncated")
        nonce, ct = src.read(12), src.read(size)
        header = src.read(4)
        try:
            dst.write(aes.decrypt(nonce, ct, _aad(file_id, index, not header)))
        except InvalidTag:
            raise ValueError("wrong key, or the file was changed") from None
        if not header:
            return
        index += 1


def key() -> bytes:
    k = base64.b64decode(os.environ["BACKUP_KEY"])
    if len(k) != 32:
        raise ValueError("BACKUP_KEY must be 32 bytes, base64")
    return k


def seal(data: bytes, to: Path) -> None:
    to.parent.mkdir(parents=True, exist_ok=True)
    partial = to.with_name(f".{to.name}.partial")
    with open(os.open(partial, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "wb") as f:
        encrypt(io.BytesIO(data), f, key())
        f.flush()
        os.fsync(f.fileno())
    partial.rename(to)


def unseal(file: Path) -> bytes:
    out = io.BytesIO()
    with open(file, "rb") as f:
        decrypt(f, out, key())
    return out.getvalue()


def postgres(url: str, *command: str, stdin: bytes | None = None) -> bytes:
    """A PostgreSQL 17 program. Connection details go through the environment, so no password shows in a process list."""
    d = conninfo_to_dict(url)
    local = d["host"] in ("127.0.0.1", "localhost")
    env = {"PGHOST": "host.docker.internal" if local else d["host"], "PGPORT": str(d.get("port", 5432)), "PGUSER": d["user"], "PGPASSWORD": d["password"],
           "PGDATABASE": d.get("dbname", "postgres"), "PGSSLMODE": "prefer" if local else "require", "PGCONNECT_TIMEOUT": "20"}
    r = subprocess.run(["docker", "run", "--rm", "-i", "--add-host", "host.docker.internal:host-gateway", *(x for k in env for x in ("-e", k)), IMAGE, *command],
                       input=stdin, capture_output=True, env={**os.environ, **env})
    if r.returncode:
        # Only the first line: later ones can quote the data involved.
        raise RuntimeError(f"{command[0]} failed: {(r.stderr.decode(errors='replace').strip().splitlines() or ['no message'])[0][:200]}")
    return r.stdout


def fingerprint(conn) -> dict:
    """Rows and a content hash for every table, so a drill compares data rather than trusting an exit code."""
    conn.execute("set local timezone = 'UTC'")
    conn.execute("set local extra_float_digits = 3")              # Supabase's default would hide differences in the last digits
    out, names = {}, conn.execute("select 'cloud', tablename from pg_tables where schemaname = 'cloud' order by 2").fetchall()
    for schema, table in [*names, *(("auth", t) for t in AUTH)]:
        out[f"{schema}.{table}"] = list(conn.execute(sql.SQL("select count(*), coalesce(sum(('x' || left(md5(jsonb_strip_nulls(to_jsonb(t))::text), 15))::bit(60)::bigint::numeric), 0)::text from {} t")
                                                     .format(sql.Identifier(schema, table))).fetchone())
    return out


def api(method: str, path: str, body: object = None) -> bytes:
    r = urllib.request.Request(os.environ["API_URL"] + path, None if body is None else json.dumps(body).encode(), method=method,
                               headers={"Authorization": f"Bearer {os.environ['BACKUP_TOKEN']}", "Content-Type": "application/json", "User-Agent": "personal-cloud-backup"})
    with urllib.request.urlopen(r, timeout=60) as answer:
        return answer.read()


def expire(folder: Path, days: int) -> None:
    """What people erased must leave the old copies, too."""
    before = datetime.now(UTC).timestamp() - days * 86400
    for old in [*sorted(folder.glob("supabase-*.pcbak"))[:-1], *(folder / "files").rglob("*.pcbak")]:
        if old.stat().st_mtime < before:
            old.unlink()


def backup(folder: Path, files_limit: int | None) -> dict:
    # One snapshot for both the dump and the fingerprint, so a drill compares like with like while people keep writing.
    with psycopg.connect(os.environ["SOURCE_DB_URL"]) as conn:
        conn.execute("set transaction isolation level repeatable read, read only")
        snapshot = conn.execute("select pg_export_snapshot()").fetchone()[0]
        dump = postgres(os.environ["SOURCE_DB_URL"], "pg_dump", "--format=custom", "--data-only", "--no-owner", f"--snapshot={snapshot}", "--table=cloud.*", *(f"--table=auth.{t}" for t in AUTH))
        state = {"tables": fingerprint(conn), "migrations": [r[0] for r in conn.execute("select version from supabase_migrations.schema_migrations order by 1")],
                 "files": {p: h for p, h in conn.execute("""select user_id || '/' || object, sha256 from cloud.blobs where ready
                                                            union all select 'canaries/' || object, encode(sha256(body), 'hex') from cloud.canaries""")}}
    whole = io.BytesIO()
    with tarfile.open(fileobj=whole, mode="w") as t:
        for name, data in (("state.json", json.dumps(state).encode()), ("database.dump", dump)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    file = folder / f"supabase-{datetime.now(UTC):%Y%m%dT%H%M%S}-{secrets.token_hex(3)}.pcbak"
    seal(whole.getvalue(), file)

    there = {o["path"]: o["bytes"] for o in json.loads(api("GET", "/v1/backup/state"))["objects"]}
    skipped = files_limit is not None and sum(there.values()) > files_limit
    fetched = 0
    if not skipped:
        for path in there:
            to = folder / "files" / f"{path}.pcbak"
            if to.exists():
                to.touch()                                         # its age is counted from when the server last had it
            elif re.fullmatch(r"[0-9a-z-]+/[0-9a-f-]+", path):
                try:
                    seal(api("GET", f"/v1/backup/object/{path}"), to)
                    fetched += 1
                except urllib.error.HTTPError as e:
                    if e.code != 404:                       # deleted since the list was made
                        raise
    return {"file": file, "bytes": file.stat().st_size, "sha256": hashlib.sha256(file.read_bytes()).hexdigest(), "files": len(there), "fetched": fetched, "skipped": skipped}


def unpack(file: Path) -> tuple[dict, bytes]:
    with tarfile.open(fileobj=io.BytesIO(unseal(file))) as t:
        return json.load(t.extractfile("state.json")), t.extractfile("database.dump").read()


def load(url: str, state: dict, dump: bytes) -> None:
    """Into a project that has the same migrations and no accounts. Everything or nothing: it is one transaction."""
    with psycopg.connect(url) as conn:
        if conn.execute("select exists (select 1 from auth.users)").fetchone()[0]:
            raise RuntimeError("the target already has accounts: restoring only works into an empty project")
        if [r[0] for r in conn.execute("select version from supabase_migrations.schema_migrations order by 1")] != state["migrations"]:
            raise RuntimeError("the target has other migrations than the backup: check out the matching version first")
        tables = [r[0] for r in conn.execute("select tablename from pg_tables where schemaname = 'cloud'")]
    script = postgres(url, "pg_restore", "--data-only", "--no-owner", "--file=-", stdin=dump)
    first = "set session_replication_role = replica;\n" + "".join(f'delete from cloud."{t}";\n' for t in tables)      # what the migrations put there
    postgres(url, "psql", "--quiet", "--no-psqlrc", "--single-transaction", "--set=ON_ERROR_STOP=1", stdin=first.encode() + script)


def newest(folder: Path) -> Path:
    files = sorted(folder.glob("supabase-*.pcbak"))
    if not files:
        raise RuntimeError("no archive in this folder")
    return files[-1]


def drill(folder: Path) -> dict:
    """The newest archive, restored for real and compared, table by table and file by file, with what was backed up."""
    url, file = os.environ["SCRATCH_DB_URL"], newest(folder)
    if conninfo_to_dict(url)["host"] not in ("127.0.0.1", "localhost"):
        raise RuntimeError("drills only run against a scratch database on this machine")
    state, dump = unpack(file)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("select cron.alter_job(jobid, active := false) from cron.job")          # nothing may change the copy while it is compared
        conn.execute("delete from auth.users")
    load(url, state, dump)
    with psycopg.connect(url) as conn:
        restored = fingerprint(conn)
        canaries = conn.execute("select id::text, body from cloud.canaries").fetchall()
    wrong = [t for t in state["tables"].keys() | restored.keys() if state["tables"].get(t) != restored.get(t)]
    if wrong:
        raise RuntimeError("restored data differs in: " + ", ".join(sorted(wrong)))
    good = missing = 0
    for path, sha256 in state["files"].items():
        copy = folder / "files" / f"{path}.pcbak"
        if not copy.exists():
            missing += 1
        elif hashlib.sha256(unseal(copy)).hexdigest() != sha256:
            raise RuntimeError("a stored file is damaged")
        else:
            good += 1
    rows = sum(v[0] for v in restored.values())
    return {"file": file, "detail": f"{len(restored)} tables, {rows} rows identical; {good} files intact" + (f", {missing} not in this copy" if missing else ""),
            "missing": missing, "canaries": [{"id": i, "body": base64.b64encode(b).decode()} for i, b in canaries]}


def restore(file: Path) -> str:
    state, dump = unpack(file)
    url = os.environ["TARGET_DB_URL"]
    load(url, state, dump)
    sent = 0
    if os.environ.get("TARGET_URL"):
        k = os.environ["TARGET_SECRET_KEY"]
        auth = {"apikey": k} if k.startswith("sb_") else {"apikey": k, "Authorization": f"Bearer {k}"}
        for path, sha256 in state["files"].items():
            copy = file.parent / "files" / f"{path}.pcbak"
            if copy.exists() and hashlib.sha256(data := unseal(copy)).hexdigest() == sha256:
                urllib.request.urlopen(urllib.request.Request(f"{os.environ['TARGET_URL']}/storage/v1/object/files/{path}", data, {**auth, "Content-Type": "application/octet-stream", "x-upsert": "true"}, method="POST"), timeout=60).close()
                sent += 1
    # Devices may hold confirmed changes that are newer than the backup. This moment, which every pull returns, tells them that
    # the server went back in time, so they compare everything and send what is missing. Last, when all else is in place.
    with psycopg.connect(url) as conn:
        conn.execute("insert into cloud.settings (key, value) values ('restored_at', to_jsonb(now())) on conflict (key) do update set value = excluded.value, updated_at = now()")
    return f"restored; {sent} of {len(state['files'])} files sent"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["backup", "drill", "restore", "key"])
    p.add_argument("path", type=Path, nargs="?")
    p.add_argument("--files-limit", type=int, help="leave stored files out when there are more bytes than this")
    p.add_argument("--keep", type=int, help="delete all but this many archives")
    p.add_argument("--days", type=int, help="delete older archives, except the newest, and file contents that have been gone from the server for so long")
    a = p.parse_args()
    if a.what == "key":
        return print(base64.b64encode(secrets.token_bytes(32)).decode())
    if not a.path:
        p.error("where?")
    if a.what == "restore":
        return print(restore(a.path))
    started, report = datetime.now(UTC).isoformat(), {}
    try:
        if a.what == "backup":
            a.path.mkdir(parents=True, exist_ok=True)
            r = backup(a.path, a.files_limit)
            report = {"file": r["file"].name, "bytes": r["bytes"], "sha256": r["sha256"], "detail": f"{r['files']} files, {r['fetched']} new" if not r["skipped"] else f"without the {r['files']} files: too large for this place"}
            if a.keep:
                for old in sorted(a.path.glob("supabase-*.pcbak"))[:-a.keep]:
                    old.unlink()
            if a.days:
                expire(a.path, a.days)
        else:
            r = drill(a.path)
            report = {"file": r["file"].name, "bytes": r["file"].stat().st_size, "detail": r["detail"], "canaries": r["canaries"]}
        ok = True
    except Exception as e:
        ok, report = False, {"detail": f"{type(e).__name__}: {e}"[:300]}
    print("ok" if ok else "FAILED", report.get("file", ""), report["detail"], flush=True)
    if os.environ.get("API_URL"):
        try:
            api("POST", "/v1/backup/done", {"kind": a.what, "started_at": started, "ok": ok, **report})
        except OSError as e:
            sys.exit(f"the portal couldn't be told: {e}")
    sys.exit(not ok)


if __name__ == "__main__":
    main()
