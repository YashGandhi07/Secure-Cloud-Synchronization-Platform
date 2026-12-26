"""Accounts, sign-in, second factor, sessions and single sign-on."""
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import db, mail
from . import security as sec
from .config import settings
from .deps import SIGNED_IN, Caller

router = APIRouter(prefix="/v1", tags=["accounts"])


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Email(Body):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

    @field_validator("email")
    @classmethod
    def lower(cls, v: str) -> str:
        return v.strip().lower()


class Register(Email):
    password: str = Field(max_length=128)
    display_name: str = Field("", max_length=60)


class Verify(Email):
    code: str = Field(pattern=r"^\d{8}$")


class Reset(Verify):
    password: str = Field(max_length=128)


class Login(Email):
    password: str = Field(max_length=128)
    device_name: str = Field("Unknown device", max_length=80)
    second_factor: str = Field("", max_length=32)


class Refresh(Body):
    refresh_token: str = Field(max_length=100)


class Password(Body):
    password: str = Field(max_length=128)


class Code(Body):
    code: str = Field(pattern=r"^\d{6}$")


class AppToken(Body):
    app: str = Field(max_length=31)


def _mail_code(email: str, purpose: str, jobs: BackgroundTasks) -> None:
    code = sec.new_code()
    with db.tx(mode="auth") as c:
        c.execute("""insert into email_codes (email, purpose, code_hash, expires_at) values (%s, %s, %s, now() + interval '10 minutes')
                     on conflict (email, purpose) do update set code_hash = excluded.code_hash, attempts = 0, expires_at = excluded.expires_at""",
                  (email, purpose, sec.keyed_hash(f"{email}:{code}", purpose)))
    title = "Confirm your account" if purpose == "verify" else "Reset your password"
    jobs.add_task(mail.send, email, title, f"Your code is {code}. It works once, for 10 minutes.\nIf you didn't ask for this, ignore this email.")


def _use_code(email: str, purpose: str, code: str) -> None:
    with db.tx(mode="auth") as c:                            # the attempt is counted even though the request then fails
        row = c.execute("""update email_codes set attempts = attempts + 1 where email = %s and purpose = %s
                           and expires_at > now() and attempts < 5 returning code_hash""", (email, purpose)).fetchone()
        good = bool(row) and sec.hmac.compare_digest(row["code_hash"], sec.keyed_hash(f"{email}:{code}", purpose))
        if good:
            c.execute("delete from email_codes where email = %s and purpose = %s", (email, purpose))
    if not good:
        raise HTTPException(400, "That code is wrong or has expired.")


@router.post("/auth/register", status_code=202)
def register(body: Register, request: Request, jobs: BackgroundTasks):
    """Same answer whether or not the address already has an account."""
    sec.limit("register", sec.client_address(request), 10, 3600)
    with db.tx() as c:
        is_open = c.execute("select value from settings where key = 'registration_open'").fetchone()["value"]
    if not is_open or not mail.configured():
        raise HTTPException(503, "New accounts aren't open yet.")
    sec.check_password_rules(body.password, body.email)
    sec.limit("mail", body.email, 5, 3600)
    hashed = sec.hash_password(body.password)
    with db.tx(mode="auth") as c:
        # An unconfirmed account may be registered again; a confirmed one is never touched.
        row = c.execute("""insert into users (email, password_hash, display_name) values (%s, %s, %s)
                           on conflict (email) do update set password_hash = excluded.password_hash, display_name = excluded.display_name
                           where users.email_verified_at is null returning id""", (body.email, hashed, body.display_name)).fetchone()
    if row:
        _mail_code(body.email, "verify", jobs)
    else:
        jobs.add_task(mail.send, body.email, "You already have an account", "Someone tried to register with this address. You already have an account; you can sign in or reset your password.")
    return {"message": "Check your email for a code."}


@router.post("/auth/verify")
def verify(body: Verify, request: Request):
    sec.limit("verify", sec.client_address(request), 20, 600)
    _use_code(body.email, "verify", body.code)
    with db.tx(mode="auth") as c:
        user = c.execute("update users set email_verified_at = now() where email = %s returning id", (body.email,)).fetchone()
    sec.event("account_confirmed", user["id"], sec.client_address(request))
    return {"message": "Confirmed. You can sign in."}


@router.post("/auth/reset/request", status_code=202)
def reset_request(body: Email, request: Request, jobs: BackgroundTasks):
    sec.limit("reset", sec.client_address(request), 10, 3600)
    sec.limit("mail", body.email, 5, 3600)
    if not mail.configured():
        raise HTTPException(503, "Email isn't available yet.")
    with db.tx(mode="auth") as c:
        known = c.execute("select 1 from users where email = %s and email_verified_at is not null", (body.email,)).fetchone()
    if known:
        _mail_code(body.email, "reset", jobs)
    return {"message": "If that address has an account, we've emailed it a code."}


@router.post("/auth/reset")
def reset(body: Reset, request: Request):
    """Changes the password and signs out every device. The second factor stays on."""
    sec.limit("verify", sec.client_address(request), 20, 600)
    sec.check_password_rules(body.password, body.email)
    _use_code(body.email, "reset", body.code)
    with db.tx(mode="auth") as c:
        user = c.execute("update users set password_hash = %s where email = %s returning id", (sec.hash_password(body.password), body.email)).fetchone()
        c.execute("update sessions set revoked_at = now() where user_id = %s and revoked_at is null", (user["id"],))
    sec.event("password_reset", user["id"], sec.client_address(request))
    return {"message": "Password changed. Sign in again."}


def _second_factor(c, user: dict, value: str) -> bool:
    if value.isdigit() and len(value) == 6:
        step = sec.totp_step(sec.unseal(user["mfa_secret"]), value, user["mfa_last_step"])
        return step is not None and c.execute(
            "update users set mfa_last_step = %s where id = %s and coalesce(mfa_last_step, 0) < %s returning id", (step, user["id"], step)).fetchone() is not None
    return c.execute("update recovery_codes set used_at = now() where user_id = %s and code_hash = %s and used_at is null returning 1",
                     (user["id"], sec.keyed_hash(value.strip().lower(), "recovery"))).fetchone() is not None


@router.post("/auth/login")
def login(body: Login, request: Request):
    who = sec.client_address(request)
    sec.limit("login", who, 20, 900)
    sec.limit("login", body.email, 10, 900)
    with db.tx(mode="auth") as c:
        user = c.execute("select * from users where email = %s", (body.email,)).fetchone()
    good = sec.verify_password(user["password_hash"] if user else None, body.password)
    if not good or user["disabled_at"] or not user["email_verified_at"]:
        sec.event("sign_in_failed", user["id"] if user else None, who)
        raise HTTPException(401, "Wrong email or password.")
    if user["mfa_enabled"] and not body.second_factor:
        return {"second_factor_required": True}
    refresh = sec.new_token("pcr")
    with db.tx(mode="auth") as c:
        proved = user["mfa_enabled"] and _second_factor(c, user, body.second_factor)
        if proved or not user["mfa_enabled"]:
            session = c.execute("""insert into sessions (user_id, device_name, refresh_hash, mfa_at, expires_at)
                                   values (%s, %s, %s, case when %s then now() end, now() + make_interval(days => %s)) returning id""",
                                (user["id"], body.device_name, sec.token_hash(refresh), proved, settings().refresh_days)).fetchone()
    if user["mfa_enabled"] and not proved:
        sec.event("second_factor_failed", user["id"], who)
        raise HTTPException(401, "That second factor is wrong or was already used.")
    sec.event("signed_in", user["id"], who)
    return {"access_token": sec.access_token(user["id"], session["id"]), "refresh_token": refresh, "expires_in": settings().access_minutes * 60}


@router.post("/auth/refresh")
def refresh(body: Refresh, request: Request):
    """Every use replaces the token. The replaced one works again only while the client hasn't used its replacement: that
    is a reply lost on a bad connection. After that, its return means a copy exists, and the session ends."""
    sec.limit("refresh", sec.client_address(request), 120, 600)
    old, new = sec.token_hash(body.refresh_token), sec.new_token("pcr")
    with db.tx(mode="auth") as c:
        s = c.execute("""select s.* from sessions s join users u on u.id = s.user_id where %s in (s.refresh_hash, s.previous_refresh_hash)
                         and s.revoked_at is null and s.expires_at > now() and u.disabled_at is null for update of s""", (old,)).fetchone()
        stolen = bool(s) and s["refresh_hash"] != old and s["received"]
        if stolen:
            c.execute("update sessions set revoked_at = now() where id = %s", (s["id"],))
        elif s:
            c.execute("""update sessions set previous_refresh_hash = %s, refresh_hash = %s, generation = generation + 1, received = false, last_seen_at = now()
                         where id = %s""", (old, sec.token_hash(new), s["id"]))
    if stolen:
        sec.event("refresh_token_reused", s["user_id"], sec.client_address(request))
    if stolen or not s:
        raise HTTPException(401, "Sign in again.")
    return {"access_token": sec.access_token(s["user_id"], s["id"], generation=s["generation"] + 1), "refresh_token": new, "expires_in": settings().access_minutes * 60}


@router.post("/auth/logout", status_code=204)
def logout(c: Caller = SIGNED_IN):
    c.db.execute("update sessions set revoked_at = now() where id = %s", (c.session["id"],))


@router.post("/sso/token")
def app_token(body: AppToken, c: Caller = SIGNED_IN):
    """Single sign-on: a signed-in person gets a short-lived token that only the named application accepts."""
    if body.app == "platform" or not c.db.execute("select 1 from apps where id = %s", (body.app,)).fetchone():
        raise HTTPException(404, "No such application.")
    return {"access_token": sec.access_token(c.user["id"], c.session["id"], body.app), "expires_in": settings().access_minutes * 60}


@router.get("/me")
def me(c: Caller = SIGNED_IN):
    return {k: c.user[k] for k in ("id", "email", "display_name", "role", "mfa_enabled", "created_at")}


@router.get("/me/sessions")
def sessions(c: Caller = SIGNED_IN):
    rows = c.db.execute("select id, device_name, created_at, last_seen_at from sessions where revoked_at is null and expires_at > now() order by last_seen_at desc")
    return [{**r, "current": r["id"] == c.session["id"]} for r in rows]


@router.delete("/me/sessions/{session_id}", status_code=204)
def end_session(session_id: str, c: Caller = SIGNED_IN):
    c.db.execute("update sessions set revoked_at = now() where id::text = %s and revoked_at is null", (session_id,))


@router.post("/me/mfa/setup")
def mfa_setup(body: Password, c: Caller = SIGNED_IN):
    sec.limit("reauth", str(c.user["id"]), 10, 900)
    if c.user["mfa_enabled"]:
        raise HTTPException(409, "Two-factor is already on.")
    if not sec.verify_password(c.user["password_hash"], body.password):
        raise HTTPException(401, "Wrong password.")
    secret = sec.pyotp.random_base32()
    c.db.execute("update users set mfa_secret = %s where id = %s", (sec.seal(secret), c.user["id"]))
    return {"secret": secret, "uri": sec.pyotp.TOTP(secret).provisioning_uri(c.user["email"], issuer_name="Personal Cloud")}


@router.post("/me/mfa/confirm")
def mfa_confirm(body: Code, c: Caller = SIGNED_IN):
    """Turns two-factor on and returns ten recovery codes, shown once."""
    sec.limit("reauth", str(c.user["id"]), 10, 900)
    if c.user["mfa_enabled"] or not c.user["mfa_secret"]:
        raise HTTPException(409, "Start the setup first.")
    step = sec.totp_step(sec.unseal(c.user["mfa_secret"]), body.code, None)
    if step is None:
        raise HTTPException(400, "That code doesn't match.")
    codes = [f"{sec.secrets.token_hex(4)}-{sec.secrets.token_hex(4)}" for _ in range(10)]
    c.db.execute("update users set mfa_enabled = true, mfa_last_step = %s where id = %s", (step, c.user["id"]))
    c.db.execute("delete from recovery_codes where user_id = %s", (c.user["id"],))
    for code in codes:
        c.db.execute("insert into recovery_codes (user_id, code_hash) values (%s, %s)", (c.user["id"], sec.keyed_hash(code, "recovery")))
    c.db.execute("update sessions set mfa_at = now() where id = %s", (c.session["id"],))
    c.db.execute("update sessions set revoked_at = now() where id <> %s and revoked_at is null", (c.session["id"],))
    sec.event("second_factor_on", c.user["id"])
    return {"recovery_codes": codes}


@router.get("/me/export")
def export(c: Caller = SIGNED_IN):
    """Everything held about the caller. Encrypted items come back as the ciphertext the device sent."""
    q = lambda sql: c.db.execute(sql).fetchall()  # noqa: E731
    return {"account": me(c), "sessions": q("select device_name, created_at, last_seen_at, revoked_at from sessions"),
            "consents": q("select app, policy_version, granted_at, revoked_at from consents"),
            "items": [{**r, "body": r["body"] and sec.base64.b64encode(r["body"]).decode()} for r in
                      q("select app, id, kind, body, version, blobs, updated_at from sync_items where not deleted")],
            "files": q("select app, sha256, bytes, created_at from blobs"),
            "security_events": c.db.execute("select at, kind from security_events where user_id = %s order by at", (c.user["id"],)).fetchall()}


@router.delete("/me", status_code=204)
def delete_account(body: Password, c: Caller = SIGNED_IN):
    """Deletes the account and all its data now; encrypted backups age out within the retention period."""
    sec.limit("reauth", str(c.user["id"]), 10, 900)
    if not sec.verify_password(c.user["password_hash"], body.password):
        raise HTTPException(401, "Wrong password.")
    c.db.execute("delete from users where id = %s", (c.user["id"],))
    sec.event("account_deleted")
