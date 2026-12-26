import time

import jwt
import psycopg
import pyotp
import pytest

from app import manage
from app import security as sec

from .conftest import PASSWORD, last_code, sent


def test_registration_gives_nothing_away(http, person):
    person("ana@example.org")
    again = http.post("/v1/auth/register", json={"email": "ANA@example.org", "password": "another-long-password"})
    new = http.post("/v1/auth/register", json={"email": "new@example.org", "password": "another-long-password"})
    assert (again.status_code, again.json()) == (new.status_code, new.json())
    assert http.post("/v1/auth/login", json={"email": "ana@example.org", "password": "another-long-password"}).status_code == 401
    unknown = http.post("/v1/auth/login", json={"email": "nobody@example.org", "password": PASSWORD})
    wrong = http.post("/v1/auth/login", json={"email": "ana@example.org", "password": "wrong-password-here"})
    unconfirmed = http.post("/v1/auth/login", json={"email": "new@example.org", "password": "another-long-password"})
    assert unknown.json() == wrong.json() == unconfirmed.json() and {unknown.status_code, wrong.status_code, unconfirmed.status_code} == {401}


def test_registration_is_closed_by_default(http, owner):
    owner.execute("update settings set value = 'false' where key = 'registration_open'")
    assert http.post("/v1/auth/register", json={"email": "a@example.org", "password": PASSWORD}).status_code == 503


@pytest.mark.parametrize("password", ["short", "aaaaaaaaaaaaaaaa", "ana-is-my-password"])
def test_weak_passwords(http, password):
    assert http.post("/v1/auth/register", json={"email": "ana@example.org", "password": password}).status_code == 422


def test_code_dies_after_five_guesses(http):
    http.post("/v1/auth/register", json={"email": "ana@example.org", "password": PASSWORD})
    code = last_code("ana@example.org")
    for _ in range(5):
        assert http.post("/v1/auth/verify", json={"email": "ana@example.org", "code": f"{(int(code) + 1) % 10**8:08d}"}).status_code == 400
    assert http.post("/v1/auth/verify", json={"email": "ana@example.org", "code": code}).status_code == 400


def test_refresh_rotates_and_reuse_ends_the_session(http, person, owner):
    p = person()
    first = p.refresh
    r = http.post("/v1/auth/refresh", json={"refresh_token": first}).json()
    p.access, second = r["access_token"], r["refresh_token"]
    assert p("GET", "/v1/me").status_code == 200
    assert http.post("/v1/auth/refresh", json={"refresh_token": first}).status_code == 401
    assert http.post("/v1/auth/refresh", json={"refresh_token": second}).status_code == 401
    assert p("GET", "/v1/me").status_code == 401
    assert owner.execute("select count(*) from security_events where kind = 'refresh_token_reused'").fetchone()[0] == 1


def test_a_lost_reply_does_not_sign_anyone_out(http, person, owner):
    p = person()
    http.post("/v1/auth/refresh", json={"refresh_token": p.refresh})            # the reply never arrived
    r = http.post("/v1/auth/refresh", json={"refresh_token": p.refresh})
    assert r.status_code == 200
    p.access = r.json()["access_token"]
    assert p("GET", "/v1/me").status_code == 200
    assert http.post("/v1/auth/refresh", json={"refresh_token": p.refresh}).status_code == 401
    assert owner.execute("select count(*) from security_events where kind = 'refresh_token_reused'").fetchone()[0] == 1


def test_sign_out_is_immediate(person):
    p = person()
    assert p("POST", "/v1/auth/logout").status_code == 204
    assert p("GET", "/v1/me").status_code == 401


def test_second_factor_replay_and_recovery(http, person):
    p = person()
    p.second_factor()
    assert p.login().json() == {"second_factor_required": True}
    code = pyotp.TOTP(p.secret).now()
    assert p.login(second_factor=code).status_code == 200
    assert p.login(second_factor=code).status_code == 401                     # the same code never works twice
    assert p.login(second_factor=p.recovery[0]).status_code == 200
    assert p.login(second_factor=p.recovery[0]).status_code == 401
    assert p.login(second_factor="000000000").status_code == 401


def test_reset_signs_out_and_keeps_second_factor(http, person):
    p = person()
    p.second_factor()
    http.post("/v1/auth/reset/request", json={"email": p.email})
    assert http.post("/v1/auth/reset", json={"email": p.email, "code": last_code(p.email), "password": "a-brand-new-secret"}).status_code == 200
    assert p("GET", "/v1/me").status_code == 401
    assert http.post("/v1/auth/login", json={"email": p.email, "password": "a-brand-new-secret"}).json() == {"second_factor_required": True}


def test_reset_for_unknown_address_sends_nothing(http):
    assert http.post("/v1/auth/reset/request", json={"email": "nobody@example.org"}).status_code == 202
    assert not sent


def test_guessing_is_limited(http, person):
    person()
    codes = [http.post("/v1/auth/login", json={"email": "ana@example.org", "password": "wrong-password"}).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_single_sign_on_tokens_work_only_for_their_app(http, person):
    p = person()
    token = p("POST", "/v1/sso/token", json={"app": "northflint"}).json()["access_token"]
    key = jwt.PyJWK(http.get("/.well-known/jwks.json").json()["keys"][0])
    claims = jwt.decode(token, key, algorithms=["EdDSA"], audience="northflint", issuer="https://test.invalid")
    assert claims["sub"] == p("GET", "/v1/me").json()["id"]
    with pytest.raises(jwt.InvalidAudienceError):
        jwt.decode(token, key, algorithms=["EdDSA"], audience="lyra")
    assert http.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert p("POST", "/v1/sso/token", json={"app": "nonsense"}).status_code == 404


def test_forged_tokens(http, person):
    claims = jwt.decode(person().access, options={"verify_signature": False})
    none = jwt.encode(claims, None, algorithm="none")
    public = sec.jwks()["keys"][0]["x"]
    confused = jwt.encode(claims, public.ljust(32), algorithm="HS256")
    expired = jwt.encode({**claims, "exp": int(time.time()) - 1}, sec._signing_key(), algorithm="EdDSA")
    for t in (none, confused, expired, "x", ""):
        assert http.get("/v1/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_export_and_deletion(http, person, owner):
    p = person()
    uid = p("GET", "/v1/me").json()["id"]
    p("PUT", "/v1/me/consents/northflint", json={"policy_version": "1"})
    out = p("GET", "/v1/me/export").json()
    assert out["account"]["email"] == p.email and out["consents"][0]["app"] == "northflint"
    assert "password_hash" not in str(out)
    assert p("DELETE", "/v1/me", json={"password": "wrong-password"}).status_code == 401
    assert p("DELETE", "/v1/me", json={"password": PASSWORD}).status_code == 204
    for table in ("sessions", "consents", "sync_items", "security_events"):
        assert owner.execute(f"select count(*) from {table} where user_id = %s", (uid,)).fetchone()[0] == 0


def test_admin_recovery_from_the_console(boss, owner, http):
    assert manage.recover_admin(owner, boss.email, sec.hash_password("a-brand-new-secret"))
    assert boss("GET", "/v1/me").status_code == 401
    assert "access_token" in http.post("/v1/auth/login", json={"email": boss.email, "password": "a-brand-new-secret"}).json()


def test_admin_invitation_works_once_and_only_for_admins(http, owner, person):
    code = manage.invite(owner, "Boss@example.org")
    login = lambda pw: http.post("/v1/auth/login", json={"email": "boss@example.org", "password": pw})
    assert login("none").status_code == 401                                   # nothing to sign in with until the code is used
    body = {"email": "boss@example.org", "code": code, "password": "a-brand-new-secret"}
    assert http.post("/v1/auth/reset", json=body).status_code == 200
    assert "access_token" in login("a-brand-new-secret").json()
    assert http.post("/v1/auth/reset", json=body).status_code == 400
    owner.execute("update users set mfa_enabled = true, mfa_secret = %s where email = 'boss@example.org'", (sec.seal("JBSWY3DPEHPK3PXP"),))
    manage.invite(owner, "boss@example.org")
    assert owner.execute("select mfa_enabled, role from users where email = 'boss@example.org'").fetchone() == (True, "admin")
    person("ana@example.org")
    with pytest.raises(SystemExit):
        manage.invite(owner, "ana@example.org")
    with pytest.raises(SystemExit):
        manage.invite(owner, "boss@example.org", "user")                       # no way to take an administrator over


def test_a_person_can_be_added_while_registration_is_closed(http, owner):
    owner.execute("update settings set value = 'false' where key = 'registration_open'")
    code = manage.invite(owner, "friend@example.org", "user")
    assert http.post("/v1/auth/reset", json={"email": "friend@example.org", "code": code, "password": "a-brand-new-secret"}).status_code == 200
    r = http.post("/v1/auth/login", json={"email": "friend@example.org", "password": "a-brand-new-secret"}).json()
    assert http.get("/v1/admin/overview", headers={"Authorization": f"Bearer {r['access_token']}"}).status_code == 403


def test_lost_second_factor_is_recovered_by_code(boss, owner, http):
    assert manage.recover_admin(owner, boss.email, "none") and boss("GET", "/v1/me").status_code == 401
    code = manage.invite(owner, boss.email)
    assert http.post("/v1/auth/reset", json={"email": boss.email, "code": code, "password": "a-brand-new-secret"}).status_code == 200
    r = http.post("/v1/auth/login", json={"email": boss.email, "password": "a-brand-new-secret"}).json()
    assert http.get("/v1/admin/overview", headers={"Authorization": f"Bearer {r['access_token']}"}).status_code == 403     # until a new second factor is on


def test_api_role_is_restricted_by_the_database(person):
    """Even if a query forgot its WHERE clause, PostgreSQL returns nobody else's rows."""
    import os
    a, b = person("ana@example.org"), person("ben@example.org")
    ids = [p("GET", "/v1/me").json()["id"] for p in (a, b)]
    with psycopg.connect(os.environ["PLATFORM_DATABASE_URL"]) as c:
        assert c.execute("select count(*) from users").fetchone()[0] == 0
        c.execute("select set_config('app.user_id', %s, true)", (ids[0],))
        assert [str(r[0]) for r in c.execute("select id from users")] == [ids[0]]
        assert c.execute("update users set display_name = 'x' where id = %s", (ids[1],)).rowcount == 0
    for statement in ("delete from audit_log", "update security_events set kind = 'x'", "truncate audit_log", "select * from schema_migrations", "create table x ()"):
        with psycopg.connect(os.environ["PLATFORM_DATABASE_URL"]) as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(statement)
