"""Breaks one security rule at a time and checks that the test suite notices. Works on copies; the project is never edited."""
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MUTANTS = [
    ("consent not required", "app/routes_apps.py", "if not conn.execute(\"select 1 from consents where app = %s and revoked_at is null\", (app,)).fetchone():", "if False:"),
    ("conflicts overwrite", "app/routes_apps.py", "if version != ch.base_version:", "if False:"),
    ("writers not ordered", "app/routes_apps.py", "app = %s for update\", (uid, app)", "app = %s\", (uid, app)"),
    ("plaintext accepted where devices encrypt", "app/routes_apps.py", 'if app["sync_mode"] == "encrypted":', "if False:"),
    ("app tokens accepted by platform", "app/security.py", 'audience="platform",\n', 'audience=["platform", "northflint"],\n'),
    ("codes reusable", "app/security.py", "(last_step is None or s > last_step) and ", "", ("app/routes_auth.py", " and coalesce(mfa_last_step, 0) < %s returning id\", (step, user[\"id\"], step)", " returning id\", (step, user[\"id\"])")),
    ("files readable across applications", "app/routes_apps.py", "select object from blobs where app = %s and sha256 = %s\", (app, sha256)", "select object from blobs where sha256 = %s\", (sha256,)"),
    ("file isolation policy missing", "migrations/0001_initial.sql", "create policy own on blobs using (user_id = current_uid())", "create policy own on blobs using (true)"),
    ("garbage collector ignores history", "app/worker.py", "b.sha256 = any(h.blobs)", "false"),
    ("stolen refresh tolerated", "app/routes_auth.py", "stolen = bool(s) and s[\"refresh_hash\"] != old and s[\"received\"]", "stolen = False"),
    ("admin without second factor", "app/deps.py", 'if not user["mfa_enabled"] or not fresh or not fresh["ok"]:', "if False:"),
    ("admin role unchecked", "app/deps.py", 'if user["role"] != "admin":', "if False:"),
    ("scopes ignored", "app/deps.py", "and %s = any(scopes)", "and %s is not null"),
    ("sync isolation policy missing", "migrations/0001_initial.sql", "create policy own on sync_items using (user_id = current_uid())", "create policy own on sync_items using (true)"),
    ("audit log editable", "migrations/0001_initial.sql", "revoke update, delete, truncate on audit_log, security_events from platform_api;", ""),
    ("truncation unnoticed", "app/backup.py", "_aad(file_id, index, not header)", "_aad(file_id, index, False)"),
    ("drill trusts exit code", "app/backup.py", '.get(t) != restored.get(t)]', '.get(t) == "never"]'),
    ("reply before commit", "app/deps.py", 'SIGNED_IN, ADMIN = Depends(caller, scope="function"), Depends(admin, scope="function")', 'SIGNED_IN, ADMIN = Depends(caller), Depends(admin)',
     ("app/deps.py", 'ADMITTED = Depends(admitted, scope="function")', 'ADMITTED = Depends(admitted)')),
    ("held and short connections share a pool", "app/db.py", "pool(held).connection()", "pool(True).connection()"),
    ("nobody queues for a connection", "app/deps.py", "asyncio.Semaphore(db.HELD)", "asyncio.Semaphore(999)"),
    ("uptime ignores a silent worker", "app/main.py", "last_seen > now() - interval '5 minutes'", "true"),
    ("uptime reveals attacks", "app/main.py", " and subject not like 'security:%'", ""),
    ("one kind of account can take over another", "app/manage.py", " where users.role = excluded.role", ""),
    ("error text leaked", "app/main.py", 'where = f"{type(e).__name__} at', 'where = f"{e} {type(e).__name__} at'),
]


def run(m) -> tuple[str, bool, str]:
    name, *first, extra = m if len(m) == 5 else (*m, None)
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(ROOT / "platform", f"{tmp}/platform", ignore=shutil.ignore_patterns(".venv", "__pycache__"))
        shutil.copytree(ROOT / "scripts", f"{tmp}/scripts")
        for file, old, new in filter(None, (first, extra)):
            p = Path(tmp, "platform", file)
            text = p.read_text()
            if text.count(old) != 1:
                return name, False, f"pattern found {text.count(old)} times"
            p.write_text(text.replace(old, new))
        script = Path(tmp, "scripts/test.sh")
        tag = "mut" + str(abs(hash(name)))[:8]
        script.write_text(script.read_text().replace("personal-cloud/platform:test", f"personal-cloud/{tag}").replace("pc-test-$$", f"pc-{tag}").replace("pytest -q", "pytest -q -x").replace("ruff check --no-cache --output-format concise app tests && ", ""))
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True)
        subprocess.run(["docker", "rmi", "-f", f"personal-cloud/{tag}"], capture_output=True)
        failed = [line.split(" - ")[0] for line in r.stdout.splitlines() if line.startswith("FAILED")]
        return name, bool(failed), ", ".join(f.split("::")[-1] for f in failed[:2]) or (r.stdout + r.stderr)[-300:]


if __name__ == "__main__":
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(run, [m for m in MUTANTS if len(sys.argv) < 2 or sys.argv[1] in m[0]]))
    for name, caught, detail in results:
        print("caught  " if caught else "SURVIVED", name, "|", detail)
    sys.exit(any(not c for _, c, _ in results))
