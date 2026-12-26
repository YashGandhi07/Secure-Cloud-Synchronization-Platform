"""Who is calling: a signed-in user, an administrator, or an application's credential."""
import asyncio
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

import psycopg
from fastapi import Depends, Header, HTTPException, Request

from . import db
from . import security as sec
from .config import settings


@dataclass
class Caller:
    user: dict
    session: dict
    db: psycopg.Connection


def _bearer(authorization: str) -> str:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sign in first.")
    return token


def identify(authorization: str) -> tuple[dict, dict]:
    claims = sec.read_access_token(_bearer(authorization))
    with db.tx(user_id=claims["sub"]) as c:              # checked every time, so sign-out is immediate
        session = c.execute("select * from sessions where id = %s and revoked_at is null and expires_at > now()", (claims["sid"],)).fetchone()
        if session and not session["received"] and claims.get("gen") == session["generation"]:
            c.execute("update sessions set received = true where id = %s and generation = %s", (session["id"], session["generation"]))
        user = c.execute("select * from users where id = %s and disabled_at is null", (claims["sub"],)).fetchone()
    if not session or not user:
        raise HTTPException(401, "Sign in again.")
    return user, session


_gate = asyncio.Semaphore(db.HELD)


async def admitted() -> AsyncIterator[None]:
    """Waits here, without a thread or a connection, until a held connection is free."""
    async with _gate:
        yield


# scope="function": the transaction ends before the reply is sent. By default FastAPI would answer first and commit
# afterwards, so a device could hear "saved" about a change that was then lost.
ADMITTED = Depends(admitted, scope="function")


def caller(authorization: str = Header(""), _: None = ADMITTED) -> Iterator[Caller]:
    user, session = identify(authorization)
    with db.tx(user_id=user["id"], held=True) as c:
        yield Caller(user, session, c)


def admin(authorization: str = Header(""), _: None = ADMITTED) -> Iterator[Caller]:
    user, session = identify(authorization)
    if user["role"] != "admin":
        sec.event("admin_refused", user["id"])
        raise HTTPException(403, "Administrators only.")
    with db.tx(user_id=user["id"]) as c:
        fresh = c.execute("select mfa_at > now() - make_interval(hours => %s) as ok from sessions where id = %s",
                          (settings().admin_mfa_hours, session["id"])).fetchone()
    if not user["mfa_enabled"] or not fresh or not fresh["ok"]:
        raise HTTPException(403, "This needs a sign-in with your second factor.")
    with db.tx(user_id=user["id"], mode="admin", held=True) as c:
        yield Caller(user, session, c)


SIGNED_IN, ADMIN = Depends(caller, scope="function"), Depends(admin, scope="function")


def app_credential(scope: str):
    def check(request: Request, authorization: str = Header("")) -> str:
        with db.tx() as c:
            row = c.execute("""update app_credentials set last_used_at = now()
                               where secret_hash = %s and revoked_at is null and %s = any(scopes) returning app""",
                            (sec.token_hash(_bearer(authorization)), scope)).fetchone()
        if not row:
            sec.limit("credential", sec.client_address(request), 30, 600)
            raise HTTPException(401, "Unknown credential, or not allowed to do this.")
        return row["app"]
    return Depends(check)
