"""A total loss, rehearsed on this computer: scripts/recovery-exercise.py [FOLDER WITH ARCHIVES]

Throws away the local Supabase with all its data, builds an empty one, and brings the newest archive back with nothing but the folder and the
key: the same steps as docs/DISASTER_RECOVERY.md, timed. Then every table and every stored file is compared with what was backed up, and
somebody signs in and synchronises. Never touches the live project. BACKUP_KEY, or the key from the login keychain."""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backup"), str(ROOT / "tests/live")]
import cloud_backup
from people import Project, people

DB = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "PersonalCloud-Backups/supabase"
if "BACKUP_KEY" not in os.environ:
    os.environ["BACKUP_KEY"] = subprocess.run(["security", "find-generic-password", "-s", "personal-cloud-recovery", "-a", "supabase-backup-key", "-w"], capture_output=True, text=True, check=True).stdout.strip()
archive, total = cloud_backup.newest(folder), time.monotonic()


def step(what: str, since: float) -> float:
    print(f"{time.monotonic() - since:6.1f} s  {what}", flush=True)
    return time.monotonic()


def run(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout


run("scripts/supabase.sh", "stop", "--no-backup")
at = step("everything gone", total)
total = at
run("scripts/dev.sh", "up")
at = step("an empty Supabase with this version's tables", at)
local = json.loads(run("scripts/supabase.sh", "status", "-o", "json"))
with psycopg.connect(DB, autocommit=True) as conn:                 # nothing may change the copy while it is compared
    jobs = [r[0] for r in conn.execute("select jobid from cron.job where active")]
    conn.execute("select cron.alter_job(jobid, active := false) from cron.job")
os.environ.update(TARGET_DB_URL=DB, TARGET_URL=local["API_URL"], TARGET_SECRET_KEY=local["SECRET_KEY"])
print("         " + cloud_backup.restore(archive))
at = step(f"{archive.name} restored", at)

state, _ = cloud_backup.unpack(archive)
with psycopg.connect(DB) as conn:
    there = cloud_backup.fingerprint(conn)
wrong = {t for t in state["tables"].keys() | there.keys() if state["tables"].get(t) != there.get(t)} - {"cloud.settings"}   # it got restored_at
for path, sha256 in state["files"].items():
    r = urllib.request.Request(f"{local['API_URL']}/storage/v1/object/files/{path}", headers={"apikey": local["SECRET_KEY"]})
    with urllib.request.urlopen(r, timeout=60) as answer:
        if hashlib.sha256(answer.read()).hexdigest() != sha256:
            wrong.add(path)
at = step(f"compared: {len(there)} tables, {sum(v[0] for v in there.values())} rows, {len(state['files'])} files; different: {sorted(wrong) or 'none'}", at)
with psycopg.connect(DB, autocommit=True) as conn:
    for job in jobs:
        conn.execute("select cron.alter_job(%s, active := true)", (job,))
with people(Project(True), 1) as [somebody]:
    somebody.sign_in()
    somebody.rpc("consent_give", app="northflint", policy_version="exercise")
    status, _ = somebody.rpc("sync_pull", app="northflint", since=0)
step("somebody signed in and synchronised", at)
step("from nothing to working", total)
sys.exit(bool(wrong) or status != 200)
