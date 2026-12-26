"""The management portal's API. Every route needs the admin role and a recent second factor; every change is audited.
Accounts show metadata only, and synchronised data only as totals per application."""
import uuid

from fastapi import APIRouter, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import Field

from . import mail
from . import security as sec
from .config import settings
from .deps import ADMIN, Caller
from .routes_apps import VERSION
from .routes_auth import Body

router = APIRouter(prefix="/v1/admin", tags=["administration"])
SCOPES = {"metrics", "errors", "integrity", "deployments", "verify"}


def audit(a: Caller, action: str, target: str | None = None, **detail) -> None:
    a.db.execute("insert into audit_log (actor, action, target, detail) values (%s, %s, %s, %s)", (str(a.user["id"]), action, target, Jsonb(detail)))


def rows(a: Caller, sql: str, *args) -> list[dict]:
    return a.db.execute(sql, args).fetchall()


@router.get("/overview")
def overview(a: Caller = ADMIN):
    q = lambda sql: a.db.execute(sql).fetchone()  # noqa: E731
    return {
        "environment": settings().env, "version": settings().version, "email_configured": mail.configured(),
        "accounts": q("""select count(*) as registered, count(*) filter (where email_verified_at is not null) as confirmed,
                         count(*) filter (where mfa_enabled) as second_factor, count(*) filter (where disabled_at is not null) as suspended from users"""),
        "active_users": q("""select count(distinct user_id) filter (where last_seen_at > now() - interval '1 day') as day,
                             count(distinct user_id) filter (where last_seen_at > now() - interval '30 days') as month from sessions"""),
        "sync": rows(a, "select * from sync_totals()"),
        "services": rows(a, """select s.name, s.app, c.ok, c.at, c.latency_ms, c.detail, u.checks, u.ok_checks from services s
                               left join lateral (select * from checks where service = s.name order by at desc limit 1) c on true
                               left join lateral (select count(*) as checks, count(*) filter (where ok) as ok_checks from checks
                                                  where service = s.name and at > now() - interval '24 hours') u on true
                               where s.enabled order by s.name"""),
        "incidents_open": q("select count(*) as n from incidents where resolved_at is null")["n"],
        "backups": rows(a, "select distinct on (database, kind) database, kind, finished_at, ok, bytes, detail from backups where finished_at is not null order by database, kind, started_at desc"),
        "requests_last_hour": q("""select coalesce(sum(count), 0) as total, coalesce(sum(count) filter (where status >= 500), 0) as errors,
                                   sum(total_ms) / nullif(sum(count), 0) as mean_ms, max(max_ms) as max_ms from request_stats where minute > now() - interval '1 hour'"""),
        "deployments": rows(a, "select distinct on (app) app, version, status, at from deployments order by app, at desc"),
    }


@router.get("/sync")
def sync(a: Caller = ADMIN):
    return {"totals": rows(a, "select * from sync_totals()"),
            "outcomes": rows(a, """select app, outcome, sum(count) filter (where minute > now() - interval '1 hour') as hour, sum(count) as day from sync_stats
                                   where minute > now() - interval '24 hours' group by 1, 2 order by 1, 2""")}


@router.get("/sources")
def sources(a: Caller = ADMIN):
    return rows(a, """select s.id, s.app, s.last_seen, s.last_seen > now() - interval '3 minutes' as online,
                      (select jsonb_object_agg(m.name, m.value) from metrics m where m.source = s.id and m.at = (select max(at) from metrics where source = s.id)) as latest
                      from sources s order by s.id""")


@router.get("/metrics")
def metrics(source: str, name: str, hours: int = Query(1, ge=1, le=168), a: Caller = ADMIN):
    """Averages per bucket of the readings actually received; empty buckets are absent, so gaps stay visible."""
    seconds = max(60, hours * 3600 // 120)
    return {"bucket_seconds": seconds, "points": rows(a, """
        select date_bin(make_interval(secs => %s), at, 'epoch') as at, avg(value) as value, max(value) as max, count(*) as readings
        from metrics where source = %s and name = %s and at > now() - make_interval(hours => %s) group by 1 order by 1""", seconds, source, name, hours)}


@router.get("/incidents")
def incidents(a: Caller = ADMIN):
    return rows(a, """select i.*, n.sent_at as notified_at, n.last_error as notification_error from incidents i
                      left join lateral (select sent_at, last_error from notifications where incident_id = i.id order by id limit 1) n on true
                      order by (i.resolved_at is null) desc, i.opened_at desc limit 100""")


@router.post("/incidents/{incident_id}/acknowledge")
def acknowledge(incident_id: int, a: Caller = ADMIN):
    if not rows(a, "update incidents set acknowledged_at = now(), acknowledged_by = %s where id = %s and acknowledged_at is null returning id", str(a.user["id"]), incident_id):
        raise HTTPException(404, "No such open incident.")
    audit(a, "incident.acknowledge", str(incident_id))
    return {"acknowledged": incident_id}


@router.get("/security")
def security(a: Caller = ADMIN):
    return {"events": rows(a, "select id, at, kind, user_id, left(client_hmac, 12) as client, detail from security_events order by id desc limit 200"),
            "audit": rows(a, "select id, at, actor, action, target, detail from audit_log order by id desc limit 200")}


@router.get("/logs")
def logs(app: str = "", a: Caller = ADMIN):
    return {"errors": rows(a, "select * from error_logs where %s in ('', app) order by id desc limit 200", app),
            "requests": rows(a, """select route, sum(count) as count, sum(count) filter (where status >= 400 and status < 500) as refused, sum(count) filter (where status >= 500) as failed,
                                   sum(total_ms) / sum(count) as mean_ms, max(max_ms) as max_ms from request_stats where minute > now() - interval '24 hours'
                                   group by route order by 2 desc limit 50""")}


@router.get("/databases")
def databases(a: Caller = ADMIN):
    return {"latest": rows(a, """select distinct on (source, name) source, name, value, at from metrics where name like 'db.%%'
                                 and at > now() - interval '1 day' order by source, name, at desc"""),
            "backups": rows(a, "select id, database, kind, started_at, finished_at, ok, bytes, left(sha256, 12) as sha256, detail from backups order by id desc limit 60"),
            "integrity": rows(a, "select id, received_at, scenario, build, verdict, left(sha256, 12) as sha256 from integrity_reports order by id desc limit 100")}


@router.post("/backups/{kind}", status_code=202)
def request_backup(kind: str, a: Caller = ADMIN):
    """The worker does the work: this process has neither the owner credentials nor the backup key."""
    if kind not in ("backup", "drill"):
        raise HTTPException(404)
    a.db.execute("insert into settings (key, value) values (%s, 'true') on conflict (key) do update set value = 'true', updated_at = now()", (f"request_{kind}",))
    audit(a, f"{kind}.request")
    return {"requested": kind}


@router.get("/cloud")
def cloud(a: Caller = ADMIN):
    state = {r["key"]: r["value"] for r in rows(a, "select key, value from settings where key in ('azure_status', 'monthly_budget')")}
    return {"status": state.get("azure_status", "not connected"), "budget": state.get("monthly_budget"),
            "resources": rows(a, "select name, type, location, seen_at from cloud_resources order by type, name"),
            "costs": rows(a, "select distinct on (month) month, at, amount, currency, by_service from cost_snapshots order by month desc, at desc limit 12")}


@router.get("/apps")
def apps(a: Caller = ADMIN):
    return {"apps": rows(a, "select * from apps order by id"), "flags": rows(a, "select * from flags order by app, key"),
            "credentials": rows(a, "select id, app, label, scopes, created_at, last_used_at, revoked_at from app_credentials order by created_at desc")}


class AppPatch(Body):
    min_version: str = Field(pattern=VERSION)
    latest_version: str = Field(pattern=VERSION)
    config: dict


@router.put("/apps/{app}")
def set_app(app: str, body: AppPatch, a: Caller = ADMIN):
    old = rows(a, "select min_version, latest_version, config from apps where id = %s for update", app)
    if not old:
        raise HTTPException(404)
    a.db.execute("update apps set min_version = %s, latest_version = %s, config = %s, updated_at = now() where id = %s", (body.min_version, body.latest_version, Jsonb(body.config), app))
    audit(a, "app.configure", app, before=old[0], after=body.model_dump())
    return {"saved": app}


class Flag(Body):
    enabled: bool
    rollout: int = Field(100, ge=0, le=100)
    min_version: str = Field("0.0.0", pattern=VERSION)
    description: str = Field("", max_length=200)


@router.put("/apps/{app}/flags/{key}")
def set_flag(app: str, key: str, body: Flag, a: Caller = ADMIN):
    if not sec.re_key(key) or not rows(a, "select 1 from apps where id = %s", app):
        raise HTTPException(422, "Unknown application or unusable flag name.")
    a.db.execute("""insert into flags (app, key, enabled, rollout, min_version, description) values (%s, %s, %s, %s, %s, %s) on conflict (app, key) do update
                    set enabled = excluded.enabled, rollout = excluded.rollout, min_version = excluded.min_version, description = excluded.description, updated_at = now()""",
                 (app, key, body.enabled, body.rollout, body.min_version, body.description))
    audit(a, "flag.set", f"{app}/{key}", **body.model_dump())
    return {"saved": key}


class Credential(Body):
    app: str = Field(max_length=31)
    label: str = Field(min_length=1, max_length=60)
    scopes: set[str] = Field(min_length=1)


@router.post("/credentials", status_code=201)
def new_credential(body: Credential, a: Caller = ADMIN):
    """Shown once; only its hash is kept."""
    if not body.scopes <= SCOPES or not rows(a, "select 1 from apps where id = %s", body.app):
        raise HTTPException(422, "Unknown application or scope.")
    secret = sec.new_token("pca")
    row = rows(a, "insert into app_credentials (app, label, secret_hash, scopes) values (%s, %s, %s, %s) returning id", body.app, body.label, sec.token_hash(secret), sorted(body.scopes))[0]
    audit(a, "credential.create", str(row["id"]), app=body.app, scopes=sorted(body.scopes))
    return {"id": row["id"], "secret": secret}


@router.delete("/credentials/{credential_id}", status_code=204)
def revoke_credential(credential_id: uuid.UUID, a: Caller = ADMIN):
    a.db.execute("update app_credentials set revoked_at = now() where id = %s and revoked_at is null", (credential_id,))
    audit(a, "credential.revoke", str(credential_id))


@router.get("/accounts")
def accounts(a: Caller = ADMIN):
    """Newest first. The email is masked: the portal needs to tell accounts apart, not to read a mailing list."""
    return rows(a, """select id, left(email, 2) || '***@' || split_part(email, '@', 2) as email, role, mfa_enabled, email_verified_at is not null as confirmed,
                      disabled_at, created_at, (select max(last_seen_at) from sessions s where s.user_id = u.id) as last_seen from users u order by created_at desc limit 200""")


class Reason(Body):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/accounts/{user_id}/{action}")
def account_action(user_id: uuid.UUID, action: str, body: Reason, a: Caller = ADMIN):
    if action not in ("suspend", "reinstate", "sign-out"):
        raise HTTPException(404)
    if user_id == a.user["id"]:
        raise HTTPException(409, "Not on your own account.")
    if action != "sign-out" and not rows(a, "update users set disabled_at = case when %s then now() end where id = %s returning id", action == "suspend", user_id):
        raise HTTPException(404, "No such account.")
    if action != "reinstate":
        a.db.execute("update sessions set revoked_at = now() where user_id = %s and revoked_at is null", (user_id,))
    audit(a, f"account.{action}", str(user_id), reason=body.reason)
    return {"done": action}


class SettingsPatch(Body):
    registration_open: bool
    maintenance_notice: str = Field(max_length=300)


@router.get("/settings")
def get_settings(a: Caller = ADMIN):
    return {r["key"]: r["value"] for r in rows(a, "select key, value from settings where key in ('registration_open', 'maintenance_notice')")}


@router.put("/settings")
def put_settings(body: SettingsPatch, a: Caller = ADMIN):
    for key, value in body.model_dump().items():
        a.db.execute("update settings set value = %s, updated_at = now() where key = %s", (Jsonb(value), key))
    audit(a, "settings.change", None, **body.model_dump())
    return body
