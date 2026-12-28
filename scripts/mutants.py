"""Breaks one rule at a time, in the local Supabase and in the Python client, and checks that the tests notice. Needs scripts/dev.sh up.

Each function or policy is replaced, tested and put back; the client is broken in a copy. The project's files are never edited."""
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/supabase"))
import psycopg
from conftest import DB

SQL = "\n".join(p.read_text() for p in sorted((ROOT / "supabase/migrations").glob("*.sql")))
SYNC, ACCOUNTS, OPS, BETA = "test_sync.py", "test_accounts.py", "test_operations.py", "test_beta.py"
# (what is broken, the function, old, new, tests)
MUTANTS = [
    ("ended sessions still work", "cloud.person", "where s.id = (claims ->> 'session_id')::uuid and s.user_id = uid", "right join (select 1) x on true where true", ACCOUNTS),
    ("suspension ignored", "cloud.person", "(u.banned_until is null or u.banned_until < now())", "true", ACCOUNTS),
    ("second factor not asked for", "cloud.person", "<> 'aal2'", "= 'never'", ACCOUNTS),
    ("stolen refresh token tolerated", "cloud.person", "bool_or(not r.revoked)", "true", ACCOUNTS),
    ("consent not required", "cloud.consented", "if not exists", "if false and not exists", SYNC),
    ("conflicts overwrite", "public.sync_push", "if current_version <> (ch ->> 'base_version')::int then", "if false then", SYNC),
    ("writes ignore a withdrawal in progress", "public.sync_push", "h.app = a.id for update;", "h.app = a.id;", SYNC),
    ("consent checked before the lock", "public.consent_withdraw", "for update;", ";", SYNC),
    ("plaintext accepted where devices encrypt", "cloud.decode_change", "if mode = 'encrypted' then", "if false then", SYNC),
    ("card data accepted", "cloud.decode_change", "'cvv', ", "", SYNC),
    ("half-finished uploads count", "public.sync_push", "and b.ready and", "and", SYNC),
    ("arrival of contents not checked", "public.file_done", "or not cloud.object_exists(path)", "", SYNC),
    ("no storage quota", "public.file_begin", "used + bytes > 50000000", "false", SYNC),
    ("files readable across applications", "public.file_path", "and b.app = app ", "", SYNC),
    ("garbage collector ignores history", "cloud.tidy", "b.sha256 = any (h.blobs)", "false", SYNC),
    ("history without limit", "public.sync_push", "h.version <= current_version - 10", "false", SYNC),
    ("no rate limit", "cloud.within_limit", "return n <= most;", "return true;", SYNC),
    ("recovery codes reusable", "public.recovery_code_use", "and r.used_at is null", "", ACCOUNTS),
    ("recovery codes of others accepted", "public.recovery_code_use", "where r.user_id = person and r.used_at is null\n    and r.code_hash = encode(sha256(convert_to(person ||", "where r.used_at is null\n    and r.code_hash = encode(sha256(convert_to(r.user_id ||", ACCOUNTS),
    ("recovery codes can be guessed", "public.recovery_code_use", "person::text, 10, 900", "person::text, 10000, 900", ACCOUNTS),
    ("others' devices can be ended", "public.device_end", " and s.user_id = uid", "", ACCOUNTS),
    ("anyone may administer", "public.admin", "if not exists (select 1 from cloud.admins", "if false and not exists (select 1 from cloud.admins", OPS),
    ("administration without second factor", "public.admin", "if auth.jwt() ->> 'aal' is distinct from 'aal2' or", "if false and", OPS),
    ("changes not recorded", "public.admin", "perform cloud.audit(what, about, args - 'id');", "", OPS),
    ("portal shows addresses", "public.admin", "left(u.email, 2) || '***@' || split_part(u.email, '@', 2)", "u.email", OPS),
    ("scopes ignored", "public.machine", "and scope = any (c.scopes)", "", OPS),
    ("revoked credentials work", "public.machine", "and c.revoked_at is null ", "", OPS),
    ("machines can pose as others", "public.ingest", "if owner_app <> app then", "if false then", OPS),
    ("old readings accepted", "public.ingest", "t not between now() - interval '24 hours'", "t not between now() - interval '24 years'", OPS),
    ("uptime ignores silent monitoring", "public.uptime", "interval '5 minutes'", "interval '5 years'", OPS),
    ("old backups unnoticed", "cloud.watch", "coalesce(age, 0) > 14", "coalesce(age, 0) > 1400", OPS),
    ("used codes work again", "public.code_check", "and x.used_at is null ", "", BETA),
    ("a code for one thing does another", "public.code_check", "and x.kind = kind ", "", BETA),
    ("two accounts with one code", "cloud.joined", "and c.used_at is null ", "", BETA),
    ("more accounts than places", "cloud.joined", ">= cloud.beta_places()", ">= 1000", BETA),
    ("invitations before it is ready", "public.beta", "if missing is not null then", "if false then", BETA),
    ("the beta page open to everybody", "public.beta", "if not out ? 'maintenance_notice' then return out; end if;", "", BETA),
    ("a reset leaves devices signed in", "public.reset_done", "delete from auth.sessions s where s.user_id = person;", "", BETA),
    ("usage shows single people", "cloud.count_usage", "x.people >= 3", "true", BETA),
    ("deleted people stay in the sign-in log", "cloud.forget", "or not exists (select 1 from auth.users u where u.id::text = coalesce(e.payload -> 'traits' ->> 'user_id', e.payload ->> 'actor_id'))", "", BETA),
    ("one person can fill the database", "cloud.stay_within_limits", "from cloud.sync_items i where i.user_id = new.user_id) > most", "from cloud.sync_items i where i.user_id = new.user_id) < 0", BETA),
    ("earlier versions can fill the database", "cloud.stay_within_limits", "and o.total > most", "and false", BETA),
]
CLIENT = [                                                       # noticed by 300 random histories (tests/scenarios.py)
    ("position stored before the data", """                self.db.execute("begin immediate")
                try:
                    for c""", """                self._set("cursor", str(r["cursor"]))
                self.db.execute("begin immediate")
                try:
                    for c"""),
    ("an edit during a push is forgotten", "dirty = (edit <> ?)", "dirty = (edit <> ? and 0)"),
    ("the base isn't updated", "set version = ?, base = ?, was", "set version = ?, base = coalesce(base, ?), was"),
    ("the server's copy simply wins", "if not dirty or mine == theirs:", "if True:"),
    ("the merge drops the other side", "                v = t\n            elif t == b:", "                v = m\n            elif t == b:"),
    ("two versions of a file are mixed", "if is_file:", "if False:"),
    ("a file known only by name isn't given up", "if not here:", "if False:"),
    ("an older version replaces a newer one", 'if row and c["version"] <= row[2]:', "if False:"),
    ("a new permission isn't noticed", 'if self._get("granted") not in (None, granted):', "if False:"),
]
STATEMENTS = [
    ("sync isolation policy missing", "alter policy own on cloud.sync_items using (true) with check (true)", "sync_items", SYNC),
    ("file isolation policy missing", "alter policy own on cloud.blobs using (true) with check (true)", "blobs", SYNC),
    ("a function open to everybody", "grant execute on function public.backup_state() to anon", "revoke execute on function public.backup_state() from anon", OPS),
    ("a table without protection", "alter table cloud.admins disable row level security", "alter table cloud.admins enable row level security", OPS),
]


def source(name: str) -> str:
    *_, m = re.finditer(rf"create (?:or replace )?function {re.escape(name)}\(.*?(?:\n?end )?\$\$;", SQL, re.S)      # the last one counts
    text = m[0].replace("create or replace function", "create function", 1)
    if text.count("$$") != 2:
        raise SystemExit(f"{name}: not one function")
    return text.replace("create function", "create or replace function", 1)


def policy(table: str) -> str:
    with psycopg.connect(DB) as c:
        q, w = c.execute("select qual, with_check from pg_policies where schemaname = 'cloud' and tablename = %s and policyname = 'own'", (table,)).fetchone()
    return f"alter policy own on cloud.{table} using ({q})" + (f" with check ({w})" if w else "")


def attempt(name: str, broken: str, whole: str, tests: str) -> bool:
    with psycopg.connect(DB, autocommit=True) as c:
        c.execute(broken)
        try:
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", str(ROOT / "tests/supabase" / tests)], capture_output=True, text=True, cwd=ROOT)
        finally:
            c.execute(whole)
    failed = [x.split("::")[1].split(" - ")[0] for x in r.stdout.splitlines() if x.startswith("FAILED")]
    print("caught  " if failed else "UNCLEAR " if " error" in r.stdout else "SURVIVED", name, "|", ", ".join(failed) or r.stdout[-200:].strip(), flush=True)
    return bool(failed)


def client(rule: tuple[str, str, str]) -> bool:
    name, old, new = rule
    text = (ROOT / "clients/python/personal_cloud.py").read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{name}: pattern found {text.count(old)} times")
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "personal_cloud.py").write_text(text.replace(old, new))
        r = subprocess.run([sys.executable, str(ROOT / "tests/scenarios.py"), "--count", "300", "--jobs", "2"], capture_output=True, text=True, env={**os.environ, "CLIENT": folder})
    failed = re.search(r"failed: (\d+)", r.stdout)
    caught = bool(failed and int(failed[1]))
    print("caught  " if caught else "SURVIVED", name, "|", f"{failed[1]} of 300 histories" if failed else r.stderr[-200:], flush=True)
    return caught


def main() -> int:
    only, results = sys.argv[1] if len(sys.argv) > 1 else "", []
    for name, function, old, new, tests in MUTANTS:
        if only in name:
            text = source(function)
            if text.count(old) != 1:
                raise SystemExit(f"{name}: pattern found {text.count(old)} times")
            results.append(attempt(name, text.replace(old, new), text, tests))
    for name, broken, whole, tests in STATEMENTS:
        if only in name:
            results.append(attempt(name, broken, whole if " " in whole else policy(whole), tests))
    # A test that fails anyway would "catch" everything: with every rule back in place, all of them must pass.
    whole = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", *sorted({str(ROOT / "tests/supabase" / m[-1]) for m in MUTANTS + STATEMENTS if only in m[0]})], capture_output=True, text=True, cwd=ROOT)
    if whole.returncode not in (0, 5):
        raise SystemExit(f"these results mean nothing, tests fail with nothing broken:\n{whole.stdout[-1500:]}")
    with ThreadPoolExecutor(3) as pool:
        results += pool.map(client, [c for c in CLIENT if only in c[0]])
    print(sum(results), "of", len(results), "caught")
    return not all(results)


if __name__ == "__main__":
    sys.exit(main())
