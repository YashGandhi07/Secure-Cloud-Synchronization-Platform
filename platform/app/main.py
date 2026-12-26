"""The platform API: one process behind the gateway."""
import asyncio
import json
import logging
import re
import secrets
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db, routes_admin, routes_apps, routes_auth
from . import security as sec
from .config import settings

log = logging.getLogger("platform")
MAX_BODY = 4 * 1024 * 1024
stats: dict = defaultdict(lambda: [0, 0.0, 0.0])
UI = Path(__file__).parent / "admin_ui"


def flush_stats() -> None:
    """Counts per minute, route template and status. Never a path with ids in it, an address or an account."""
    taken = [(k, stats.pop(k)) for k in list(stats)]
    if not taken:
        return
    with db.tx() as c, c.cursor() as cur:
        cur.executemany("""insert into request_stats as r (minute, route, status, count, total_ms, max_ms) values (to_timestamp(%s), %s, %s, %s, %s, %s)
                           on conflict (minute, route, status) do update set count = r.count + excluded.count, total_ms = r.total_ms + excluded.total_ms,
                           max_ms = greatest(r.max_ms, excluded.max_ms)""", [(m * 60, r, s, *v) for (m, r, s), v in taken])


async def _flusher():
    while True:
        await asyncio.sleep(10)
        try:
            await asyncio.to_thread(flush_stats)
        except Exception as e:
            log.error("request counts not saved: %s", type(e).__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    task = asyncio.create_task(_flusher())
    yield
    task.cancel()
    await asyncio.to_thread(flush_stats)
    db.close()


app = FastAPI(title="Personal Cloud Platform", version=settings().version, lifespan=lifespan,
              docs_url=None if settings().env == "production" else "/docs", redoc_url=None,
              openapi_url=None if settings().env == "production" else "/openapi.json")


@app.middleware("http")
async def observe(request: Request, call_next):
    started = time.perf_counter()
    given = re.fullmatch(r"00-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}", request.headers.get("traceparent", ""))
    trace = given[1] if given else secrets.token_hex(16)     # W3C trace context: one id across gateway, app and logs
    size = request.headers.get("content-length", "0")
    if not size.isdigit() or int(size) > MAX_BODY or "chunked" in request.headers.get("transfer-encoding", ""):
        response = JSONResponse({"detail": "Request too large."}, 413)
    else:
        try:
            response = await call_next(request)
        except Exception as e:
            # The type and place, never the message: database errors can quote the values involved.
            tb = e.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            where = f"{type(e).__name__} at {Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}"
            await asyncio.to_thread(_record_error, where, trace)
            response = JSONResponse({"detail": "Something went wrong.", "trace_id": trace}, 500)
    ms = (time.perf_counter() - started) * 1000
    route = getattr(request.scope.get("route"), "path", "(no route)")
    s = stats[(int(time.time() // 60), f"{request.method} {route}", response.status_code)]
    s[0], s[1], s[2] = s[0] + 1, s[1] + ms, max(s[2], ms)
    if route != "/healthz":
        log.info(json.dumps({"trace": trace, "method": request.method, "route": route, "status": response.status_code, "ms": round(ms, 1)}))
    h = response.headers
    h["X-Trace-Id"] = trace
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["X-Frame-Options"] = "DENY"
    h.setdefault("Cache-Control", "no-store")
    if not request.url.path.startswith("/docs"):
        h["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    return response


def _record_error(where: str, trace: str) -> None:
    log.error("unhandled %s trace=%s", where, trace)
    try:
        with db.tx() as c:
            c.execute("insert into error_logs (app, level, message, trace_id) values ('platform', 'error', %s, %s)", (where, trace))
    except Exception:
        log.error("error log not saved")


@app.get("/healthz")
def healthz():
    """Healthy means the database answered, not just that this process is up."""
    try:
        with db.tx() as c:
            c.execute("select 1")
    except Exception:
        return JSONResponse({"status": "database unavailable"}, 503)
    return {"status": "ok", "version": settings().version}


@app.get("/v1/uptime")
def uptime():
    """For a watcher outside this server, which needs no account: 503 while something needs the owner. Yes or no only.
    The worker raises every alert, so its own silence has to be noticed here. Security incidents don't count: a stranger
    could cause those on purpose and read the effect."""
    try:
        with db.tx() as c:
            r = c.execute("""select coalesce((select last_seen > now() - interval '5 minutes' from sources where id = 'db-platform'), false) as monitoring,
                             not exists (select 1 from incidents where resolved_at is null and severity = 'critical' and subject not like 'security:%') as healthy""").fetchone()
    except Exception:
        return JSONResponse({"database": False}, 503)
    return JSONResponse({"database": True, **r}, 200 if all(r.values()) else 503)


@app.get("/.well-known/jwks.json")
def keys():
    return sec.jwks()


@app.get("/admin", include_in_schema=False)
def portal():
    return FileResponse(UI / "index.html")


for module in (routes_auth, routes_apps, routes_admin):
    app.include_router(module.router)
app.mount("/admin/static", StaticFiles(directory=UI, check_dir=False), name="admin_ui")
