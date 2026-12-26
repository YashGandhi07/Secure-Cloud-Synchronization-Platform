"""Commands for the server console. They need the owner's database URL, which the API never has.

    python -m app.manage create-admin EMAIL       asks for the password; never takes it as an argument
    python -m app.manage recover-admin EMAIL      new password, second factor off, every device signed out
    python -m app.manage invite-admin EMAIL       for servers without a terminal: prints a code, valid once for 10 minutes,
                                                  with which the owner chooses a password in the portal
    python -m app.manage recover-by-code EMAIL    the same for a lost second factor: turns it off, signs every device out
    python -m app.manage invite-person EMAIL      the same for an ordinary account, while registration is closed
    python -m app.manage credential APP LABEL SCOPE[,SCOPE]
    python -m app.manage deployment VERSION deployed|failed|rolled_back
    python -m app.manage service NAME APP URL     a health address the worker should check
"""
import getpass
import os
import sys

import psycopg

from . import security as sec


def _password(email: str) -> str:
    if not sys.stdin.isatty():
        sys.exit("Run this in a terminal: the password is typed, not piped.")
    first = getpass.getpass("New password: ")
    sec.check_password_rules(first, email)
    if getpass.getpass("Again: ") != first:
        sys.exit("They don't match.")
    return sec.hash_password(first)


def create_admin(conn, email: str, hashed: str) -> None:
    conn.execute("insert into users (email, email_verified_at, password_hash, role, display_name) values (%s, now(), %s, 'admin', 'Administrator')", (email.lower(), hashed))
    conn.execute("insert into audit_log (actor, action) values ('console', 'admin.create')")


def invite(conn, email: str, role: str = "admin") -> str:
    """Creates the account if needed, or lets an existing one choose a new password. The second factor stays as it is."""
    email = email.lower()
    row = conn.execute("""insert into users (email, email_verified_at, password_hash, role, display_name) values (%s, now(), 'none', %s, %s)
                          on conflict (email) do update set email = excluded.email where users.role = excluded.role returning id""", (email, role, "Administrator" if role == "admin" else "")).fetchone()
    if not row:
        sys.exit("That address belongs to another kind of account.")
    code = sec.new_code()
    conn.execute("""insert into email_codes (email, purpose, code_hash, expires_at) values (%s, 'reset', %s, now() + interval '10 minutes') on conflict (email, purpose)
                    do update set code_hash = excluded.code_hash, attempts = 0, expires_at = excluded.expires_at""", (email, sec.keyed_hash(f"{email}:{code}", "reset")))
    conn.execute("insert into audit_log (actor, action, target) values ('console', %s, %s)", (f"{role}.invite", str(row[0])))
    return code


def recover_admin(conn, email: str, hashed: str) -> bool:
    row = conn.execute("""update users set password_hash = %s, mfa_enabled = false, mfa_secret = null, mfa_last_step = null, disabled_at = null
                          where email = %s and role = 'admin' returning id""", (hashed, email.lower())).fetchone()
    if row:
        conn.execute("update sessions set revoked_at = now() where user_id = %s and revoked_at is null", (row[0],))
        conn.execute("insert into audit_log (actor, action, target) values ('console', 'admin.recover', %s)", (str(row[0]),))
    return bool(row)


def credential(conn, app: str, label: str, scopes: list[str]) -> str:
    secret = sec.new_token("pca")
    conn.execute("insert into app_credentials (app, label, secret_hash, scopes) values (%s, %s, %s, %s)", (app, label, sec.token_hash(secret), scopes))
    conn.execute("insert into audit_log (actor, action, target) values ('console', 'credential.create', %s)", (app,))
    return secret


def main(argv: list[str]) -> None:
    with psycopg.connect(os.environ["PLATFORM_OWNER_URL"]) as conn:
        match argv:
            case ["create-admin", email]:
                create_admin(conn, email, _password(email))
                print("Created. Sign in at /admin and turn on the second factor; nothing else works until then.")
            case ["invite-admin", email]:
                print(invite(conn, email))
            case ["invite-person", email]:
                print(invite(conn, email, "user"))
            case ["recover-admin", email]:
                print("Done." if recover_admin(conn, email, _password(email)) else "No such administrator.")
            case ["recover-by-code", email]:
                if not recover_admin(conn, email, "none"):
                    sys.exit("No such administrator.")
                print(invite(conn, email))
            case ["credential", app, label, scopes]:
                print(credential(conn, app, label, scopes.split(",")))
            case ["service", name, app, url]:
                conn.execute("insert into services (name, app, url) values (%s, %s, %s) on conflict (name) do update set app = excluded.app, url = excluded.url, enabled = true", (name, app, url))
                print("Saved.")
            case ["deployment", version, status]:
                conn.execute("insert into deployments (app, version, status) values ('platform', %s, %s)", (version, status))
            case _:
                sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
