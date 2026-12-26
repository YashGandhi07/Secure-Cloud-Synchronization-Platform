"""Offline-first synchronisation for Python applications. Standard library only.

    cloud = Cloud("https://...", "northflint", Path("~/.myapp").expanduser())
    cloud.sign_in(email, password); cloud.allow_sync("2026-12")     # the person's explicit choice
    cloud.put("theme", {"dark": True})                              # saved locally at once, also with no network
    cloud.sync()                                                    # or cloud.start() to keep in step in the background

Local data is always usable. A change is marked sent only after the server confirms it. When two devices changed the
same item, dictionaries merge field by field; anything else keeps this device's value, and the other one stays in the
server's version history. If the server had to be restored from a backup, devices notice and send what it lost."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

PIECE = 4_000_000
NAMESPACE = uuid.UUID("6f0d1c1e-3f0e-4c62-9a51-0f6f6b1f7a10")


class CloudError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Offline(CloudError):
    def __init__(self) -> None:
        super().__init__(0, "The cloud can't be reached; changes are kept and will be sent later.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any) -> None:
        return None


def merge(base: Any, mine: Any, theirs: Any) -> Any:
    if mine == theirs or theirs == base:
        return mine
    if mine == base:
        return theirs
    if isinstance(mine, dict) and isinstance(theirs, dict):
        old, gone, out = base if isinstance(base, dict) else {}, object(), {}
        for k in {**theirs, **mine}:
            b, m, t = old.get(k, gone), mine.get(k, gone), theirs.get(k, gone)
            if m == b:
                v = t
            elif t == b:
                v = m
            elif gone in (m, t):
                v = t if m is gone else m                       # one side deleted what the other edited: keep the edit
            else:
                v = merge(None if b is gone else b, m, t)
            if v is not gone:
                out[k] = v
        return out
    return mine


class Cloud:
    def __init__(self, url: str, app: str, folder: Path, merge: Callable[[Any, Any, Any], Any] = merge) -> None:
        if not url.startswith("https://") and not url.startswith(("http://127.0.0.1:", "http://localhost:")):
            raise ValueError("the cloud address must use https")
        self.url, self.app, self.merge = url.rstrip("/"), app, merge
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.pieces = folder / "pieces"
        self.pieces.mkdir(exist_ok=True, mode=0o700)
        path = folder / "sync.db"
        os.close(os.open(path, os.O_CREAT, 0o600))
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.lock, self.syncing, self.stopping = threading.RLock(), threading.Lock(), threading.Event()
        self.access: str | None = None
        self.held = 0                                            # changes that only another device can send
        self._opener = urllib.request.build_opener(_NoRedirect())
        self.db.executescript("""
            pragma journal_mode = wal; pragma synchronous = full;
            create table if not exists items (id text primary key, name text not null, kind text not null, value text, version int not null default 0,
              base text, dirty int not null default 0, edit int not null default 0, blobs text not null default '[]');
            create table if not exists state (key text primary key, value text);""")
        if "was" not in [r[1] for r in self.db.execute("pragma table_info(items)")]:
            self.db.execute("alter table items add column was int not null default 0")      # the version held before the server was restored

    # --- Account ---

    def sign_in(self, email: str, password: str, second_factor: str = "", device: str = "Python") -> bool:
        """False means a second factor is needed. The password is sent once and never kept."""
        r = self._send("POST", "/v1/auth/login", {"email": email, "password": password, "second_factor": second_factor, "device_name": device})
        if r.get("second_factor_required"):
            return False
        self._keep(r)
        return True

    def allow_sync(self, policy_version: str) -> None:
        """Records the person's consent. Call it only after they have actually agreed."""
        granted = self._call("PUT", f"/v1/me/consents/{self.app}", {"policy_version": policy_version})["granted_at"]
        if self._get("granted") not in (None, granted):         # it was off in between, so the server's copy was erased
            self._forget_server()
        self._set("granted", granted)

    def stop_sync(self) -> None:
        """Withdraws consent; the server erases its copy. Local data stays and counts as unsent."""
        self._call("DELETE", f"/v1/me/consents/{self.app}")
        self._forget_server()

    def _forget_server(self) -> None:
        with self.lock:
            self.db.execute("delete from state where key like 'uploaded:%'")
            self.db.execute("update items set version = 0, base = null, dirty = value is not null, edit = edit + 1")
            self._set("cursor", "0")

    def _server_went_back(self, restored_at: str) -> None:
        """The server came back from a backup, so confirmed changes may be missing there. Everything here is compared again."""
        with self.lock:
            self.db.execute("begin immediate")
            self.db.execute("delete from state where key like 'uploaded:%'")
            self.db.execute("update items set was = max(was, version), version = 0, dirty = dirty or value is not null, edit = edit + 1")
            self._set("cursor", "0")
            self._set("restored", restored_at)
            self.db.execute("commit")

    def _keep(self, r: dict) -> None:
        self.access = r["access_token"]
        self._set("refresh", r["refresh_token"])

    # --- Local data ---

    def get(self, name: str, default: Any = None) -> Any:
        row = self.db.execute("select value from items where name = ?", (name,)).fetchone()
        return default if row is None or row[0] is None else json.loads(row[0])

    def names(self) -> list[str]:
        return [r[0] for r in self.db.execute("select name from items where value is not null order by name")]

    def put(self, name: str, value: Any, kind: str = "setting", _blobs: tuple = ()) -> None:
        self._write(name, kind, json.dumps(value, sort_keys=True), json.dumps(list(_blobs)))

    def delete(self, name: str) -> None:
        self._write(name, "deleted", None, "[]")

    def _write(self, name: str, kind: str, value: str | None, blobs: str) -> None:
        # The id comes from the name, so two devices that create "theme" offline are editing one item, not two.
        with self.lock:
            self.db.execute("""insert into items (id, name, kind, value, blobs, dirty, edit) values (?, ?, ?, ?, ?, 1, 1) on conflict (id) do update set
                kind = case when excluded.value is null then kind else excluded.kind end, value = excluded.value, blobs = excluded.blobs, dirty = 1, edit = edit + 1""",
                            (str(uuid.uuid5(NAMESPACE, f"{self.app}/{name}")), name, kind, value, blobs))

    def pending(self) -> int:
        return self.db.execute("select count(*) from items where dirty").fetchone()[0]

    # --- Files ---

    def put_file(self, name: str, path: Path) -> None:
        hashes, size = [], 0
        with open(path, "rb") as f:
            while piece := f.read(PIECE):
                h = hashlib.sha256(piece).hexdigest()
                self._save(h, piece)
                hashes.append(h)
                size += len(piece)
        self.put(name, {"file": Path(path).name, "size": size, "pieces": hashes}, "file", tuple(dict.fromkeys(hashes)))

    def get_file(self, name: str, to: Path) -> None:
        """Downloads what isn't here yet, checks every piece, then puts the whole file in place at once."""
        partial = to.with_name(f".{to.name}.partial")
        with open(partial, "wb") as out:
            for h in self.get(name)["pieces"]:
                if not (self.pieces / h).exists():
                    data = self._call("GET", f"/v1/files/{self.app}/{h}", raw=True)
                    if hashlib.sha256(data).hexdigest() != h:
                        raise CloudError(0, "A downloaded piece is damaged.")
                    self._save(h, data)
                out.write((self.pieces / h).read_bytes())
        partial.replace(to)

    def _save(self, h: str, data: bytes) -> None:
        partial = self.pieces / f".{h}.{threading.get_ident()}"
        partial.write_bytes(data)
        partial.replace(self.pieces / h)

    # --- Synchronisation ---

    def sync(self, wait: int = 0) -> dict:
        """Receives, merges and sends until both sides agree. Safe to interrupt anywhere and to call again."""
        with self.syncing:
            received, sent = self._pull(wait if self.pending() <= self.held else 0), 0
            for _ in range(20):
                n, conflicts = self._push()
                sent += n
                if not n and not conflicts:
                    break
            return {"received": received + self._pull(0), "sent": sent, "pending": self.pending()}

    def _pull(self, wait: int) -> int:
        count = 0
        while True:
            r = self._call("GET", f"/v1/sync/{self.app}?since={self._get('cursor') or 0}&wait={wait}", timeout=wait + 30)
            if (restored := r.get("restored_at")) and restored != self._get("restored"):
                if int(self._get("cursor") or 0):
                    self._server_went_back(restored)
                    wait = 0
                    continue
                self._set("restored", restored)
            with self.lock:
                self.db.execute("begin immediate")
                try:
                    for c in r["changes"]:
                        self._receive(c)
                    self._set("cursor", str(r["cursor"]))      # with the data, so a crash can't skip a change
                    self.db.execute("commit")
                except BaseException:
                    self.db.execute("rollback")
                    raise
            count, wait = count + len(r["changes"]), 0
            if not r["more"]:
                return count

    def _receive(self, c: dict) -> None:
        packed = json.loads(base64.b64decode(c["body"])) if c["body"] else None
        row = self.db.execute("select name, value, version, base, dirty, was from items where id = ?", (c["id"],)).fetchone()
        name = packed["name"] if packed else row[0] if row else ""
        theirs = json.dumps(packed["value"], sort_keys=True) if packed else None
        if row and c["version"] <= row[2]:
            return
        value, dirty, blobs = theirs, 0, c["blobs"]
        base, was = (row[3], row[5]) if row else (None, 0)
        older = was and c["version"] <= was                      # this device has seen a later version than the restored server offers
        if older and datetime.fromisoformat(c["updated_at"]) <= datetime.fromisoformat(self._get("restored")):
            if row[1] != theirs:                                 # straight from the backup: this device's copy, or deletion, is the newer one
                value, dirty, blobs = row[1], 1, self._blobs(c["id"]) if row[1] else []
        elif row and row[4] and row[1] != theirs:
            if older:
                base = None                                      # edited since the restore, on top of something old: neither side simply wins
            if theirs is None and row[1] == base:
                value = None
            elif theirs is None or row[1] is None:                 # an edit beats a deletion: nothing typed is ever lost
                value = row[1] if theirs is None else theirs
            else:
                value = json.dumps(self.merge(json.loads(base) if base else None, json.loads(row[1]), json.loads(theirs)), sort_keys=True)
            dirty = int(value != theirs)
            blobs = list(dict.fromkeys(json.loads(value)["pieces"])) if value and dirty and c["blobs"] else c["blobs"] if not dirty else self._blobs(c["id"])
        self.db.execute("""insert into items (id, name, kind, value, version, base, dirty, edit, blobs) values (?, ?, ?, ?, ?, ?, ?, 1, ?) on conflict (id) do update set
            kind = excluded.kind, value = excluded.value, version = excluded.version, base = excluded.base, dirty = excluded.dirty, edit = edit + 1, blobs = excluded.blobs, was = 0""",
                        (c["id"], name, c.get("kind", "setting"), value, c["version"], theirs, dirty, json.dumps(blobs)))

    def _blobs(self, item: str) -> list[str]:
        return json.loads(self.db.execute("select blobs from items where id = ?", (item,)).fetchone()[0])

    def _available(self, h: str) -> bool:
        """After a restore this device may know of a file it never opened. Only a device that has the contents can send them."""
        if self._get(f"uploaded:{h}") or (self.pieces / h).exists():
            return True
        try:
            data = self._call("GET", f"/v1/files/{self.app}/{h}", raw=True)
        except CloudError as e:
            if e.status == 404:
                return False
            raise
        self._save(h, data)
        return True

    def _push(self) -> tuple[int, int]:
        with self.lock:
            waiting = self.db.execute("select id, name, kind, value, version, edit, blobs from items where dirty").fetchall()
        rows, self.held = [], 0
        for r in waiting:
            if all(self._available(h) for h in json.loads(r[6])):
                rows.append(r)
            else:
                self.held += 1
            if len(rows) == 20:
                break
        if not rows:
            return 0, 0
        for r in rows:
            for h in json.loads(r[6]):
                if not self._get(f"uploaded:{h}"):
                    self._call("PUT", f"/v1/files/{self.app}/{h}", raw_body=(self.pieces / h).read_bytes())
                    self._set(f"uploaded:{h}", "1")
        try:
            r = self._call("POST", f"/v1/sync/{self.app}", {"changes": [
                {"id": i, "kind": kind, "base_version": version, "blobs": json.loads(blobs),
                 "body": None if value is None else base64.b64encode(json.dumps({"name": name, "value": json.loads(value)}, sort_keys=True).encode()).decode()}
                for i, name, kind, value, version, _, blobs in rows]})
        except CloudError as e:
            if e.status == 422:                                  # perhaps the server collected an old upload: send contents again
                self.db.execute("delete from state where key like 'uploaded:%'")
            raise
        edits = {row[0]: (row[5], row[3]) for row in rows}
        with self.lock:
            for a in r["applied"]:
                edit, value = edits[a["id"]]
                # An edit made while this was on its way stays marked unsent, now on top of the confirmed version.
                self.db.execute("update items set version = ?, base = ?, was = 0, dirty = (edit <> ?) where id = ? and version < ?", (a["version"], value, edit, a["id"], a["version"]))
            for c in r["conflicts"]:
                if c["version"] == 0:                            # the server no longer has it (sync was turned off elsewhere): create it again
                    self.db.execute("update items set version = 0, base = null where id = ?", (c["id"],))
                else:
                    self._receive(c)
        return len(r["applied"]), len(r["conflicts"])

    def start(self, on_change: Callable[[dict], None] = lambda _: None) -> threading.Thread:
        """Keeps in step in the background: other devices' changes arrive within seconds; failures back off to a minute."""
        def loop() -> None:
            pause = 1.0
            while not self.stopping.is_set():
                try:
                    r = self.sync(wait=20 if pause == 1.0 else 0)
                    pause = 1.0
                    if r["received"]:
                        on_change(r)
                    self.stopping.wait(0.2)
                except CloudError as e:
                    if not isinstance(e, Offline):
                        self._report("refused")
                    self.stopping.wait(pause)
                    pause = min(60.0, pause * 2)
        t = threading.Thread(target=loop, daemon=True, name="cloud-sync")
        t.start()
        return t

    def stop(self) -> None:
        self.stopping.set()

    def _report(self, failure: str) -> None:
        try:
            self._call("POST", f"/v1/sync/{self.app}/report", {"failure": failure})
        except CloudError:
            pass

    # --- Transport ---

    def _get(self, key: str) -> str | None:
        row = self.db.execute("select value from state where key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _set(self, key: str, value: str) -> None:
        self.db.execute("insert into state values (?, ?) on conflict (key) do update set value = excluded.value", (key, value))

    def _call(self, method: str, path: str, body: Any = None, **kw: Any) -> Any:
        if self.access:
            try:
                return self._send(method, path, body, self.access, **kw)
            except CloudError as e:
                if e.status != 401:
                    raise
        token = self._get("refresh")
        if not token:
            raise CloudError(401, "Sign in first.")
        self._keep(self._send("POST", "/v1/auth/refresh", {"refresh_token": token}))
        return self._send(method, path, body, self.access, **kw)

    def _send(self, method: str, path: str, body: Any = None, token: str | None = None, raw: bool = False, raw_body: bytes | None = None, timeout: float = 30) -> Any:
        headers = {"Content-Type": "application/json", "User-Agent": "personal-cloud-python/1"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = raw_body if raw_body is not None else None if body is None else json.dumps(body).encode()
        try:
            with self._opener.open(urllib.request.Request(self.url + path, data, headers, method=method), timeout=timeout) as r:
                answer = r.read()
        except urllib.error.HTTPError as e:
            with e:
                if e.code in (502, 503, 504):
                    raise Offline() from None
                try:
                    detail = json.loads(e.read())["detail"]
                except (ValueError, KeyError, TypeError):
                    detail = "Refused."
                raise CloudError(e.code, str(detail)) from None
        except (OSError, TimeoutError):
            raise Offline() from None
        return answer if raw else json.loads(answer) if answer else {}
