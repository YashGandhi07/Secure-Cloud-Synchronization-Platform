import base64
import datetime as dt
import time
import uuid

import psycopg
import pytest
from conftest import DB, acting, api, change, http, plain

PEOPLE = {"me", "backup_time", "device_hello", "devices", "device_end", "recovery_codes_new", "export_me", "consent_give", "consent_withdraw", "sync_push", "sync_pull",
          "sync_versions", "sync_report", "file_begin", "file_done", "file_path", "admin", "app_config", "beta", "feedback_send"}


def test_only_the_listed_functions_can_be_called(owner):
    def callable_by(role):
        return {r[0] for r in owner.execute("select proname from pg_proc where pronamespace = 'public'::regnamespace and has_function_privilege(%s, oid, 'execute')", (role,))}
    assert callable_by("anon") == {"app_config"}
    assert callable_by("authenticated") == PEOPLE


def test_every_table_is_protected(owner):
    assert owner.execute("select relname from pg_class where relnamespace = 'cloud'::regnamespace and relkind = 'r' and not relrowsecurity").fetchall() == []
    assert owner.execute("select relname from pg_class where relnamespace = 'public'::regnamespace and relkind in ('r', 'v', 'm')").fetchall() == []
    # People's own tables only; nothing for visitors, and nothing at all for the rest.
    reach = {r[0] for r in owner.execute("select relname from pg_class where relnamespace = 'cloud'::regnamespace and relkind = 'r' and has_table_privilege('authenticated', oid, 'select, insert, update, delete')")}
    assert reach <= {"consents", "sync_heads", "sync_items", "sync_history", "blobs", "apps"}
    assert owner.execute("select relname from pg_class where relnamespace = 'cloud'::regnamespace and relkind = 'r' and has_table_privilege('anon', oid, 'select, insert, update, delete')").fetchall() == []


def test_every_privileged_function_fixes_its_search_path(owner):
    assert owner.execute("select proname from pg_proc where pronamespace in ('public'::regnamespace, 'cloud'::regnamespace) and prosecdef and not coalesce(proconfig::text, '') like '%%search_path%%'").fetchall() == []


def test_tables_cannot_be_reached_over_the_web(ana):
    for table in ("sync_items", "admins", "app_credentials"):
        for schema in ("cloud", "auth", "vault"):
            assert ana("GET", f"/rest/v1/{table}", headers={"Accept-Profile": schema}).status in (400, 403, 404, 406)


def test_administration_needs_an_administrator_with_a_second_factor(ana, boss, owner):
    assert ana.rpc("admin", what="overview", args={}).status == 403
    assert http("POST", "/rest/v1/rpc/admin", {"what": "overview", "args": {}}).status in (401, 404)
    assert owner.execute("select count(*) from cloud.security_events where kind = 'admin_refused'").fetchone()[0] == 1
    assert boss.admin("overview").status == 200
    boss.login()
    assert boss.admin("overview").status == 403


def test_an_administrators_second_factor_must_exist_and_be_recent(person, boss, owner):
    new = person("new")                                            # an administrator who hasn't set one up
    owner.execute("insert into cloud.admins (user_id) values (%s)", (new.id,))
    assert new.rpc("admin", what="overview", args={}).status == 403
    with psycopg.connect(DB, autocommit=True) as c:
        for hours, answer in ((1, "apps"), (13, "message")):
            acting(c, boss, amr=[{"method": "totp", "timestamp": int(time.time()) - hours * 3600}])
            assert answer in c.execute("select public.admin('apps', '{}')").fetchone()[0]
            c.execute("reset role")


def test_the_portal_shows_what_is_there(ana, boss):
    ana.push("northflint", change(plain("PRIVATE-WORDS")))
    everything = ""
    for what in ("overview", "sync", "sources", "incidents", "security", "logs", "data", "apps", "accounts", "devices", "settings"):
        r = boss.admin(what)
        assert r.status == 200, (what, r.data)
        everything += r.data.decode()
    assert ana.email not in everything and "PRIVATE" not in everything and plain("PRIVATE-WORDS") not in everything and "secret_hash" not in everything
    o = boss.admin("overview").json
    assert o["accounts"]["registered"] == 2 and o["accounts"]["second_factor"] == 1 and o["usage"]["database_bytes"] > 1_000_000
    assert next(a for a in o["sync"] if a["app"] == "northflint")["items"] == 1


def test_changes_by_administrators_are_recorded(boss, owner):
    assert boss.admin("app.configure", id="northflint", min_version="1.2.0", latest_version="1.3.0", config={"a": 1}).status == 200
    assert boss.admin("flag.set", app="northflint", key="new_map", enabled=True, rollout=100, min_version="1.0.0").status == 200
    assert boss.admin("app.configure", id="northflint", min_version="x", latest_version="1.3.0", config={}).status == 422
    r = api("GET", "/v1/apps/northflint/config?version=1.1.9").json
    assert r["supported"] is False and r["config"] == {"a": 1} and r["flags"] == {"new_map": True}
    rows = owner.execute("select action, actor from cloud.audit_log order by id").fetchall()
    assert [r[0] for r in rows] == ["app.configure", "flag.set"] and rows[0][1] == boss.id
    boss.admin("app.configure", id="northflint", min_version="0.0.0", latest_version="0.0.0", config={})


def test_credentials_work_only_for_their_scope_until_revoked(boss, owner):
    made = boss.admin("credential.create", app="northflint", label="bridge", scopes=["metrics"]).json
    reading = {"source": "pc-1", "at": dt.datetime.now(dt.UTC).isoformat(), "values": {"cpu.percent": 12.5}}
    assert api("POST", "/v1/ingest/metrics", made["secret"], reading).status == 202
    assert api("POST", "/v1/ingest/errors", made["secret"], {"level": "error", "message": "x"}).status == 401
    assert api("GET", "/v1/backup/state", made["secret"]).status == 401
    boss.admin("credential.revoke", id=made["id"])
    assert api("POST", "/v1/ingest/metrics", made["secret"], reading).status == 401
    assert made["secret"] not in str(owner.execute("select detail from cloud.audit_log").fetchall())
    assert boss.admin("credential.create", app="northflint", label="x", scopes=["everything"]).status == 422


@pytest.mark.parametrize("bad", [{"at": "2026-01-01T00:00:00"}, {"at": "2020-01-01T00:00:00Z"}, {"values": {}}, {"values": {"a": "b"}}, {"source": "Bad Name"}, {"values": {"a": 1e300}}])
def test_implausible_readings_are_refused(credential, bad):
    good = {"source": "pc-1", "at": dt.datetime.now(dt.UTC).isoformat(), "values": {"a": 1}}
    assert api("POST", "/v1/ingest/metrics", credential("northflint", "metrics"), {**good, **bad}).status == 422


def test_an_application_cannot_write_as_anothers_machine(credential):
    r = {"source": "pc-1", "at": dt.datetime.now(dt.UTC).isoformat(), "values": {"a": 1}}
    assert api("POST", "/v1/ingest/metrics", credential("northflint", "metrics"), r).status == 202
    assert api("POST", "/v1/ingest/metrics", credential("integritycore", "metrics"), r).status == 403


def test_integrity_checks_read_back_what_they_wrote(credential, owner):
    secret, data = credential("integritycore", "verify"), uuid.uuid4().bytes * 20
    made = api("POST", "/v1/verify/canaries", secret, raw=data)
    assert made.status == 201
    where = f"/v1/verify/canaries/{made.json['id']}"
    assert api("GET", where + "/database", secret).data == data and api("GET", where + "/objects", secret).data == data
    assert api("GET", where + "/restored", secret).status == 404
    done = {"kind": "drill", "started_at": dt.datetime.now(dt.UTC).isoformat(), "ok": True, "canaries": [{"id": made.json["id"], "body": base64.b64encode(data).decode()}]}
    assert api("POST", "/v1/backup/done", credential("platform", "backup"), done).status == 200
    r = api("GET", where + "/restored", secret)
    assert r.data == data and r.headers["X-Drill"]
    assert api("GET", where + "/database", credential("northflint", "verify")).status == 404
    # Only the newest restored copy is kept, or every backup would add another one for ever.
    assert api("POST", "/v1/backup/done", credential("platform", "backup"), done).status == 200
    assert owner.execute("select count(*) from cloud.restored_canaries").fetchone() == (1,)
    assert api("GET", where + "/restored", secret).headers["X-Drill"] > r.headers["X-Drill"]
    # Damage in storage is visible, not hidden.
    owner.execute("update cloud.canaries set body = 'damaged'")
    assert api("GET", where + "/database", secret).data != data


def test_integrity_reports_are_stored_once(credential, boss):
    secret, r = credential("integritycore", "integrity"), {"scenario": "compaction", "build": "patched", "verdict": "pass", "record": {"wrong": 0}}
    assert [api("POST", "/v1/ingest/integrity", secret, r).json["stored"] for _ in range(2)] == [1, 0]
    assert len(boss.admin("data").json["integrity"]) == 1


def test_problems_become_incidents_and_end(owner):
    def opened():
        return {r[0] for r in owner.execute("select subject from cloud.incidents where resolved_at is null")}
    owner.execute("select cloud.watch()")
    assert opened() == set()
    owner.execute("insert into cloud.backups (database, kind, started_at, finished_at, ok) values ('supabase', 'backup', now() - interval '20 hours', now(), true)")
    owner.execute("insert into cloud.security_events (kind) select 'credential_refused' from generate_series(1, 25)")
    for _ in range(3):
        owner.execute("select cloud.watch()")
    assert opened() == {"backup:age", "security:credential_refused"}
    assert owner.execute("select count(*) from cloud.incidents").fetchone()[0] == 2                  # once each
    assert api("GET", "/v1/uptime").json["healthy"] is False
    owner.execute("insert into cloud.backups (database, kind, started_at, finished_at, ok) values ('supabase', 'backup', now(), now(), true)")
    owner.execute("delete from cloud.security_events")
    owner.execute("select cloud.watch()")
    assert opened() == set() and api("GET", "/v1/uptime").status == 200


def test_uptime_notices_when_monitoring_stops(owner):
    owner.execute("select cloud.watch()")
    owner.execute("update cloud.settings set updated_at = now() - interval '6 minutes' where key = 'watched'")
    r = api("GET", "/v1/uptime")
    assert r.status == 503 and r.json == {"database": True, "monitoring": False, "healthy": True}


def test_the_schedule_is_in_place(owner):
    assert dict(owner.execute("select jobname, active from cron.job").fetchall()) == {"watch": True, "collect": True, "tidy": True, "consistency": True, "usage": True, "forget": True}


def test_errors_never_quote_what_was_sent(ana):
    r = api("POST", "/v1/ingest/metrics", "pca_SECRETVALUE", raw=b"{broken")
    assert r.status == 401 and b"SECRETVALUE" not in r.data
    assert api("GET", "/v1/nothing").status == 404 and api("GET", "/v1/verify/canaries/../../x").status in (401, 404)


def test_an_unreadable_address_is_the_callers_mistake():
    assert api("GET", "/v1/apps/%ZZ/config").status == 400          # not a 500, which would raise an incident


def test_large_requests_are_cut_off(credential):
    assert api("POST", "/v1/ingest/metrics", credential("northflint", "metrics"), raw=b"{" + b" " * 30_000 + b"}").status == 413


def test_only_a_backup_whose_restore_worked_counts(ana, owner):
    def add(kind, file, ok, hours):
        owner.execute("insert into cloud.backups (database, kind, file, ok, started_at) values ('supabase', %s, %s, %s, now() - %s * interval '1 hour')", (kind, file, ok, hours))
    assert ana.rpc("backup_time").json is None
    add("backup", "a", True, 5)
    assert ana.rpc("backup_time").json is None
    add("drill", "a", True, 4)
    first = ana.rpc("backup_time").json
    add("backup", "b", True, 3)
    add("drill", "b", False, 2)
    assert first and ana.rpc("backup_time").json == first
    assert http("POST", "/rest/v1/rpc/backup_time", {}).status == 401
