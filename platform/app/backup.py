"""Encrypted backups, restores and drills.

    python -m app.backup backup DB            dump, encrypt, record
    python -m app.backup fetch NAME           download the off-server copy; prints where it is
    python -m app.backup restore FILE NEWDB   into a new database, never over an existing one
    python -m app.backup drill DB             restore the latest backup into a scratch database and compare it

File: "PCBAK1\\n", a 16-byte id, then chunks of [length][nonce][AES-256-GCM ciphertext]. Each chunk authenticates the
id, its position and whether it is last, so a changed, missing, reordered or truncated chunk is refused. Plaintext
only ever passes through pipes, never a file."""
import base64
import hashlib
import os
import re
import secrets
import struct
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from . import azure
from .config import WorkerSettings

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


def _env(url: str, database: str) -> dict:
    """Connection details through the environment, so the password never shows in a process list."""
    d = conninfo_to_dict(url)
    names = {"host": "PGHOST", "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD", "sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT"}
    return {**{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}, **{e: str(d[k]) for k, e in names.items() if d.get(k)}, "PGDATABASE": database}


def _on(url: str, database: str, **kw):
    return psycopg.connect(make_conninfo(url, dbname=database), **kw)


def fingerprint(conn) -> dict:
    """Rows and a content hash for every table, so a drill compares data rather than trusting an exit code."""
    out = {}
    for schema, table in conn.execute("select schemaname, tablename from pg_tables where schemaname not in ('pg_catalog', 'information_schema') order by 1, 2").fetchall():
        out[f"{schema}.{table}"] = conn.execute(sql.SQL("select count(*), coalesce(sum(('x' || left(md5(t::text), 15))::bit(60)::bigint::numeric), 0)::text from {} t")
                                                .format(sql.Identifier(schema, table))).fetchone()
    return out


def backup(w: WorkerSettings, database: str) -> dict:
    key, folder = base64.b64decode(w.backup_key), Path(w.backup_dir)
    if len(key) != 32:
        raise ValueError("the backup key must be 32 bytes")
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{database}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{secrets.token_hex(3)}.pcbak"
    partial = folder / f".{name}.partial"
    # One snapshot for both the dump and the fingerprint, so a drill compares like with like while people keep writing.
    with _on(w.owner_url, database) as conn:
        conn.execute("set transaction isolation level repeatable read, read only")
        snapshot = conn.execute("select pg_export_snapshot()").fetchone()[0]
        try:
            with open(os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
                p = subprocess.Popen(["pg_dump", "--format=custom", "--no-owner", f"--snapshot={snapshot}"], stdout=subprocess.PIPE, env=_env(w.owner_url, database))
                encrypt(p.stdout, out, key)
                if p.wait() != 0:
                    raise RuntimeError("pg_dump failed")
                out.flush()
                os.fsync(out.fileno())
            state = fingerprint(conn)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    final = folder / name
    partial.rename(final)
    with open(final, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    detail = "kept on this host only"
    if w.backup_container_url:
        with open(final, "rb") as f:
            r = httpx.put(f"{w.backup_container_url}/{name}", content=f, timeout=600,
                          headers={"Authorization": f"Bearer {azure.token('https://storage.azure.com/')}", "x-ms-version": "2023-11-03",
                                   "x-ms-blob-type": "BlockBlob", "Content-Length": str(final.stat().st_size), "If-None-Match": "*"})
        r.raise_for_status()
        detail = "copied to blob storage"
    for old in sorted(folder.glob(f"{database}-*.pcbak"))[:-w.backup_keep]:
        old.unlink()
    return {"file": name, "bytes": final.stat().st_size, "sha256": digest, "detail": detail, "state": state}


def fetch(w: WorkerSettings, name: str) -> Path:
    """The off-server copy, into this server's backup folder under another name, so it never replaces the local one."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.pcbak", name):
        raise ValueError("not a backup's name")
    to = Path(w.backup_dir) / f"fetched-{name}"
    with httpx.stream("GET", f"{w.backup_container_url}/{name}", timeout=600, headers={"Authorization": f"Bearer {azure.token('https://storage.azure.com/')}", "x-ms-version": "2023-11-03"}) as r:
        r.raise_for_status()
        with open(os.open(to, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "wb") as f:
            for piece in r.iter_bytes():
                f.write(piece)
    return to


def restore(w: WorkerSettings, file: Path, database: str) -> None:
    """Connects through the always-present "postgres" database, so it also works on a new server that has nothing yet."""
    with _on(w.owner_url, "postgres", autocommit=True) as conn:
        conn.execute(sql.SQL("create database {}").format(sql.Identifier(database)))     # fails if it exists: never restores over anything
    p = subprocess.Popen(["pg_restore", "--no-owner", "--exit-on-error", f"--dbname={database}"], stdin=subprocess.PIPE, env=_env(w.owner_url, database))
    failure: list[Exception] = []

    def feed():
        try:
            with open(file, "rb") as f:
                decrypt(f, p.stdin, base64.b64decode(w.backup_key))
        except (ValueError, OSError) as e:
            failure.append(e)
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass
    t = threading.Thread(target=feed)
    t.start()
    code = p.wait()
    t.join()
    if failure or code != 0:
        with _on(w.owner_url, "postgres", autocommit=True) as conn:
            conn.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(database)))
        raise failure[0] if failure and isinstance(failure[0], ValueError) else RuntimeError("pg_restore failed")


def tell_devices(w: WorkerSettings, database: str) -> None:
    """Devices may hold confirmed changes that are newer than the backup. This moment, which every pull returns, tells
    them that the server went back in time, so they compare everything and send what is missing."""
    with _on(w.owner_url, database, autocommit=True) as conn:
        if conn.execute("select to_regclass('public.sync_heads') is not null and to_regclass('public.settings') is not null").fetchone()[0]:
            conn.execute("""insert into settings (key, value) values ('restored_at', to_jsonb(now())) on conflict (key) do update
                            set value = excluded.value, updated_at = now()""")


def drill(w: WorkerSettings, database: str) -> dict:
    """A fresh backup, restored for real, and compared table by table with what was backed up. With off-server storage, it's
    the copy there that is downloaded and restored: the one that matters when this server is gone."""
    made = backup(w, database)
    scratch = f"drill_{secrets.token_hex(6)}"
    copy = fetch(w, made["file"]) if w.backup_container_url else None
    try:
        restore(w, copy or Path(w.backup_dir) / made["file"], scratch)
    finally:
        if copy:
            copy.unlink()
    try:
        with _on(w.owner_url, scratch) as conn:
            restored = fingerprint(conn)
            canaries = conn.execute("select id, body from canaries").fetchall() if "public.canaries" in restored else []
    finally:
        with _on(w.owner_url, "postgres", autocommit=True) as conn:
            conn.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(scratch)))
    wrong = [t for t in made["state"].keys() | restored.keys() if made["state"].get(t) != restored.get(t)]
    if wrong:
        raise RuntimeError("restored data differs in: " + ", ".join(sorted(wrong)))
    rows = sum(v[0] for v in restored.values())
    return {**made, "canaries": canaries, "detail": f"{len(restored)} tables, {rows} rows identical{' (off-server copy)' if copy else ''}" if restored else "empty database: nothing to compare"}


if __name__ == "__main__":
    conf = WorkerSettings()
    match sys.argv[1:]:
        case ["backup", name]:
            print({k: v for k, v in backup(conf, name).items() if k != "state"})
        case ["drill", name]:
            print(drill(conf, name)["detail"])
        case ["fetch", name]:
            print(fetch(conf, name))
        case ["restore", path, name]:
            restore(conf, Path(path), name)
            tell_devices(conf, name)
            print("restored into", name)
        case _:
            sys.exit(__doc__)
