"""Thousands of random histories of one person's devices, each repeatable by its number:

    python tests/scenarios.py [--count 10000] [--first 0] [--jobs 8]        python tests/scenarios.py --only 4711

The real Python client talks to the real database functions of the local Supabase over a direct connection, which leaves out HTTP so that
ten thousand fit into minutes (tests/storm.py does the same over HTTP). In every history devices edit offline; requests get lost on the
way out or on the way back, arrive twice, or arrive again much later; the person edits while a request is under way; devices crash, also in
the middle of storing what they received, and start again from their files; files are replaced on several devices; sync is turned off and on. At the end all devices and the server must hold the same, every field ever written must exist, and no answer that
confirmed a version may be contradicted. A file is always one that somebody saved, never a mixture."""
import argparse
import hashlib
import json
import multiprocessing
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("CLIENT", str(ROOT / "clients/python")))       # scripts/mutants.py names a broken copy
import personal_cloud
from personal_cloud import Cloud, CloudError, Offline

personal_cloud.PIECE = 64                                        # so that small files have several pieces
DB = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"


class Died(BaseException):
    """The program is gone in the middle of its work."""


class Direct(Cloud):
    """The client, with a database connection in place of the network, and a seeded accident on every request."""

    def attach(self, conn, rng: random.Random, seen: Counter, late: list, stored: dict) -> "Direct":
        self.conn, self.rng, self.seen, self.late, self.access, self.calm = conn, rng, seen, late, "direct", False
        self.stored, self.type = stored, lambda: None
        return self

    def _receive(self, c):
        if not self.calm and self.rng.random() < 0.04:
            raise Died()
        super()._receive(c)

    def _send(self, method, path, body=None, token=None, raw=False, raw_body=None, timeout=30):
        name = path.removeprefix("/rest/v1/rpc/")
        if not self.calm and self.rng.random() < 0.12:
            self.seen["never left the device"] += 1
            raise Offline()
        answer = self._contents(method, path, raw_body) if method in ("PUT", "GET") else self._run(name, body)
        if name == "sync_push" and not self.calm and self.rng.random() < 0.15:
            self.seen["edited during a push"] += 1
            self.type()
        if name == "sync_push":
            self.late.append(body)
            if not self.calm and self.rng.random() < 0.1:
                self.seen["arrived twice"] += 1
                self._run(name, body)
        if not self.calm and self.rng.random() < 0.12:
            self.seen["answer lost"] += 1
            raise Offline()
        return answer

    def _contents(self, method, path, data):
        """What functions/files and the storage do: a piece counts once its contents have arrived."""
        self.conn.execute("reset role")
        try:
            if method == "PUT":
                h = path.rsplit("/", 1)[1]
                assert hashlib.sha256(data).hexdigest() == h
                self.conn.execute("""insert into cloud.blobs (user_id, app, sha256, bytes, ready) values ((current_setting('request.jwt.claims')::jsonb ->> 'sub')::uuid, %s, %s, %s, true)
                    on conflict do nothing""", (self.app, h, len(data)))
                self.stored[h] = data
                return {}
            person, stored = path.split("/")[-2:]
            return self.stored[self.conn.execute("select sha256 from cloud.blobs where user_id = %s and object = %s", (person, stored)).fetchone()[0]]
        finally:
            self.conn.execute("set role authenticated")

    def _run(self, name, args):
        names = list(args)
        call = f"select public.{name}({', '.join(f'{n} => %s' for n in names)})"
        try:
            return self.conn.execute(call, [Jsonb(v) if isinstance(v, (list, dict)) else v for v in args.values()]).fetchone()[0]
        except psycopg.Error as e:
            if (e.sqlstate or "").startswith("PT"):
                raise CloudError(int(e.sqlstate[2:]), e.diag.message_primary) from None
            raise


def scenario(conn, seed: int, folder: Path) -> Counter:
    rng, seen, late, written, stored, saved = random.Random(seed), Counter(), [], {}, {}, []
    person, session = uuid.UUID(int=rng.getrandbits(128), version=4), uuid.UUID(int=rng.getrandbits(128), version=4)
    conn.execute("insert into auth.users (id, email, aud, role) values (%s, %s, 'authenticated', 'authenticated')", (person, f"{person}@scenario.invalid"))
    conn.execute("insert into auth.sessions (id, user_id, created_at, aal) values (%s, %s, now(), 'aal1')", (session, person))
    conn.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"sub": str(person), "session_id": str(session), "role": "authenticated", "aal": "aal1"}),))
    conn.execute("set role authenticated")
    try:
        folders = [folder / str(n) for n in range(rng.randint(2, 4))]

        def start(f):
            return Direct("https://scenario.invalid", "key", "northflint", f).attach(conn, rng, seen, late, stored)
        devices = [start(f) for f in folders]
        for d in devices:
            d.calm = True
            d.allow_sync("scenario")
            d.calm = False

        def write(n, name, field, value):
            devices[n].put(name, {**(devices[n].get(name) or {}), field: value})
            written[name, field] = value
        for step in range(rng.randint(6, 24)):
            n = rng.randrange(len(devices))
            d, name = devices[n], f"item{rng.randrange(4)}"
            write(n, name, f"d{n}s{step}", step)
            tries = iter(range(100))
            d.type = lambda n=n, name=name, step=step, tries=tries: write(n, name, f"d{n}s{step}t{next(tries)}", step)
            if rng.random() < 0.2:
                d.put("gone", {"by": n}) if d.get("gone") is None else d.delete("gone")
            if rng.random() < 0.25:
                (folder / "in").write_bytes(rng.randbytes(rng.choice([50, 100, 200])))
                d.put_file("file", folder / "in")
                saved.append(d.get("file"))
                seen["files saved"] += 1
            if rng.random() < 0.45:
                try:
                    d.sync()
                except Offline:
                    pass
                except Died:
                    seen["crashed while receiving"] += 1
                    d.db.close()
                    d = devices[n] = start(folders[n])
            if rng.random() < 0.08:                          # the program dies; only its files are left
                seen["device crashed"] += 1
                d.db.close()
                devices[n] = start(folders[n])
            if late and rng.random() < 0.08:                 # a request that got stuck somewhere arrives long after its time
                seen["arrived late"] += 1
                devices[n]._run("sync_push", rng.choice(late))
            if rng.random() < 0.02:
                seen["sync off and on"] += 1
                devices[n].calm = True
                devices[n].stop_sync()
                late.clear()                                 # the person erased the server's copy: what was under way then isn't theirs any more
                for each in devices:
                    each.calm = True
                    each.allow_sync("scenario")
                    each.calm = False
        for d in devices:
            d.calm = True
        for _ in range(3):
            for d in devices:
                d.sync()
        copies = [{n: d.get(n) for n in d.names()} for d in devices]
        assert all(c == copies[0] for c in copies), "devices disagree"
        assert not any(d.pending() for d in devices), "something was never sent"
        missing = [w for w, step in written.items() if copies[0].get(w[0], {}).get(w[1]) != step]
        assert not missing, f"{len(missing)} edits vanished"
        assert not saved or copies[0]["file"] in saved, "a file nobody saved"
        fresh = start(folder / "fresh")                       # a new device sees the server's copy only
        fresh.calm = True
        fresh.allow_sync("scenario")
        fresh.sync()
        assert {n: fresh.get(n) for n in fresh.names()} == copies[0], "the server holds something else"
        if saved:
            fresh.get_file("file", folder / "out")
            assert (folder / "out").stat().st_size == copies[0]["file"]["size"], "a file has the wrong size"
        for d in [*devices, fresh]:
            d.db.close()
        seen.update(histories=1, edits=len(written), devices=len(devices))
        return seen
    finally:
        conn.execute("reset role")
        conn.execute("delete from auth.users where id = %s", (person,))
        conn.execute("delete from cloud.object_deletions where path like %s", (f"{person}/%",))       # nothing was really stored


def work(job: tuple[int, int, int]) -> tuple[Counter, list[str]]:
    first, end, step = job
    total, failed = Counter(), []
    with psycopg.connect(DB, autocommit=True) as conn:
        for seed in range(first, end, step):
            folder = Path(tempfile.mkdtemp(prefix="scenario-"))
            try:
                total += scenario(conn, seed, folder)
            except (AssertionError, CloudError, KeyError, psycopg.Error) as e:
                failed.append(f"{seed}: {type(e).__name__} {e}"[:200])
            finally:
                shutil.rmtree(folder)
    return total, failed


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--count", type=int, default=10000)
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--only", type=int)
    a = p.parse_args()
    first, count = (a.first, a.count) if a.only is None else (a.only, 1)
    started, total, failed = time.monotonic(), Counter(), []
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    with multiprocessing.Pool(min(a.jobs, count)) as pool:
        for t, f in pool.imap_unordered(work, [(first + j, first + count, min(a.jobs, count)) for j in range(min(a.jobs, count))]):
            total += t
            failed += f
    print(f"{commit}: histories {first} to {first + count - 1}, {time.monotonic() - started:.0f} s\n{dict(total)}\nfailed: {len(failed)}", *failed[:20], sep="\n")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
