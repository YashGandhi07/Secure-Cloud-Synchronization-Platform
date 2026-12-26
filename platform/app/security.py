"""Passwords, tokens, codes and rate limits."""
import base64
import hashlib
import hmac
import re
import secrets
import time
import uuid
from functools import lru_cache

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Request

from . import db
from .config import settings

# OWASP's 19 MiB profile, not 64 MiB: the server has 1 GiB in total.
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
_DUMMY = _hasher.hash("no such account")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Does the same work whether or not the account exists."""
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (Argon2Error, InvalidHashError):
        return False


def check_password_rules(password: str, email: str) -> None:
    if not 12 <= len(password) <= 128:
        raise HTTPException(422, "Use 12 to 128 characters.")
    if len(set(password)) < 6 or email.split("@")[0] in password.lower():
        raise HTTPException(422, "Too easy to guess: avoid repetition and your email name.")


def keyed_hash(value: str, purpose: str) -> str:
    return hmac.new(settings().hmac_key.encode(), f"{purpose}\0{value}".encode(), hashlib.sha256).hexdigest()


def new_token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()        # 256 random bits: no key or salt needed


def new_code() -> str:
    return f"{secrets.randbelow(10**8):08d}"


@lru_cache
def _signing_key():
    return serialization.load_pem_private_key(base64.b64decode(settings().signing_key), password=None)


@lru_cache
def jwks() -> dict:
    raw = _signing_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    x = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    return {"keys": [{"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "x": x,
                      "kid": hashlib.sha256(raw).hexdigest()[:16]}]}


def access_token(user_id, session_id, audience: str = "platform", generation: int = 0) -> str:
    now = int(time.time())
    return jwt.encode({"iss": settings().issuer, "aud": audience, "sub": str(user_id), "sid": str(session_id), "iat": now, "gen": generation,
                       "exp": now + settings().access_minutes * 60, "jti": uuid.uuid4().hex},
                      _signing_key(), algorithm="EdDSA", headers={"kid": jwks()["keys"][0]["kid"]})


def read_access_token(token: str) -> dict:
    """Only tokens for the platform itself are accepted here, so an application's token can't be replayed against us."""
    try:
        return jwt.decode(token, _signing_key().public_key(), algorithms=["EdDSA"], audience="platform",
                          issuer=settings().issuer, options={"require": ["exp", "sub", "sid", "aud", "iss"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign in again.") from None


def seal(plain: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(base64.b64decode(settings().data_key)).encrypt(nonce, plain.encode(), b"totp")


def unseal(blob: bytes) -> str:
    return AESGCM(base64.b64decode(settings().data_key)).decrypt(bytes(blob[:12]), bytes(blob[12:]), b"totp").decode()


def totp_step(secret: str, code: str, last_step: int | None) -> int | None:
    """The matching time step (one step of drift either way), or None. A step already used never matches again."""
    step = int(time.time()) // 30
    for s in (step - 1, step, step + 1):
        if (last_step is None or s > last_step) and hmac.compare_digest(pyotp.TOTP(secret).at(s * 30), code):
            return s
    return None


def client_address(request: Request) -> str:
    if settings().trust_gateway and (forwarded := request.headers.get("x-client-address")):
        return forwarded                                      # the gateway overwrites whatever the client sent
    return request.client.host if request.client else "unknown"


def limit(name: str, who: str, count: int, seconds: int) -> None:
    """Fixed window, in its own transaction so a later rollback can't give the attempt back."""
    key = f"{name}:{keyed_hash(who, 'rate')}"
    with db.tx() as c:
        row = c.execute(
            """insert into rate_limits as r (key, window_start, count) values (%s, now(), 1)
               on conflict (key) do update set
                 count = case when r.window_start < now() - make_interval(secs => %s) then 1 else r.count + 1 end,
                 window_start = case when r.window_start < now() - make_interval(secs => %s) then now() else r.window_start end
               returning count, extract(epoch from window_start + make_interval(secs => %s) - now()) as wait""",
            (key, seconds, seconds, seconds)).fetchone()
    if row["count"] > count:
        if row["count"] == count + 1:
            event("rate_limited", request_address=None, detail={"limit": name})
        raise HTTPException(429, "Too many attempts. Try again later.", headers={"Retry-After": str(max(1, int(row["wait"])))})


def event(kind: str, user_id=None, request_address: str | None = None, detail: dict | None = None) -> None:
    """Security log, in its own transaction. Stores a keyed hash of the address, never the address."""
    from psycopg.types.json import Jsonb
    with db.tx() as c:
        c.execute("insert into security_events (kind, user_id, client_hmac, detail) values (%s, %s, %s, %s)",
                  (kind, user_id, keyed_hash(request_address, "client") if request_address else None, Jsonb(detail or {})))


def re_key(key: str) -> bool:
    return re.fullmatch(r"[a-z][a-z0-9_]{1,48}", key) is not None
