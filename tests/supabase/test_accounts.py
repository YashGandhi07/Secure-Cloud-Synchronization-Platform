import base64
import json

from conftest import KEY, PASSWORD, as_server, change, http, plain


def test_nobody_can_register(person):
    assert http("POST", "/auth/v1/signup", {"email": "new@example.org", "password": PASSWORD}).status in (400, 403, 422)
    assert http("POST", "/auth/v1/signup", {}).status in (400, 403, 422)                       # nor without a name
    assert as_server("POST", "/auth/v1/admin/users", {"email": "weak@example.org", "password": "short"}).status == 422


def test_a_second_factor_protects_everything(ana):
    ana.push("northflint", change(plain(1)))
    ana.second_factor()
    assert ana.pull().status == 200
    ana.login()                                                                               # only the password
    assert ana.pull().status == 403 and ana.rpc("export_me").status == 403 and ana.rpc("me").status == 403
    assert ana("DELETE", "/functions/v1/account", {"password": PASSWORD}).status == 403
    ana.prove()
    assert ana.pull().status == 200


def test_a_recovery_code_removes_a_lost_second_factor_once(ana, person):
    ana.second_factor()
    codes = ana.recovery
    assert len(set(codes)) == 10
    ana.login()
    assert ana("POST", "/functions/v1/account/recover", {"code": "aaaaa-aaaaa-aaaaa-aaaaa"}).status == 400
    ben = person("ben")
    assert ben("POST", "/functions/v1/account/recover", {"code": codes[0]}).status == 400       # someone else's code
    assert ana("POST", "/functions/v1/account/recover", {"code": codes[0].upper()}).status == 200
    ana.login()
    assert ana.rpc("me").json["second_factor"] is False and ana.rpc("me").json["recovery_codes_left"] == 9
    assert ana("POST", "/functions/v1/account/recover", {"code": codes[0]}).status == 400


def test_recovery_codes_cannot_be_guessed_at_length(ana, owner):
    ana.second_factor()
    ana.login()
    for _ in range(10):
        ana("POST", "/functions/v1/account/recover", {"code": "x"})
    assert ana("POST", "/functions/v1/account/recover", {"code": ana.recovery[0]}).status == 400


def test_devices_can_be_seen_and_signed_out_at_once(ana, person):
    phone, first = ana.token, None
    ana.rpc("device_hello", name="Phone", app="northflint")
    ana.login()
    ana.rpc("device_hello", name="Laptop")
    seen = ana.rpc("devices").json
    assert {(d["name"], d["current"]) for d in seen} == {("Phone", False), ("Laptop", True)}
    first = next(d["id"] for d in seen if d["name"] == "Phone")
    ben = person("ben")
    ben.rpc("device_end", id=first)
    assert http("POST", "/rest/v1/rpc/me", {}, token=phone).status == 200                      # not Ben's to end
    ana.rpc("device_end", id=first)
    assert http("POST", "/rest/v1/rpc/me", {}, token=phone).status == 401                      # its token hadn't expired yet
    assert ana.rpc("me").status == 200


def test_a_replaced_refresh_token_doesnt_work_for_long(ana, owner):
    old = ana.refresh
    for _ in range(2):
        r = http("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": ana.refresh}).json
        ana.refresh, ana.token = r["refresh_token"], r["access_token"]
    owner.execute("update auth.refresh_tokens set updated_at = now() - interval '1 minute'")
    assert http("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": old}).status == 400
    assert ana.pull().status == 401                                                           # a copy exists somewhere: the session ends


def test_forged_and_foreign_tokens(ana):
    head, body, sig = ana.token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=="))
    e = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    for forged in (f"{head}.{e({**claims, 'aal': 'aal2'})}.{sig}", f"{e({'alg': 'none', 'typ': 'JWT'})}.{body}.", f"{e({'alg': 'none'})}.{e({**claims, 'role': 'service_role'})}.", "x.y.z", KEY):
        assert http("POST", "/rest/v1/rpc/me", {}, token=forged).status in (401, 403), forged[:40]
        assert http("PUT", f"/functions/v1/files/northflint/{'0' * 64}", raw=b"x", token=forged).status in (401, 403)


def test_export_and_deletion(ana, person, owner):
    ana.push("northflint", change(plain("mine")))
    ana.rpc("device_hello", name="Laptop")
    ana("PUT", "/functions/v1/files/northflint/ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", raw=b"abc")
    out = ana.rpc("export_me").json
    assert out["account"]["email"] == ana.email and out["items"][0]["body"] == plain("mine") and out["files"][0]["bytes"] == 3 and out["devices"][0]["name"] == "Laptop"
    ben = person("ben")
    ben.rpc("consent_give", app="northflint", policy_version="1")
    assert ana("DELETE", "/functions/v1/account", {"password": "wrong-password-here"}).status == 401
    assert ana("DELETE", "/functions/v1/account", {"password": PASSWORD}).json == {"deleted": True}
    assert ana.rpc("me").status == 401
    for table in ("sync_items", "blobs", "devices"):
        assert owner.execute(f"select count(*) from cloud.{table}").fetchone()[0] == 0
    assert owner.execute("select count(*) from cloud.object_deletions where path like %s", (ana.id + "/%",)).fetchone()[0] == 1
    assert owner.execute("select count(*) from cloud.consents").fetchone()[0] == 1               # Ben's stays


def test_suspension_works_at_once(ana, boss):
    assert boss.admin("account.suspend", id=ana.id, reason="testing").status == 200
    assert ana.rpc("me").status == 401 and ana.login().status == 400
    boss.admin("account.reinstate", id=ana.id, reason="testing")
    assert ana.login().status == 200 and ana.rpc("me").status == 200
    assert boss.admin("account.suspend", id=boss.id, reason="testing").status == 409


def test_a_suspended_account_is_refused_even_with_a_live_session(ana, owner):
    owner.execute("update auth.users set banned_until = now() + interval '1 day' where id = %s", (ana.id,))
    assert ana.pull().status == 401
