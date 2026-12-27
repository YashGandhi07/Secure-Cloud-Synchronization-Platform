"""Breaks one security rule at a time in the local Supabase and checks that the test suite notices. Needs scripts/dev.sh up.

Each function or policy is replaced, tested and put back; the project's files are never edited."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/supabase"))
import psycopg
from conftest import DB

SQL = "\n".join(p.read_text() for p in sorted((ROOT / "supabase/migrations").glob("*.sql")))
SYNC, ACCOUNTS, OPS = "test_sync.py", "test_accounts.py", "test_operations.py"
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
    ("no storage quota", "public.file_begin", "used + bytes > 200000000", "false", SYNC),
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
]
STATEMENTS = [
    ("sync isolation policy missing", "alter policy own on cloud.sync_items using (true) with check (true)", "sync_items", SYNC),
    ("file isolation policy missing", "alter policy own on cloud.blobs using (true) with check (true)", "blobs", SYNC),
    ("a function open to everybody", "grant execute on function public.backup_state() to anon", "revoke execute on function public.backup_state() from anon", OPS),
    ("a table without protection", "alter table cloud.admins disable row level security", "alter table cloud.admins enable row level security", OPS),
]


def source(name: str) -> str:
    m = re.search(rf"create function {re.escape(name)}\(.*?(?:\n?end )?\$\$;", SQL, re.S)
    text = m[0]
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
    print("caught  " if failed else "SURVIVED", name, "|", ", ".join(failed) or r.stdout[-200:].strip(), flush=True)
    return bool(failed)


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
    print(sum(results), "of", len(results), "caught")
    return not all(results)


if __name__ == "__main__":
    sys.exit(main())
