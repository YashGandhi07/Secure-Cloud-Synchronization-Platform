"""Background work: health checks, incidents, alerts, host and database readings, backups, cloud inventory, retention.

Runs apart from the API because it holds the owner credentials and the backup key."""
import logging
import time
from datetime import datetime, timezone

import httpx
import psutil
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import azure, backup, mail, objects
from .config import WorkerSettings

log = logging.getLogger("worker")
RETENTION = {"metrics": "at < now() - interval '14 days'", "checks": "at < now() - interval '30 days'", "request_stats": "minute < now() - interval '30 days'",
             "error_logs": "at < now() - interval '30 days'", "security_events": "at < now() - interval '180 days'", "audit_log": "at < now() - interval '400 days'",
             "rate_limits": "window_start < now() - interval '1 day'", "email_codes": "expires_at < now()",
             "sync_stats": "minute < now() - interval '30 days'",
             "sync_history": "updated_at < now() - interval '90 days'",
             "sessions": "coalesce(revoked_at, expires_at) < now() - interval '30 days'",
             "users": "email_verified_at is null and created_at < now() - interval '2 days'", "cost_snapshots": "at < now() - interval '400 days'"}


class Worker:
    def __init__(self, conf: WorkerSettings) -> None:
        self.w = conf
        self.last_net: tuple | None = None
        self.breaches: dict[str, int] = {}
        self.database_down_since: datetime | None = None
        self.database_failures = 0

    def db(self):
        return psycopg.connect(self.w.owner_url, row_factory=dict_row, connect_timeout=5)

    # --- Incidents: opened once per subject, closed when the condition ends, both notified ---

    def report(self, c, subject: str, bad: bool, title: str, detail: str = "", severity: str = "critical", after: int = 1) -> None:
        """`after` consecutive bad observations open an incident, so one lost packet doesn't send an email."""
        self.breaches[subject] = self.breaches.get(subject, 0) + 1 if bad else 0
        if bad and self.breaches[subject] >= after:
            row = c.execute("""insert into incidents (subject, severity, title, detail) values (%s, %s, %s, %s)
                               on conflict (subject) where resolved_at is null do nothing returning id""", (subject, severity, title, detail[:1000])).fetchone()
            if row:
                self._notify(c, row["id"], f"[{severity}] {title}", detail)
        elif not bad:
            row = c.execute("update incidents set resolved_at = now() where subject = %s and resolved_at is null returning id, title, now() - opened_at as lasted", (subject,)).fetchone()
            if row:
                self._notify(c, row["id"], f"[resolved] {row['title']}", f"Lasted {str(row['lasted']).split('.')[0]}.")

    def _notify(self, c, incident_id, subject: str, body: str) -> None:
        log.warning("%s", subject)
        c.execute("insert into notifications (incident_id, subject, body) values (%s, %s, %s)", (incident_id, subject[:200], body))

    def send_mail(self) -> None:
        """Queued in the database, so an alert raised while email is down goes out later. At least once: a crash between
        sending and saving can repeat one."""
        if not (mail.configured() and self.w.alert_to):
            return
        with self.db() as c:
            for n in c.execute("select * from notifications where sent_at is null and attempts < 20 order by id limit 10 for update skip locked").fetchall():
                try:
                    mail.send(self.w.alert_to, n["subject"], n["body"] or n["subject"])
                    c.execute("update notifications set sent_at = now(), attempts = attempts + 1, last_error = null where id = %s", (n["id"],))
                except OSError as e:                          # smtplib's errors are OSErrors
                    c.execute("update notifications set attempts = attempts + 1, last_error = %s where id = %s", (type(e).__name__, n["id"]))

    def watch_database(self) -> None:
        """Incidents live in the database, so its own outage is remembered here, emailed directly and recorded afterwards."""
        try:
            with self.db() as c:
                c.execute("select 1")
                if self.database_failures >= 2:
                    lasted = str(datetime.now(timezone.utc) - self.database_down_since).split(".")[0]
                    row = c.execute("""insert into incidents (subject, severity, title, detail, opened_at, resolved_at) values
                                       ('database', 'critical', 'The database is not answering', 'Recorded after it came back', %s, now()) returning id""", (self.database_down_since,)).fetchone()
                    self._notify(c, row["id"], "[resolved] The database is not answering", f"Lasted {lasted}.")
        except psycopg.OperationalError:
            self.database_failures += 1
            self.database_down_since = self.database_down_since or datetime.now(timezone.utc)
            if self.database_failures == 2:
                log.critical("the database is not answering")
                if mail.configured() and self.w.alert_to:
                    mail.send(self.w.alert_to, "[critical] The database is not answering", "Applications keep working offline and will synchronise when it returns.")
            return
        self.database_failures, self.database_down_since = 0, None

    # --- Observations ---

    def check_services(self) -> None:
        with self.db() as c:
            services = c.execute("select * from services where enabled").fetchall()
        for s in services:
            start = time.perf_counter()
            try:
                r = httpx.get(s["url"], timeout=5, trust_env=False)
                ok, detail = r.status_code == 200, f"HTTP {r.status_code}"
            except httpx.HTTPError as e:
                ok, detail = False, type(e).__name__
            ms = (time.perf_counter() - start) * 1000
            with self.db() as c:
                c.execute("insert into checks (service, ok, latency_ms, detail) values (%s, %s, %s, %s)", (s["name"], ok, ms if ok else None, detail))
                self.report(c, f"service:{s['name']}", not ok, f"{s['name']} is not answering", detail, after=2)

    def _store(self, c, source: str, app: str, values: dict) -> None:
        c.execute("insert into sources (id, app) values (%s, %s) on conflict (id) do update set last_seen = now()", (source, app))
        with c.cursor() as cur:
            cur.executemany("insert into metrics (source, name, at, value) values (%s, %s, now(), %s) on conflict do nothing", [(source, k, float(v)) for k, v in values.items()])

    def host(self) -> None:
        memory, disk, net, now = psutil.virtual_memory(), psutil.disk_usage("/"), psutil.net_io_counters(), time.monotonic()
        cpu = psutil.cpu_times_percent(interval=0.5)           # steal: time the cloud withheld, as when a burstable server has used up its credits
        values = {"cpu.percent": 100 - cpu.idle - getattr(cpu, "iowait", 0.0), "cpu.iowait_percent": getattr(cpu, "iowait", 0.0), "memory.percent": memory.percent, "memory.available_bytes": memory.available,
                  "disk.percent": disk.percent, "disk.free_bytes": disk.free, "load.1m": psutil.getloadavg()[0], "swap.percent": psutil.swap_memory().percent, "cpu.steal_percent": getattr(cpu, "steal", 0.0), "uptime.seconds": time.time() - psutil.boot_time()}
        if self.last_net:
            then, sent, received = self.last_net
            values |= {"net.sent_bytes_per_s": max(0, net.bytes_sent - sent) / (now - then), "net.received_bytes_per_s": max(0, net.bytes_recv - received) / (now - then)}
        self.last_net = (now, net.bytes_sent, net.bytes_recv)
        with self.db() as c:
            self._store(c, self.w.host_name, "platform", values)
            self.report(c, "host:disk", disk.percent > 85, "The server's disk is over 85% full", f"{disk.percent}% used")
            self.report(c, "host:memory", memory.percent > 92, "The server is short of memory", f"{memory.percent}% used", "warning", after=5)
            self.report(c, "host:cpu", values["cpu.percent"] > 90, "The server's processor has been busy for 5 minutes", f"{values['cpu.percent']:.0f}%", "warning", after=20)

    def databases(self) -> None:
        with self.db() as c:
            started = time.perf_counter()
            c.execute("select count(*) from sync_heads").fetchone()
            activity = c.execute("""select coalesce(max(extract(epoch from now() - xact_start)), 0)::float as longest, count(*) filter (where wait_event_type = 'Lock') as blocked
                                    from pg_stat_activity where backend_type = 'client backend' and pid <> pg_backend_pid()""").fetchone()
            speed = {"db.query_ms": (time.perf_counter() - started) * 1000, "db.longest_transaction_seconds": activity["longest"], "db.blocked_sessions": activity["blocked"]}
            self._store(c, "db-platform", "platform", speed)
            self.report(c, "database:slow", speed["db.query_ms"] > 500, "The database is answering slowly", f"{speed['db.query_ms']:.0f} ms", "warning", after=3)
            self.report(c, "database:stuck", activity["longest"] > 300, "A database transaction has been open for over 5 minutes", f"{activity['longest']:.0f} s", "warning")
            limit = int(c.execute("show max_connections").fetchone()["max_connections"])
            total = 0
            for d in c.execute("""select datname, numbackends, xact_commit, xact_rollback, deadlocks, blks_hit, blks_read, pg_database_size(datname) as size
                                  from pg_stat_database where datname = any(%s)""", (self.w.backup_databases.split(","),)).fetchall():
                total += d["numbackends"]
                reads = d["blks_hit"] + d["blks_read"]
                values = {"db.size_bytes": d["size"], "db.connections": d["numbackends"], "db.commits_total": d["xact_commit"],
                          "db.rollbacks_total": d["xact_rollback"], "db.deadlocks_total": d["deadlocks"]}
                self._store(c, f"db-{d['datname']}", "platform", values | ({"db.cache_hit_percent": 100 * d["blks_hit"] / reads} if reads else {}))
            self.report(c, "database:connections", total > limit * 0.8, "The database is running out of connections", f"{total} of {limit}", "warning")

    def security(self) -> None:
        with self.db() as c:
            for kind, count, title in (("sign_in_failed", 20, "Many failed sign-ins"), ("refresh_token_reused", 1, "A stolen or replayed session token was used"),
                                       ("admin_refused", 5, "Repeated attempts to use administration without permission")):
                n = c.execute("select count(*) as n from security_events where kind = %s and at > now() - interval '15 minutes'", (kind,)).fetchone()["n"]
                self.report(c, f"security:{kind}", n >= count, title, f"{n} in 15 minutes")
            n = c.execute("select count(*) as n from error_logs where level <> 'warning' and at > now() - interval '15 minutes'").fetchone()["n"]
            self.report(c, "errors", n >= 10, "Errors are being logged at an unusual rate", f"{n} in 15 minutes", "warning")
            for r in c.execute("""select a.id, coalesce(sum(s.count) filter (where outcome like 'device_%%' and outcome <> 'device_offline'), 0) as failed from apps a
                                  left join sync_stats s on s.app = a.id and s.minute > now() - interval '15 minutes' where a.sync_mode <> 'none' group by a.id""").fetchall():
                self.report(c, f"sync:{r['id']}", r["failed"] >= 5, f"Synchronisation is failing on {r['id']} devices", f"{r['failed']} reports in 15 minutes", "warning")
            quiet = c.execute("select id from sources where id not like 'db-%%' and last_seen between now() - interval '1 day' and now() - interval '10 minutes'").fetchall()
            self.report(c, "sources:quiet", bool(quiet), "A machine stopped reporting", ", ".join(q["id"] for q in quiet), "warning")

    # --- Backups ---

    def backups(self) -> None:
        with self.db() as c:
            asked = {r["key"].removeprefix("request_") for r in c.execute("delete from settings where key in ('request_backup', 'request_drill') returning key").fetchall()}
        for database in self.w.backup_databases.split(","):
            # A failure counts for ten minutes, so a broken backup is retried then instead of every 30 seconds.
            with self.db() as c:
                ages = c.execute("""select extract(epoch from now() - max(started_at)) / 3600 as backup,
                                    extract(epoch from now() - max(started_at) filter (where kind = 'drill')) / 3600 as drill from backups
                                    where database = %s and (ok or started_at > now() - interval '10 minutes')""", (database,)).fetchone()
            backup_age, drill_age = ages["backup"], ages["drill"]
            if "drill" in asked or drill_age is None or drill_age > self.w.drill_hours:
                self._run("drill", database)
            elif "backup" in asked or backup_age is None or backup_age > self.w.backup_hours:
                self._run("backup", database)
            with self.db() as c:                             # whatever the reason: stuck, killed or never started
                late = c.execute("select extract(epoch from now() - max(started_at)) / 3600 as h from backups where database = %s and ok", (database,)).fetchone()["h"]
                self.report(c, f"backup-age:{database}", late is None or late > 2 * self.w.backup_hours + 0.5, f"{database} has no recent backup", "none yet" if late is None else f"{late:.1f} hours old", after=5)

    def _run(self, kind: str, database: str) -> None:
        with self.db() as c:
            row = c.execute("insert into backups (database, kind) values (%s, %s) returning id", (database, kind)).fetchone()
        try:
            r = (backup.drill if kind == "drill" else backup.backup)(self.w, database)
            canaries = r.get("canaries", [])
            result = (True, r["file"], r["bytes"], r["sha256"], r["detail"])
        except Exception as e:
            canaries = []
            result = (False, None, None, None, f"{type(e).__name__}: {e}"[:300] if isinstance(e, (RuntimeError, ValueError)) else type(e).__name__)
        with self.db() as c:
            c.execute("update backups set finished_at = now(), ok = %s, file = %s, bytes = %s, sha256 = %s, detail = %s where id = %s", (*result, row["id"]))
            for canary, body in canaries:
                c.execute("insert into restored_canaries select %s, id, %s from canaries where id = %s", (row["id"], body, canary))
            self.report(c, f"{kind}:{database}", not result[0], f"The {kind} of {database} failed", result[4])

    # --- Cloud ---

    def cloud(self) -> None:
        if not self.w.azure_subscription:
            return self._azure_status("not connected")
        try:
            found = azure.resources(self.w.azure_subscription)
        except (httpx.HTTPError, KeyError) as e:
            return self._azure_status(f"unavailable ({getattr(getattr(e, 'response', None), 'status_code', type(e).__name__)})")
        try:
            cost = azure.month_cost(self.w.azure_subscription)
        except (httpx.HTTPError, KeyError, IndexError):          # student subscriptions answer 404 here
            cost = None
        with self.db() as c:
            c.execute("delete from cloud_resources")
            for r in found:
                c.execute("insert into cloud_resources (id, name, type, location, seen_at) values (%s, %s, %s, %s, now()) on conflict do nothing", (r["id"].lower(), r["name"], r["type"], r["location"]))
            if cost:
                self._cost(c, cost)
        self._azure_status("connected" if cost else "connected, costs unavailable")

    def _cost(self, c, cost: dict) -> None:
        c.execute("insert into cost_snapshots (month, amount, currency, by_service) values (%s, %s, %s, %s)", (cost["month"], cost["amount"], cost["currency"], Jsonb(cost["by_service"])))
        if self.w.monthly_budget:
            for share, severity in ((0.5, "warning"), (0.8, "critical")):
                self.report(c, f"cost:{share}", cost["amount"] >= share * self.w.monthly_budget, f"This month's cloud use passed {share:.0%} of the limit",
                            f"{cost['amount']:.2f} of {self.w.monthly_budget:.2f} {cost['currency']}", severity)

    def _azure_status(self, status: str) -> None:
        with self.db() as c:
            for key, value in (("azure_status", status), ("monthly_budget", self.w.monthly_budget or None)):
                c.execute("insert into settings (key, value) values (%s, %s) on conflict (key) do update set value = excluded.value, updated_at = now()", (key, Jsonb(value)))

    def retention(self) -> None:
        with self.db() as c:
            for table, old in RETENTION.items():
                c.execute(f"delete from {table} where {old}")     # constants above, never input
            # Contents no current or earlier version refers to; a day's grace for uploads whose item hasn't arrived yet.
            c.execute("""delete from blobs b where created_at < now() - interval '1 day'
                         and not exists (select 1 from sync_items i where i.user_id = b.user_id and i.app = b.app and b.sha256 = any(i.blobs))
                         and not exists (select 1 from sync_history h where h.user_id = b.user_id and h.app = b.app and b.sha256 = any(h.blobs))""")
            due = c.execute("select object from object_deletions where after < now() limit 500").fetchall()
        for d in due:
            objects.delete(self.w.object_store, d["object"])
            with self.db() as c:
                c.execute("delete from object_deletions where object = %s", (d["object"],))

    def run(self) -> None:
        every = {self.watch_database: 5, self.check_services: self.w.check_seconds, self.host: 15, self.databases: 60, self.security: 60, self.send_mail: 15,
                 self.backups: 30, self.cloud: 6 * 3600, self.retention: 3600}
        due = dict.fromkeys(every, 0.0)
        while True:
            for job, seconds in every.items():
                if self.database_failures and job != self.watch_database:
                    continue
                if time.monotonic() >= due[job]:
                    due[job] = time.monotonic() + seconds
                    try:
                        job()
                    except Exception as e:                    # one failing job must not stop the others
                        log.error("%s failed: %s", job.__name__, type(e).__name__)
            time.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    Worker(WorkerSettings()).run()
