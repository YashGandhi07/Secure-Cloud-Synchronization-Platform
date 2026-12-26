"""What connected applications use: configuration, consent, synchronisation, and reporting telemetry."""
import asyncio
import base64
import binascii
import hashlib
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import Field

from . import db, objects
from . import security as sec
from .config import settings
from .deps import SIGNED_IN, Caller, app_credential, identify
from .routes_auth import Body

router = APIRouter(prefix="/v1", tags=["applications"])
VERSION = r"^\d{1,5}\.\d{1,5}\.\d{1,5}$"
MAX_ITEM, MAX_ITEMS, KEEP_VERSIONS = 48 * 1024, 2000, 10
FORBIDDEN_KINDS = {"pan", "card_number", "cvv", "cvc", "pin", "password", "bank_password"}


def parts(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


@router.get("/apps/{app}/config")
def config(app: str, version: str = Query(pattern=VERSION), install: str = Query("", max_length=64)):
    """Public: no account needed, nothing personal returned. `install` is a random id the app makes up; it only picks
    a rollout bucket and is not stored. An older app keeps working unless it is below min_version."""
    with db.tx() as c:
        a = c.execute("select * from apps where id = %s", (app,)).fetchone()
        flags = c.execute("select * from flags where app = %s", (app,)).fetchall()
        notice = c.execute("select value from settings where key = 'maintenance_notice'").fetchone()["value"]
    if not a:
        raise HTTPException(404, "No such application.")

    def on(f: dict) -> bool:
        bucket = int(hashlib.sha256(f"{app}:{f['key']}:{install}".encode()).hexdigest()[:8], 16) % 100
        return f["enabled"] and parts(version) >= parts(f["min_version"]) and bucket < f["rollout"]
    return {"app": app, "supported": parts(version) >= parts(a["min_version"]), "min_version": a["min_version"],
            "latest_version": a["latest_version"], "config": a["config"], "flags": {f["key"]: on(f) for f in flags}, "notice": notice}


# --- Consent -----------------------------------------------------------------------------------------------------

class Consent(Body):
    policy_version: str = Field(min_length=1, max_length=40)


def _sync_app(c: Caller, app: str) -> dict:
    row = c.db.execute("select * from apps where id = %s", (app,)).fetchone()
    if not row or row["sync_mode"] == "none":
        raise HTTPException(404, "This application doesn't synchronise.")
    return row


@router.put("/me/consents/{app}")
def grant(app: str, body: Consent, c: Caller = SIGNED_IN):
    _sync_app(c, app)
    row = c.db.execute("""insert into consents (user_id, app, policy_version) values (%s, %s, %s) on conflict (user_id, app) do update set
                          policy_version = excluded.policy_version, granted_at = case when consents.revoked_at is null then consents.granted_at else now() end,
                          revoked_at = null returning granted_at""", (c.user["id"], app, body.policy_version)).fetchone()
    sec.event("sync_consent_given", c.user["id"], detail={"app": app})
    # A different time than a device remembers means the server's copy was erased in between: it must send everything again.
    return {"app": app, "syncing": True, "granted_at": row["granted_at"]}


@router.delete("/me/consents/{app}", status_code=204)
def withdraw(app: str, c: Caller = SIGNED_IN):
    """Stops synchronisation and erases the server's copy. The device keeps its own."""
    c.db.execute("update consents set revoked_at = now() where app = %s and revoked_at is null", (app,))
    c.db.execute("delete from sync_items where app = %s", (app,))
    c.db.execute("delete from blobs where app = %s", (app,))
    sec.event("sync_consent_withdrawn", c.user["id"], detail={"app": app})


def _who(authorization: str = Header("")):
    return identify(authorization)[0]["id"]             # holds no database connection while a pull waits


# --- Synchronisation ----------------------------------------------------------------------------------------------

Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Change(Body):
    id: uuid.UUID
    kind: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    base_version: int = Field(ge=0)                                  # the version last seen; 0 creates
    body: str | None = Field(None, max_length=MAX_ITEM * 4 // 3 + 4)  # base64; null deletes
    blobs: list[Sha] = Field([], max_length=64)                      # file contents this item needs, uploaded beforehand


class Push(Body):
    changes: list[Change] = Field(min_length=1, max_length=50)


def _consented(conn, app: str) -> None:
    if not conn.execute("select 1 from consents where app = %s and revoked_at is null", (app,)).fetchone():
        raise HTTPException(403, "Synchronisation is off for this application. Turn it on first.")


def _decode(app: dict, change: Change) -> bytes | None:
    if change.kind in FORBIDDEN_KINDS:
        raise HTTPException(422, "Payment credentials and passwords are never stored.")
    if change.body is None:
        return None
    try:
        blob = base64.b64decode(change.body, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "body must be base64.") from None
    if len(blob) > MAX_ITEM:
        raise HTTPException(422, "Item too large.")
    if app["sync_mode"] == "encrypted":
        # The server can't prove a blob is ciphertext, but it can refuse what plainly isn't.
        if len(blob) < 28:
            raise HTTPException(422, "Too short to be AES-GCM ciphertext.")
        try:
            blob.decode("utf-8")
        except UnicodeDecodeError:
            return blob
        raise HTTPException(422, "This application only accepts data encrypted on the device.")
    try:
        json.loads(blob)
    except ValueError:
        raise HTTPException(422, "body must be JSON.") from None
    return blob


def _item(r: dict) -> dict:
    return {"id": r["id"], "kind": r["kind"], "version": r["version"], "deleted": r["deleted"], "blobs": r["blobs"], "updated_at": r["updated_at"],
            "body": base64.b64encode(r["body"]).decode() if r["body"] is not None else None}


@router.post("/sync/{app}")
def push(app: str, body: Push, c: Caller = SIGNED_IN):
    """Applies each change whose base_version is current. Others come back as conflicts with the server's copy, so the
    device can merge and send again: nothing is ever overwritten silently. Sending the same change twice is harmless."""
    sec.limit("sync", str(c.user["id"]), 300, 60)
    a = _sync_app(c, app)
    _consented(c.db, app)
    blobs = [_decode(a, ch) for ch in body.changes]
    uid = c.user["id"]
    # Locking the head row orders this person's writers, so a cursor can never skip a change that commits late.
    c.db.execute("insert into sync_heads (user_id, app) values (%s, %s) on conflict do nothing", (uid, app))
    head = c.db.execute("select head from sync_heads where user_id = %s and app = %s for update", (uid, app)).fetchone()["head"]
    count = c.db.execute("select count(*) as n from sync_items where app = %s and not deleted", (app,)).fetchone()["n"]
    applied, conflicts = [], []
    for ch, blob in zip(body.changes, blobs, strict=True):
        cur = c.db.execute("select * from sync_items where user_id = %s and app = %s and id = %s", (uid, app, ch.id)).fetchone()
        version = cur["version"] if cur else 0
        same = cur and cur["kind"] == ch.kind and cur["blobs"] == ch.blobs and (bytes(cur["body"]) if cur["body"] is not None else None) == blob
        if version != ch.base_version:
            (applied if same else conflicts).append(_item(cur) if cur else {"id": ch.id, "version": 0, "deleted": True, "blobs": [], "body": None})
            continue
        if ch.blobs:
            have = c.db.execute("select count(*) as n from blobs where app = %s and sha256 = any(%s)", (app, ch.blobs)).fetchone()["n"]
            if blob is None or have != len(set(ch.blobs)):
                raise HTTPException(422, "Upload the file contents first.")
        if blob is not None and (cur is None or cur["deleted"]):
            count += 1
            if count > MAX_ITEMS:
                raise HTTPException(422, "Storage limit reached.")
        head += 1
        if cur:
            c.db.execute("""insert into sync_history select user_id, app, id, version, kind, body, blobs, updated_at from sync_items
                            where user_id = %s and app = %s and id = %s and not deleted""", (uid, app, ch.id))
            c.db.execute("delete from sync_history where user_id = %s and app = %s and id = %s and version <= %s", (uid, app, ch.id, version - KEEP_VERSIONS))
        applied.append(_item(c.db.execute(
            """insert into sync_items (user_id, app, id, kind, body, version, seq, deleted, blobs) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               on conflict (user_id, app, id) do update set kind = excluded.kind, body = excluded.body, version = excluded.version,
               seq = excluded.seq, deleted = excluded.deleted, blobs = excluded.blobs, updated_at = now() returning *""",
            (uid, app, ch.id, ch.kind, blob, version + 1, head, blob is None, ch.blobs)).fetchone()))
    c.db.execute("update sync_heads set head = %s, updated_at = now() where user_id = %s and app = %s", (head, uid, app))
    _count(c.db, app, applied=len(applied), conflict=len(conflicts))
    return {"applied": applied, "conflicts": conflicts, "cursor": head}


def _count(conn, app: str, **outcomes: int) -> None:
    """Totals per minute and application, never per person: enough to notice trouble. Sorted, so writers can't deadlock."""
    for outcome, n in sorted(outcomes.items()):
        if n:
            conn.execute("""insert into sync_stats as s values (date_trunc('minute', now()), %s, %s, %s)
                            on conflict (minute, app, outcome) do update set count = s.count + excluded.count""", (app, outcome, n))


class SyncReport(Body):
    failure: str = Field(pattern="^(offline|refused|storage|decrypt|other)$")


@router.post("/sync/{app}/report", status_code=202)
def report_failure(app: str, body: SyncReport, c: Caller = SIGNED_IN):
    """A device saying that synchronisation failed there, by kind only: the portal shows it, without whose device it was."""
    sec.limit("sync-report", str(c.user["id"]), 20, 600)
    _sync_app(c, app)
    _count(c.db, app, **{f"device_{body.failure}": 1})
    return {"stored": 1}


@router.get("/sync/{app}/items/{item_id}/versions")
def versions(app: str, item_id: uuid.UUID, c: Caller = SIGNED_IN):
    """Earlier versions, newest first. To restore one, push its body again on top of the current version."""
    _consented(c.db, app)
    return [_item({**r, "deleted": False}) for r in c.db.execute("select * from sync_history where app = %s and id = %s order by version desc", (app, item_id))]


# --- File contents -------------------------------------------------------------------------------------------------

@router.put("/files/{app}/{sha256}", status_code=201)
async def upload(app: str, sha256: Sha, request: Request, user_id=Depends(_who)):
    """One piece of a file, named by the hash of the bytes sent (where devices encrypt: of the ciphertext). Uploading it twice is
    harmless, so an interrupted upload simply starts again."""
    return await asyncio.to_thread(_store, app, sha256, await request.body(), user_id)


def _store(app: str, sha256: str, data: bytes, user_id) -> dict:
    sec.limit("files", str(user_id), 300, 60)
    if not data or hashlib.sha256(data).hexdigest() != sha256:
        raise HTTPException(422, "The contents don't match their hash.")
    with db.tx(user_id=user_id) as c:
        _consented(c, app)
        if c.execute("select sync_mode from apps where id = %s", (app,)).fetchone()["sync_mode"] == "encrypted":
            try:
                data.decode("utf-8")
                raise HTTPException(422, "This application only accepts data encrypted on the device.")
            except UnicodeDecodeError:
                pass
        c.execute("select 1 from users where id = %s for update", (user_id,))       # one writer at a time, so the quota is exact
        if c.execute("select 1 from blobs where app = %s and sha256 = %s", (app, sha256)).fetchone():
            return {"stored": False}
        used = c.execute("select coalesce(sum(bytes), 0) as n from blobs").fetchone()["n"]
        if used + len(data) > settings().user_quota_mb * 1_000_000:
            raise HTTPException(413, "Your storage is full.")
        row = c.execute("insert into blobs (user_id, app, sha256, bytes) values (%s, %s, %s, %s) returning object", (user_id, app, sha256, len(data))).fetchone()
        objects.put(row["object"], data)         # before the commit: a failure here leaves no row pointing at nothing
    return {"stored": True}


@router.get("/files/{app}/{sha256}")
def download(app: str, sha256: Sha, c: Caller = SIGNED_IN):
    _consented(c.db, app)
    row = c.db.execute("select object from blobs where app = %s and sha256 = %s", (app, sha256)).fetchone()
    if not row:
        raise HTTPException(404, "No such file.")
    return Response(objects.get(row["object"]), media_type="application/octet-stream")


def _changes(user_id, app: str, since: int) -> dict:
    with db.tx(user_id=user_id) as c:
        _consented(c, app)
        rows = c.execute("select * from sync_items where app = %s and seq > %s order by seq limit 200", (app, since)).fetchall()
        restored = c.execute("select value from settings where key = 'restored_at'").fetchone()
    return {"changes": [_item(r) for r in rows], "cursor": rows[-1]["seq"] if rows else since, "more": len(rows) == 200, "restored_at": restored and restored["value"]}


@router.get("/sync/{app}")
async def pull(app: str, since: int = Query(0, ge=0), wait: int = Query(0, ge=0, le=25), user_id=Depends(_who)):
    """Changes after a cursor. With `wait`, holds the request until something changes: near-real-time without a push service."""
    await asyncio.to_thread(sec.limit, "sync", str(user_id), 300, 60)
    end = asyncio.get_running_loop().time() + wait
    while True:
        found = await asyncio.to_thread(_changes, user_id, app, since)
        if found["changes"] or asyncio.get_running_loop().time() >= end:
            return found
        await asyncio.sleep(1)


# --- Reports from applications ------------------------------------------------------------------------------------

class Metrics(Body):
    source: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,62}$")
    at: datetime
    values: dict[str, float] = Field(min_length=1, max_length=40)


@router.post("/ingest/metrics", status_code=202)
def ingest_metrics(body: Metrics, app: str = app_credential("metrics")):
    now = datetime.now(timezone.utc)
    if body.at.tzinfo is None or not now - timedelta(hours=24) < body.at < now + timedelta(minutes=2):
        raise HTTPException(422, "Readings must carry a time zone and be from the last 24 hours.")
    if any(not math.isfinite(v) or abs(v) > 1e18 or len(k) > 64 for k, v in body.values.items()):
        raise HTTPException(422, "Implausible value.")
    with db.tx() as c:
        owner = c.execute("""insert into sources (id, app) values (%s, %s) on conflict (id) do update
                             set last_seen = case when sources.app = excluded.app then now() else sources.last_seen end returning app""", (body.source, app)).fetchone()
        if owner["app"] != app:
            raise HTTPException(403, "That source belongs to another application.")
        with c.cursor() as cur:
            cur.executemany("insert into metrics (source, name, at, value) values (%s, %s, %s, %s) on conflict do nothing",
                            [(body.source, k, body.at, v) for k, v in body.values.items()])
    return {"stored": len(body.values)}


class ErrorLog(Body):
    level: str = Field(pattern="^(warning|error|critical)$")
    message: str = Field(min_length=1, max_length=2000)
    trace_id: str | None = Field(None, pattern="^[0-9a-f]{32}$")


@router.post("/ingest/errors", status_code=202)
def ingest_error(body: ErrorLog, app: str = app_credential("errors")):
    sec.limit("errors", app, 300, 60)
    with db.tx() as c:
        c.execute("insert into error_logs (app, level, message, trace_id) values (%s, %s, %s, %s)", (app, body.level, body.message, body.trace_id))
    return {"stored": 1}


class Integrity(Body):
    scenario: str = Field(max_length=80)
    build: str = Field(max_length=80)
    verdict: str = Field(max_length=40)
    record: dict


@router.post("/ingest/integrity", status_code=202)
def ingest_integrity(body: Integrity, app: str = app_credential("integrity")):
    raw = json.dumps(body.record, sort_keys=True, separators=(",", ":")).encode()
    with db.tx() as c:
        row = c.execute("""insert into integrity_reports (sha256, scenario, build, verdict, record) values (%s, %s, %s, %s, %s)
                           on conflict do nothing returning id""", (hashlib.sha256(raw).hexdigest(), body.scenario, body.build, body.verdict, Jsonb(body.record))).fetchone()
    return {"stored": 1 if row else 0}


# --- Independent verification --------------------------------------------------------------------------------------

@router.post("/verify/canaries", status_code=201)
async def new_canary(request: Request, app: str = app_credential("verify")):
    """Stores bytes the verifier chose, in the database and in object storage. The verifier keeps its own copy: nothing
    this platform says about them has to be believed."""
    return await asyncio.to_thread(_new_canary, app, await request.body())


def _new_canary(app: str, data: bytes) -> dict:
    if not 1 <= len(data) <= 65536:
        raise HTTPException(422, "Between 1 byte and 64 KB.")
    with db.tx() as c:
        old = c.execute("delete from canaries where app = %s and id not in (select id from canaries where app = %s order by created_at desc limit 49) returning id", (app, app)).fetchall()
        row = c.execute("insert into canaries (app, body) values (%s, %s) returning id, object, created_at", (app, data)).fetchone()
        objects.put(row["object"], data)
    return {"id": row["id"], "created_at": row["created_at"], "expired": [o["id"] for o in old]}


@router.get("/verify/canaries/{canary}/{place}")
def read_canary(canary: uuid.UUID, place: str, app: str = app_credential("verify")):
    """`database` or `objects`: the live copies. `restored`: read out of the most recent restore drill that contained it."""
    with db.tx() as c:
        row = c.execute("select body, object from canaries where id = %s and app = %s", (canary, app)).fetchone()
        restored = row and c.execute("""select r.body, b.id, b.started_at from restored_canaries r join backups b on b.id = r.backup_id
                                        where canary = %s order by b.id desc limit 1""", (canary,)).fetchone()
    if not row or place not in ("database", "objects", "restored") or (place == "restored" and not restored):
        raise HTTPException(404, "Not there (yet).")
    if place == "restored":
        return Response(bytes(restored["body"]), media_type="application/octet-stream", headers={"X-Drill": str(restored["id"]), "X-Drill-At": restored["started_at"].isoformat()})
    return Response(bytes(row["body"]) if place == "database" else objects.get(row["object"]), media_type="application/octet-stream")


@router.post("/verify/drill", status_code=202)
def ask_for_drill(app: str = app_credential("verify")):
    sec.limit("drill", app, 6, 3600)
    with db.tx() as c:
        c.execute("insert into settings (key, value) values ('request_drill', 'true') on conflict (key) do update set updated_at = now()")
    return {"requested": True}


class Deployment(Body):
    version: str = Field(max_length=80)
    status: str = Field(pattern="^(deployed|failed|rolled_back)$")
    detail: str = Field("", max_length=500)


@router.post("/ingest/deployments", status_code=202)
def ingest_deployment(body: Deployment, app: str = app_credential("deployments")):
    with db.tx() as c:
        c.execute("insert into deployments (app, version, status, detail) values (%s, %s, %s, %s)", (app, body.version, body.status, body.detail))
    return {"stored": 1}
