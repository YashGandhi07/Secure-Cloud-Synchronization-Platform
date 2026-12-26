import http.server
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app import backup, mail
from app.config import WorkerSettings
from app.main import app, flush_stats
from app.worker import Worker

from .conftest import ADMIN, OWNER, sent


@pytest.fixture
def conf(tmp_path):
    return WorkerSettings(backup_dir=str(tmp_path), alert_to="ops@example.org", host_name="test-host")


ADMIN_ROUTES = [("GET", "overview"), ("GET", "sources"), ("GET", "metrics?source=a&name=b"), ("GET", "incidents"), ("GET", "security"), ("GET", "logs"), ("GET", "databases"), ("GET", "cloud"),
                ("GET", "sync"), ("GET", "apps"), ("GET", "accounts"), ("GET", "settings")]


def test_every_admin_route_is_guarded(http, person):
    """Enumerates the application's own routes, so a new unguarded one fails here."""
    p = person()
    p.second_factor()                       # an ordinary account with a second factor is still not an administrator
    seen = 0
    for path, methods in app.openapi()["paths"].items():
        if path.startswith("/v1/admin"):
            url = path.replace("{incident_id}", "1").replace("{kind}", "backup").replace("{app}", "lyra").replace("{key}", "abc").replace("{credential_id}", "0" * 32).replace("{user_id}", "0" * 32).replace("{action}", "suspend")
            for m in methods:
                assert http.request(m, url, json={}).status_code == 401, (m, path)
                assert p(m.upper(), url, json={}).status_code == 403, (m, path)
                seen += 1
    assert seen >= 20


def test_admin_needs_a_recent_second_factor(boss, owner):
    assert all(boss(m, f"/v1/admin/{r}").status_code == 200 for m, r in ADMIN_ROUTES)
    owner.execute("update sessions set mfa_at = now() - interval '13 hours'")
    assert boss("GET", "/v1/admin/overview").status_code == 403


def test_accounts_are_masked_and_actions_audited(boss, person, owner):
    p = person("ana@example.org")
    row = next(r for r in boss("GET", "/v1/admin/accounts").json() if r["role"] == "user")
    assert row["email"] == "an***@example.org" and "ana@" not in str(boss("GET", "/v1/admin/accounts").json())
    assert boss("POST", f"/v1/admin/accounts/{row['id']}/suspend", json={"reason": "testing"}).status_code == 200
    assert p("GET", "/v1/me").status_code == 401 and p.login().status_code == 401
    boss("POST", f"/v1/admin/accounts/{row['id']}/reinstate", json={"reason": "testing"})
    assert p.login().status_code == 200
    assert [r[0] for r in owner.execute("select action from audit_log where target = %s order by id", (row["id"],))] == ["account.suspend", "account.reinstate"]


def credential(boss, app="northflint", *scopes):
    r = boss("POST", "/v1/admin/credentials", json={"app": app, "label": "t", "scopes": list(scopes)}).json()
    return r["id"], {"Authorization": f"Bearer {r['secret']}"}


def test_metrics_credentials(boss, http, owner):
    cid, h = credential(boss, "northflint", "metrics")
    body = {"source": "macbook", "at": datetime.now(timezone.utc).isoformat(), "values": {"cpu.percent": 12.5}}
    assert http.post("/v1/ingest/metrics", json=body, headers=h).status_code == 202
    assert http.post("/v1/ingest/errors", json={"level": "error", "message": "x"}, headers=h).status_code == 401      # scope
    _, other = credential(boss, "lyra", "metrics")
    assert http.post("/v1/ingest/metrics", json=body, headers=other).status_code == 403                               # another app's machine
    for bad in ({"at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}, {"at": "2026-01-01T00:00:00"}, {"values": {"x": 1e300}}, {"source": "../x"}):
        assert http.post("/v1/ingest/metrics", json={**body, **bad}, headers=h).status_code == 422
    latest = next(s for s in boss("GET", "/v1/admin/sources").json() if s["id"] == "macbook")
    assert latest["online"] and latest["latest"] == {"cpu.percent": 12.5}
    boss("DELETE", f"/v1/admin/credentials/{cid}")
    assert http.post("/v1/ingest/metrics", json=body, headers=h).status_code == 401


def test_integrity_reports_are_stored_once(boss, http):
    _, h = credential(boss, "integritycore", "integrity")
    body = {"scenario": "chaos", "build": "patched", "verdict": "passed", "record": {"wrong_reads": 0}}
    assert [http.post("/v1/ingest/integrity", json=body, headers=h).json()["stored"] for _ in range(2)] == [1, 0]


def test_errors_never_leak_details(http, owner, boss, monkeypatch):
    from app import routes_auth
    monkeypatch.setattr(routes_auth.sec, "verify_password", lambda *_: 1 / 0)
    r = http.post("/v1/auth/login", json={"email": "secret@example.org", "password": "hunter2hunter2"}, headers={"traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"})
    assert r.status_code == 500 and r.json() == {"detail": "Something went wrong.", "trace_id": "a" * 32}
    message, trace = owner.execute("select message, trace_id from error_logs").fetchone()
    assert message.startswith("ZeroDivisionError at test_operations.py") and trace == "a" * 32


def test_headers_limits_and_request_counts(http, owner):
    r = http.get("/healthz")
    assert r.json()["status"] == "ok" and "default-src 'none'" in r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store"
    assert http.post("/v1/auth/login", content=b"x", headers={"content-length": "99999999"}).status_code == 413
    http.get("/v1/apps/lyra/config?version=1.0.0")
    flush_stats()
    assert owner.execute("select sum(count) from request_stats where route = 'GET /v1/apps/{app}/config'").fetchone()[0] == 1


def test_incident_opens_once_alerts_and_resolves(conf, owner):
    state = {"code": 500}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(state["code"])
            self.end_headers()

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    owner.execute("insert into services (name, app, url) values ('demo', 'platform', %s)", (f"http://127.0.0.1:{server.server_port}/",))
    w = Worker(conf)
    w.check_services()
    assert owner.execute("select count(*) from incidents").fetchone()[0] == 0          # one failure isn't an incident
    for _ in range(3):
        w.check_services()
    assert owner.execute("select count(*) from incidents").fetchone()[0] == 1
    w.send_mail()
    assert sent == [("ops@example.org", "[critical] demo is not answering", "HTTP 500")]
    state["code"] = 200
    w.check_services()
    w.send_mail()
    w.send_mail()
    assert len(sent) == 2 and sent[1][1].startswith("[resolved]")
    server.shutdown()


def test_alerts_wait_while_email_is_down(conf, owner, monkeypatch):
    def broken(*_):
        raise ConnectionRefusedError
    monkeypatch.setattr(mail, "send", broken)
    w = Worker(conf)
    with w.db() as c:
        w.report(c, "x", True, "Something broke")
    w.send_mail()
    assert owner.execute("select attempts, last_error, sent_at from notifications").fetchone() == (1, "ConnectionRefusedError", None)
    monkeypatch.setattr(mail, "send", lambda *a: sent.append(a))
    w.send_mail()
    assert len(sent) == 1


def test_host_database_and_security_readings(conf, owner, http):
    w = Worker(conf)
    w.host()
    w.databases()
    names = {r[0] for r in owner.execute("select name from metrics")}
    assert {"cpu.percent", "memory.percent", "disk.percent", "db.size_bytes", "db.connections", "db.query_ms", "swap.percent", "cpu.steal_percent"} <= names
    for i in range(21):
        http.post("/v1/auth/login", json={"email": f"a{i}@example.org", "password": "wrong-password"})
    w.security()
    assert owner.execute("select title from incidents").fetchall() == [("Many failed sign-ins",)]


def test_cloud_says_not_connected_rather_than_inventing_numbers(conf, boss):
    Worker(conf).cloud()
    r = boss("GET", "/v1/admin/cloud").json()
    assert r["status"] == "not connected" and r["resources"] == [] and r["costs"] == []


def test_inventory_survives_when_azure_withholds_costs(conf, boss, monkeypatch):
    def refused(_):
        raise httpx.HTTPStatusError("", request=None, response=httpx.Response(404))
    monkeypatch.setattr("app.azure.resources", lambda _: [{"id": "/A", "name": "vm", "type": "t", "location": "l"}])
    monkeypatch.setattr("app.azure.month_cost", refused)
    Worker(conf.model_copy(update={"azure_subscription": "x"})).cloud()
    r = boss("GET", "/v1/admin/cloud").json()
    assert r["status"] == "connected, costs unavailable" and [x["name"] for x in r["resources"]] == ["vm"] and r["costs"] == []


def test_uptime_says_no_when_the_owner_is_needed(conf, http, owner):
    state = lambda: (http.get("/v1/uptime").status_code, http.get("/v1/uptime").json())
    assert state() == (503, {"database": True, "monitoring": False, "healthy": True})          # the worker, which raises alerts, is silent
    Worker(conf).databases()
    assert state()[0] == 200
    owner.execute("insert into incidents (subject, severity, title) values ('security:admin_refused', 'critical', 'x'), ('host:cpu', 'warning', 'x')")
    assert state()[0] == 200                                                                    # what a stranger can cause isn't shown
    owner.execute("insert into incidents (subject, severity, title) values ('backup:platform', 'critical', 'x')")
    assert state() == (503, {"database": True, "monitoring": True, "healthy": False})
    owner.execute("update sources set last_seen = now() - interval '6 minutes'")
    assert not state()[1]["monitoring"]


def test_retention(conf, owner):
    owner.execute("insert into error_logs (at, app, level, message) values (now() - interval '40 days', 'lyra', 'error', 'old'), (now(), 'lyra', 'error', 'new')")
    owner.execute("insert into users (email, password_hash, created_at) values ('never-confirmed@example.org', 'x', now() - interval '3 days')")
    Worker(conf).retention()
    assert owner.execute("select message from error_logs").fetchall() == [("new",)] and owner.execute("select count(*) from users").fetchone()[0] == 0


def test_drill_restores_identical_data(conf, person, owner):
    person()
    detail = backup.drill(conf, "platform_test")["detail"]
    assert "rows identical" in detail
    with psycopg.connect(ADMIN) as c:
        assert c.execute("select count(*) from pg_database where datname like 'drill_%'").fetchone()[0] == 0


def test_drill_notices_wrong_data(conf, person, monkeypatch):
    person()
    real = backup.restore

    def lossy(w, file, database):
        real(w, file, database)
        with psycopg.connect(make_conninfo(OWNER, dbname=database)) as c:
            c.execute("update users set display_name = 'x'")
    monkeypatch.setattr(backup, "restore", lossy)
    with pytest.raises(RuntimeError, match="differs in: public.users"):
        backup.drill(conf, "platform_test")


def test_restore_is_usable_and_never_overwrites(conf, person):
    p = person()
    made = backup.backup(conf, "platform_test")
    raw = Path(conf.backup_dir, made["file"]).read_bytes()
    assert b"PGDMP" not in raw and p.email.encode() not in raw
    try:
        backup.restore(conf, Path(conf.backup_dir, made["file"]), "restored_test")
        with psycopg.connect(make_conninfo(OWNER, dbname="restored_test")) as c:
            assert c.execute("select email from users").fetchall() == [(p.email,)]
            assert c.execute("select relrowsecurity from pg_class where relname = 'sync_items'").fetchone()[0]
        with pytest.raises(psycopg.errors.DuplicateDatabase):
            backup.restore(conf, Path(conf.backup_dir, made["file"]), "restored_test")
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("drop database if exists restored_test with (force)")


@pytest.mark.parametrize("damage", ["flip", "truncate", "key"])
def test_damaged_backups_are_refused_and_leave_nothing(conf, damage):
    file = Path(conf.backup_dir, backup.backup(conf, "platform_test")["file"])
    raw = bytearray(file.read_bytes())
    if damage == "flip":
        raw[len(raw) // 2] ^= 1
    elif damage == "truncate":
        raw = raw[:-40]
    else:
        conf.backup_key = "A" * 43 + "="
    file.write_bytes(raw)
    with pytest.raises(ValueError, match="wrong key|damaged"):
        backup.restore(conf, file, "damaged_test")
    with psycopg.connect(ADMIN) as c:
        assert not c.execute("select 1 from pg_database where datname = 'damaged_test'").fetchone()


def test_failed_backup_is_recorded_and_raises_an_incident(conf, owner):
    conf.backup_key = "c2hvcnQ="
    Worker(conf).backups()
    ok, detail = owner.execute("select ok, detail from backups").fetchone()
    assert ok is False and "32 bytes" in detail
    assert owner.execute("select title from incidents").fetchone()[0] == "The drill of platform_test failed"


def test_independent_verification_sees_real_copies(boss, http, owner, conf):
    _, h = credential(boss, "integritycore", "verify")
    data = bytes(range(256)) * 8
    cid = http.post("/v1/verify/canaries", content=data, headers=h).json()["id"]
    read = lambda place, headers=h: http.get(f"/v1/verify/canaries/{cid}/{place}", headers=headers)
    assert read("database").content == read("objects").content == data and read("restored").status_code == 404
    Worker(conf).backups()
    assert read("restored").content == data and int(read("restored").headers["x-drill"]) > 0
    owner.execute("update canaries set body = 'tampered'")                # the verifier would notice: it is shown what is stored
    assert read("database").content == b"tampered" and read("restored").content == data
    assert read("database", credential(boss, "lyra", "verify")[1]).status_code == 404
    assert read("database", credential(boss, "integritycore", "integrity")[1]).status_code == 401


@pytest.fixture
def blobs(monkeypatch):
    """Stands in for blob storage: write once, read back."""
    held = {}

    class Store(BaseHTTPRequestHandler):
        def do_PUT(self):
            held.setdefault(self.path, self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(201)
            self.end_headers()

        def do_GET(self):
            self.send_response(200 if self.path in held else 404)
            self.end_headers()
            self.wfile.write(held.get(self.path, b""))

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Store)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(backup.azure, "token", lambda _: "t")
    yield f"http://127.0.0.1:{server.server_port}/backups", held
    server.shutdown()


def test_drill_restores_the_off_server_copy(conf, person, blobs, monkeypatch):
    person()
    url, held = blobs
    conf = conf.model_copy(update={"backup_container_url": url})
    assert "off-server copy" in backup.drill(conf, "platform_test")["detail"] and len(held) == 1
    real = backup.fetch

    def damaged(w, name):
        key = f"/backups/{name}"
        held[key] = held[key][:200] + bytes([held[key][200] ^ 1]) + held[key][201:]
        return real(w, name)
    monkeypatch.setattr(backup, "fetch", damaged)                 # the local file is fine; only the copy that matters is not
    with pytest.raises(ValueError, match="was changed"):
        backup.drill(conf, "platform_test")
    with pytest.raises(ValueError):
        real(conf, "../etc/passwd")


def test_missing_backups_raise_an_incident(conf, owner, monkeypatch):
    w = Worker(conf.model_copy(update={"backup_hours": 1}))
    monkeypatch.setattr(w, "_run", lambda *_: None)                # nothing fails, nothing happens either
    owner.execute("insert into backups (database, kind, started_at, finished_at, ok) values ('platform_test', 'backup', now() - interval '3 hours', now(), true)")
    for _ in range(5):
        w.backups()
    assert owner.execute("select title from incidents where resolved_at is null").fetchall() == [("platform_test has no recent backup",)]
    owner.execute("insert into backups (database, kind, finished_at, ok) values ('platform_test', 'backup', now(), true)")
    w.backups()
    assert owner.execute("select count(*) from incidents where resolved_at is null").fetchone()[0] == 0


def test_restore_works_on_a_server_without_our_database(conf, person):
    person()
    file = Path(conf.backup_dir) / backup.backup(conf, "platform_test")["file"]
    lost = conf.model_copy(update={"owner_url": make_conninfo(OWNER, dbname="not_there_yet")})
    try:
        backup.restore(lost, file, "not_there_yet")
        with psycopg.connect(lost.owner_url) as c:
            assert c.execute("select count(*) from users").fetchone()[0] == 1
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute("drop database if exists not_there_yet with (force)")
