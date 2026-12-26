"""Runs against a real PostgreSQL given by TEST_ADMIN_URL. The API connects as platform_api, exactly as deployed."""
import base64
import os
import re
import secrets
import tempfile
import time

import psycopg
import pyotp
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg import sql
from psycopg.conninfo import make_conninfo

ADMIN = os.environ["TEST_ADMIN_URL"]
API_PASSWORD = secrets.token_hex(16)
pem = Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
with psycopg.connect(ADMIN, autocommit=True) as c:
    c.execute("drop database if exists platform_test with (force)")
    c.execute("create database platform_test")
    if not c.execute("select 1 from pg_roles where rolname = 'platform_api'").fetchone():
        c.execute("create role platform_api login nosuperuser nobypassrls")
    c.execute(sql.SQL("alter role platform_api password {}").format(sql.Literal(API_PASSWORD)))
OWNER = make_conninfo(ADMIN, dbname="platform_test")
os.environ.update(PLATFORM_DATABASE_URL=make_conninfo(OWNER, user="platform_api", password=API_PASSWORD), PLATFORM_OWNER_URL=OWNER,
                  PLATFORM_SIGNING_KEY=base64.b64encode(pem).decode(), PLATFORM_DATA_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
                  PLATFORM_HMAC_KEY=secrets.token_hex(32), PLATFORM_BACKUP_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
                  PLATFORM_OBJECT_STORE=tempfile.mkdtemp(), PLATFORM_USER_QUOTA_MB="5", PLATFORM_BACKUP_DATABASES="platform_test", PLATFORM_ISSUER="https://test.invalid")

from fastapi.testclient import TestClient  # noqa: E402

from app import mail, manage, migrate  # noqa: E402
from app import security as sec  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "correct-horse-battery"
sent: list[tuple[str, str, str]] = []


@pytest.fixture(scope="session", autouse=True)
def schema():
    assert migrate.migrate(OWNER) == ["0001_initial.sql", "0002_disconnect_lyra.sql"]
    assert migrate.migrate(OWNER) == []
    with psycopg.connect(OWNER, autocommit=True) as conn:       # an application whose devices encrypt; none is connected today
        conn.execute("insert into apps (id, name, sync_mode) values ('sealed', 'Sealed', 'encrypted') on conflict do nothing")


@pytest.fixture
def owner():
    with psycopg.connect(OWNER, autocommit=True) as conn:
        yield conn


@pytest.fixture(autouse=True)
def clean(owner, monkeypatch):
    owner.execute("""truncate users, sessions, recovery_codes, email_codes, consents, sync_heads, sync_items, blobs, object_deletions, sync_stats, security_events, audit_log, rate_limits, flags, app_credentials,
                     sources, metrics, services, checks, incidents, notifications, error_logs, request_stats, canaries, restored_canaries, backups, deployments, integrity_reports, cost_snapshots, cloud_resources cascade""")
    owner.execute("update settings set value = 'true' where key = 'registration_open'")
    sent.clear()
    monkeypatch.setattr(mail, "configured", lambda: True)
    monkeypatch.setattr(mail, "send", lambda to, subject, body: sent.append((to, subject, body)))


@pytest.fixture(scope="session")
def http():
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


class Person:
    def __init__(self, http, email):
        self.http, self.email, self.secret, self.recovery = http, email, None, []

    def login(self, **extra):
        r = self.http.post("/v1/auth/login", json={"email": self.email, "password": PASSWORD, **extra})
        if r.status_code == 200 and "access_token" in r.json():
            self.access, self.refresh = r.json()["access_token"], r.json()["refresh_token"]
        return r

    def __call__(self, method, path, **kw):
        return self.http.request(method, path, headers={"Authorization": f"Bearer {self.access}"}, **kw)

    def second_factor(self):
        self.secret = self("POST", "/v1/me/mfa/setup", json={"password": PASSWORD}).json()["secret"]
        self.recovery = self("POST", "/v1/me/mfa/confirm", json={"code": pyotp.TOTP(self.secret).at(int(time.time()) - 30)}).json()["recovery_codes"]


def last_code(email):
    return re.search(r"\b\d{8}\b", [b for t, _, b in sent if t == email][-1])[0]


@pytest.fixture
def person(http):
    def make(email="ana@example.org"):
        assert http.post("/v1/auth/register", json={"email": email, "password": PASSWORD}).status_code == 202
        assert http.post("/v1/auth/verify", json={"email": email, "code": last_code(email)}).status_code == 200
        p = Person(http, email)
        assert p.login().status_code == 200
        return p
    return make


@pytest.fixture
def boss(http, owner):
    manage.create_admin(owner, "admin@example.org", sec.hash_password(PASSWORD))
    p = Person(http, "admin@example.org")
    p.login()
    p.second_factor()
    return p
