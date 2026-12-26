"""Creates one database and separate roles per application. Safe to run again. Used as the server's administrator.

Each application's roles can connect to its own database and no other. PLATFORM_ROLE_PASSWORDS is JSON: role -> password."""
import json
import os

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

APPS = ("northflint", "integritycore")


def provision(url: str, passwords: dict[str, str]) -> None:
    with psycopg.connect(url, autocommit=True) as c:
        roles = {r[0] for r in c.execute("select rolname from pg_roles")}
        existing = {r[0] for r in c.execute("select datname from pg_database")}

        def role(name: str) -> None:
            if name not in roles:
                c.execute(sql.SQL("create role {} login nosuperuser nocreatedb nocreaterole").format(sql.Identifier(name)))
            c.execute(sql.SQL("alter role {} password {}").format(sql.Identifier(name), sql.Literal(passwords[name])))
        role("platform_api")
        if "platform" not in existing:
            c.execute("create database platform")
        for app in APPS:
            role(f"{app}_owner")
            role(f"{app}_app")
            c.execute(sql.SQL("grant {} to current_user").format(sql.Identifier(f"{app}_owner")))
            if app not in existing:
                c.execute(sql.SQL("create database {} owner {}").format(sql.Identifier(app), sql.Identifier(f"{app}_owner")))
        for db, users in {"platform": ("platform_api",), **{a: (f"{a}_owner", f"{a}_app") for a in APPS}}.items():
            c.execute(sql.SQL("revoke all on database {} from public").format(sql.Identifier(db)))
            for u in users:
                c.execute(sql.SQL("grant connect on database {} to {}").format(sql.Identifier(db), sql.Identifier(u)))
    for db in ("platform", *APPS):
        with psycopg.connect(make_conninfo(url, dbname=db), autocommit=True) as c:
            c.execute("revoke create on schema public from public")
            if db != "platform":
                c.execute(sql.SQL("grant usage, create on schema public to {}").format(sql.Identifier(f"{db}_owner")))
                c.execute(sql.SQL("grant usage on schema public to {}").format(sql.Identifier(f"{db}_app")))


if __name__ == "__main__":
    provision(os.environ["PLATFORM_ADMIN_URL"], json.loads(os.environ["PLATFORM_ROLE_PASSWORDS"]))
    print("databases and roles ready")
