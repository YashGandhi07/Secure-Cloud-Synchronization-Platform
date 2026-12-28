"""Runs against a local Supabase (scripts/dev.sh up): the same PostgreSQL, Auth, Storage, Realtime and Edge Functions as online."""
import base64
import hashlib
import hmac
import json
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "clients/python"), str(ROOT / "tests")]


def _stack() -> dict:
    out = subprocess.run([ROOT / "scripts/supabase.sh", "status", "-o", "json"], capture_output=True, text=True, check=True, cwd=ROOT).stdout
    return json.loads(out[out.index("{"):])


STACK = _stack()
URL, KEY, SECRET, DB = STACK["API_URL"], STACK.get("PUBLISHABLE_KEY") or STACK["ANON_KEY"], STACK.get("SECRET_KEY") or STACK["SERVICE_ROLE_KEY"], STACK["DB_URL"]
assert "127.0.0.1" in URL and "127.0.0.1" in DB, "these tests erase data: never against a real project"
PASSWORD = "correct-horse-battery"


class Answer:
    def __init__(self, status, data, headers):
        self.status, self.data, self.headers = status, data, headers

    @property
    def json(self):
        return json.loads(self.data) if self.data else None


def http(method, path, body=None, token=None, key=KEY, raw=None, headers=()):
    h = {"apikey": key, "Content-Type": "application/json", **dict(headers)}
    if token:
        h["Authorization"] = f"Bearer {token}"
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + path, data, h, method=method), timeout=40) as r:
            return Answer(r.status, r.read(), r.headers)
    except urllib.error.HTTPError as e:
        with e:
            return Answer(e.code, e.read(), e.headers)


def as_server(method, path, body=None):
    return http(method, path, body, token=None if SECRET.startswith("sb_") else SECRET, key=SECRET)


def totp(secret, at=None):
    counter = struct.pack(">Q", int(at or time.time()) // 30)
    d = hmac.new(base64.b32decode(secret + "=" * (-len(secret) % 8)), counter, hashlib.sha1).digest()
    o = d[-1] & 15
    return f"{(struct.unpack('>I', d[o:o + 4])[0] & 0x7FFFFFFF) % 10**6:06d}"


def plain(value):
    return base64.b64encode(json.dumps(value).encode()).decode()


def change(body, id=None, base=0, kind="setting", blobs=()):
    return {"id": id or str(uuid.uuid4()), "kind": kind, "base_version": base, "body": body, "blobs": list(blobs)}


class Person:
    def __init__(self, email):
        self.email, self.secret, self.recovery = email, None, []
        for _ in range(60):                                       # a test before this one may have killed a part that is still starting
            r = as_server("POST", "/auth/v1/admin/users", {"email": email, "password": PASSWORD, "email_confirm": True})
            if r.status < 500:
                break
            time.sleep(0.5)
        self.id = r.json["id"]
        self.login()

    def login(self, password=PASSWORD):
        r = http("POST", "/auth/v1/token?grant_type=password", {"email": self.email, "password": password})
        if r.status == 200:
            self.token, self.refresh = r.json["access_token"], r.json["refresh_token"]
        return r

    def __call__(self, method, path, body=None, **kw):
        return http(method, path, body, token=self.token, **kw)

    def rpc(self, name, /, **args):
        return self("POST", f"/rest/v1/rpc/{name}", args)

    def push(self, app, *changes):
        return self.rpc("sync_push", app=app, changes=list(changes))

    def pull(self, app="northflint", since=0):
        return self.rpc("sync_pull", app=app, since=since)

    def prove(self):
        factor = self("GET", "/auth/v1/user").json["factors"][0]["id"]
        for _ in range(3):
            challenge = self("POST", f"/auth/v1/factors/{factor}/challenge", {}).json["id"]
            r = self("POST", f"/auth/v1/factors/{factor}/verify", {"challenge_id": challenge, "code": totp(self.secret)})
            if r.status == 200:
                self.token, self.refresh = r.json["access_token"], r.json["refresh_token"]
                return r
            time.sleep(2)
        return r

    def second_factor(self):
        f = self("POST", "/auth/v1/factors", {"factor_type": "totp", "friendly_name": "test"}).json
        self.secret = f["totp"]["secret"]
        assert self.prove().status == 200
        self.recovery = self.rpc("recovery_codes_new").json


def acting(conn, p, **claims):
    """Makes a direct connection act as this person, as the web API does, for what has to happen inside one transaction."""
    payload = p.token.split(".")[1]
    conn.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({**json.loads(base64.urlsafe_b64decode(payload + "==")), **claims}),))
    conn.execute("set role authenticated")
    return conn


@pytest.fixture
def owner():
    with psycopg.connect(DB, autocommit=True) as conn:
        yield conn


@pytest.fixture(autouse=True)
def clean(owner):
    for attempt in range(5):
        try:
            return empty(owner)
        except psycopg.errors.DeadlockDetected:                  # emptying a table needs it alone, and the job of the minute reads several
            if attempt == 4:
                raise


def empty(owner):
    owner.execute("delete from auth.users")
    owner.execute("""truncate cloud.security_events, cloud.audit_log, cloud.rate_limits, cloud.flags, cloud.app_credentials, cloud.sync_stats, cloud.sources, cloud.metrics, cloud.incidents, cloud.breaches, cloud.error_logs,
                     cloud.calls, cloud.request_stats, cloud.canaries, cloud.restored_canaries, cloud.backups, cloud.deployments, cloud.integrity_reports,
                     cloud.codes, cloud.feedback, cloud.usage_days cascade""")
    owner.execute("delete from cloud.settings where key not in ('plan', 'maintenance_notice')")
    owner.execute("insert into cloud.apps (id, name, sync_mode) values ('sealed', 'Sealed', 'encrypted') on conflict do nothing")


@pytest.fixture
def person():
    return lambda name="ana": Person(f"{name}-{uuid.uuid4().hex[:8]}@example.org")


@pytest.fixture
def ana(person):
    p = person()
    for app in ("northflint", "sealed"):
        assert p.rpc("consent_give", app=app, policy_version="2026-12").status == 200
    return p


@pytest.fixture
def boss(person, owner):
    p = person("boss")
    owner.execute("insert into cloud.admins (user_id) values (%s)", (p.id,))
    p.second_factor()
    p.admin = lambda what, **args: p.rpc("admin", what=what, args=args)
    return p


@pytest.fixture
def credential(owner):
    def make(app, *scopes):
        return owner.execute("select cloud.new_credential(%s, 'test', %s) ->> 'secret'", (app, list(scopes))).fetchone()[0]
    return make


def api(method, path, token=None, body=None, raw=None):
    return http(method, f"/functions/v1/api{path}", body, token=token, raw=raw)
