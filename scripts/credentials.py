"""Creates or replaces the credentials of the live project and puts each where it's used: credentials.py PROJECT_REF [--move ARCHIVE]

  backup_reader's password   -> GitHub secret BACKUP_DB_URL, login keychain
  credential "backup"        -> GitHub secret BACKUP_TOKEN, login keychain
  BACKUP_KEY                 -> GitHub secret, login keychain; made once and never replaced, because old archives need it
  credential "collect"       -> made and kept inside the database (Vault)
  variable CLOUD_URL         -> GitHub
  address, publishable key   -> portal/cloud.json (neither is a secret)

Nothing is printed or written to a file. The database only gets the hash of a password. Run it again to replace everything but the key.
--move runs move-from-azure.py through a role that exists only for that long. Needs "scripts/supabase.sh login" and "gh auth login"."""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEYCHAIN = "personal-cloud-recovery"
RIGHTS = ["usage on schema cloud", "select, insert, update on all tables in schema cloud", "usage, select, update on all sequences in schema cloud", "execute on all functions in schema cloud"]


def run(*command: str, text: str | None = None, env: dict | None = None) -> str:
    r = subprocess.run(command, input=text, capture_output=True, text=True, cwd=ROOT, env={**os.environ, **(env or {})})
    if r.returncode:
        raise SystemExit(f"{Path(command[0]).name} {command[1]} failed")             # its output could quote a secret
    return r.stdout


def sql(statement: str) -> list[dict]:
    return json.loads(run("scripts/supabase.sh", "db", "query", "--remote", "--yes", "--output-format", "json", "--file", "/dev/stdin", text=statement)).get("rows") or []


def scram(password: str) -> str:
    """What PostgreSQL would store for this password, so that the password itself never reaches a statement or a log."""
    salt, rounds = secrets.token_bytes(16), 4096
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    return f"SCRAM-SHA-256${rounds}:{base64.b64encode(salt).decode()}${base64.b64encode(stored).decode()}:{base64.b64encode(hmac.digest(salted, b'Server Key', 'sha256')).decode()}"


def keep(account: str, value: str) -> None:
    run("security", "-i", text=f'add-generic-password -U -s {KEYCHAIN} -a {account} -w "{value}"\n')
    if kept(account) != value:
        raise SystemExit(f"the keychain didn't keep {account}")


def kept(account: str) -> str | None:
    r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", account, "-w"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ref")
    p.add_argument("--move", type=Path)
    a = p.parse_args()
    api = f"https://{a.ref}.supabase.co/functions/v1/api"
    pooler = (ROOT / "supabase/.temp/pooler-url").read_text().strip().split("@")[1]
    if a.ref != (ROOT / "supabase/.temp/project-ref").read_text().strip():
        sys.exit("another project is linked: scripts/supabase.sh link --project-ref " + a.ref)

    if a.move:
        password, mover = secrets.token_urlsafe(32), f"mover_{secrets.token_hex(4)}"        # a new name each time: the pooler may still hold sessions of the last one
        old = json.loads(base64.b64decode(kept("platform-env") or ""))
        keys = json.loads(run("scripts/supabase.sh", "projects", "api-keys", "--project-ref", a.ref, "--reveal", "--output-format", "json"))
        secret = next(k["api_key"] for k in keys["keys"] if k["type"] == "secret")
        until = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
        sql(f"create role {mover} login bypassrls connection limit 3 password '{scram(password)}' valid until '{until}'")
        try:
            for right in RIGHTS:
                sql(f"grant {right} to {mover}")
            r = subprocess.run([sys.executable, "scripts/move-from-azure.py", str(a.move)], cwd=ROOT, env={
                **os.environ, "OLD_BACKUP_KEY": old["BACKUP_KEY"], "TARGET_DB_URL": f"postgresql://{mover}.{a.ref}:{password}@{pooler}?sslmode=require",
                "TARGET_URL": f"https://{a.ref}.supabase.co", "TARGET_SECRET_KEY": secret})
        finally:
            for right in RIGHTS:
                sql(f"revoke {right} from {mover}")
            sql(f"drop role {mover}")
        sys.exit(r.returncode)

    if not (key := kept("supabase-backup-key")):
        key = base64.b64encode(secrets.token_bytes(32)).decode()
        keep("supabase-backup-key", key)
    password = secrets.token_urlsafe(32)
    sql(f"alter role backup_reader password '{scram(password)}';")
    url = f"postgresql://backup_reader.{a.ref}:{password}@{pooler}?sslmode=require"
    sql("update cloud.app_credentials set revoked_at = now() where app = 'platform' and label in ('Backups', 'Collector') and revoked_at is null")
    sql("delete from vault.secrets where name in ('api_url', 'collector_key')")
    sql(f"select vault.create_secret('{api}', 'api_url')")
    sql("select vault.create_secret(cloud.new_credential('platform', 'Collector', '{collect}') ->> 'secret', 'collector_key')")
    token = sql("select cloud.new_credential('platform', 'Backups', '{backup}') ->> 'secret' as secret")[0]["secret"]
    keep("supabase-backup-url", url)
    keep("supabase-backup-token", token)
    for name, value in (("BACKUP_KEY", key), ("BACKUP_DB_URL", url), ("BACKUP_TOKEN", token)):
        run("gh", "secret", "set", name, text=value)
    run("gh", "variable", "set", "CLOUD_URL", "--body", api)
    keys = json.loads(run("scripts/supabase.sh", "projects", "api-keys", "--project-ref", a.ref, "--output-format", "json"))["keys"]
    (ROOT / "portal/cloud.json").write_text(json.dumps({"name": "live", "url": f"https://{a.ref}.supabase.co", "key": next(k["api_key"] for k in keys if k["type"] == "publishable")}))
    print("credentials replaced and stored")


if __name__ == "__main__":
    main()
