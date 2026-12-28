import json
import time

from conftest import PASSWORD, Person, as_server, change, http, plain

HANDS = ("outside", "accounts", "copy", "notice")


def ready(owner, boss):
    owner.execute("select cloud.watch()")
    # Stated, not checked: other tests leave stored files behind on purpose, and test_consistency looks at the check itself.
    owner.execute("insert into cloud.metrics (source, name, at, value) values ('supabase', 'db.inconsistencies', now(), 0) on conflict do nothing")
    owner.execute("insert into cloud.backups (database, kind, started_at, finished_at, ok) values ('supabase', 'drill', now(), now(), true)")
    for h in HANDS:
        assert beta(boss, "confirm", id=h).status == 200


def beta(boss, what, **args):
    return boss.rpc("beta", what=what, args=args)


def join(code, email="tester@example.org", password=PASSWORD, notice="beta-1", adult=True):
    return http("POST", "/functions/v1/account/join", {"code": code, "email": email, "password": password, "notice": notice, "adult": adult})


def joined(boss, email):
    r = join(beta(boss, "invite.create").json["code"], email)
    assert r.status == 201, r.data
    p = Person.__new__(Person)
    p.email, p.secret, p.recovery = email, None, []
    p.id = p.login().json["user"]["id"]
    assert p.rpc("consent_give", app="notes", policy_version="beta-1").status == 200
    return p


def test_nobody_is_invited_before_it_is_ready(boss, owner):
    r = beta(boss, "invite.create")
    assert r.status == 409 and "Not ready" in r.json["message"] and "second factor" in r.json["message"]
    ready(owner, boss)
    assert all(c["ok"] for c in beta(boss, "state").json["checks"])
    assert beta(boss, "confirm", id="backup").status == 404                                   # what the database checks can't be ticked by hand
    owner.execute("insert into cloud.incidents (subject, severity, title) values ('x', 'critical', 'x')")
    assert beta(boss, "invite.create").status == 409
    owner.execute("delete from cloud.incidents")
    r = beta(boss, "invite.create")
    assert r.status == 200 and len(r.json["code"]) == 23
    assert r.json["code"].encode() not in beta(boss, "state").data
    assert r.json["code"] not in str(owner.execute("select * from cloud.codes").fetchall() + owner.execute("select * from cloud.audit_log").fetchall())


def test_a_code_makes_one_account(boss, owner):
    ready(owner, boss)
    code = beta(boss, "invite.create").json["code"]
    assert join("aaaaa-aaaaa-aaaaa-aaaaa").status == 400
    assert join(code, password="short").status == 422 and join(code, adult=False).status == 422 and join(code, notice="").status == 422 and join(code, email="nobody").status == 422
    assert join(code, email=boss.email).status == 422                                          # taken; the code still works
    assert join(f" {code.upper()} ").status == 201
    assert join(code, email="second@example.org").status == 400
    assert owner.execute("select count(*), min(notice) from cloud.beta_members").fetchone() == (1, "beta-1")
    assert http("POST", "/auth/v1/signup", {"email": "new@example.org", "password": PASSWORD, "data": {"beta_code": code}}).status in (400, 403, 422)


def test_the_database_itself_refuses_a_second_account_for_a_code(boss, owner):
    """Two requests at once both pass the first look; the account's own transaction decides."""
    ready(owner, boss)
    made = [as_server("POST", "/auth/v1/admin/users", {"email": f"{n}@example.org", "password": PASSWORD, "email_confirm": True, "user_metadata": {"beta_code": code, "beta_notice": "x"}}).status
            for code in [beta(boss, "invite.create").json["id"]] for n in range(2)]
    assert made[0] == 200 and made[1] >= 400 and owner.execute("select count(*) from auth.users where email like '_@example.org'").fetchone()[0] == 1


def test_withdrawn_and_expired_codes_and_places(boss, owner):
    ready(owner, boss)
    c = beta(boss, "invite.create").json
    assert beta(boss, "code.withdraw", id=c["id"]).status == 200 and join(c["code"]).status == 400 and beta(boss, "code.withdraw", id=c["id"]).status == 404
    c = beta(boss, "invite.create").json
    owner.execute("update cloud.codes set expires_at = now() - interval '1 second'")
    assert join(c["code"]).status == 400
    codes = [beta(boss, "invite.create").json["code"] for _ in range(10)]
    assert beta(boss, "invite.create").status == 409                                           # ten are promised
    for n in range(10):
        owner.execute("with u as (insert into auth.users (id, email) values (gen_random_uuid(), %s) returning id) insert into cloud.beta_members (user_id, notice) select id, 'x' from u", (f"full{n}@example.org",))
    assert join(codes[0]).status == 409
    last = owner.execute("select id::text from cloud.codes where used_at is null and expires_at > now() limit 1").fetchone()[0]
    assert as_server("POST", "/auth/v1/admin/users", {"email": "eleven@example.org", "password": PASSWORD, "user_metadata": {"beta_code": last, "beta_notice": "x"}}).status >= 400


def test_codes_cannot_be_guessed_at_length(boss, owner):
    ready(owner, boss)
    code = beta(boss, "invite.create").json["code"]
    assert [join("x").status for _ in range(20)] == [400] * 20
    assert join(code).status == 429


def test_a_forged_address_gives_no_new_attempts(boss, owner):
    def attempt(n):
        return http("POST", "/functions/v1/account/join", {"code": "x", "email": "a@example.org", "password": PASSWORD, "notice": "beta-1", "adult": True}, headers={"CF-Connecting-IP": "192.0.2.1", "X-Forwarded-For": f"198.51.100.{n}"}).status
    assert [attempt(n) for n in range(21)] == [400] * 20 + [429]


def test_a_forgotten_password(boss, owner):
    ready(owner, boss)
    ana = joined(boss, "ana@example.org")
    ana.push("notes", change(plain("kept")))
    c = beta(boss, "reset.create", id=ana.id).json["code"]
    reset = lambda code, password="another-long-password": http("POST", "/functions/v1/account/reset", {"code": code, "password": password})
    assert join(c, "x@example.org").status == 400 and reset(beta(boss, "invite.create").json["code"]).status == 400        # each code does one thing
    assert reset(c, "short").status == 422 and reset(c).status == 200 and reset(c).status == 400
    assert ana.rpc("me").status == 401 and ana.login().status == 400                            # signed out, and the old password is gone
    assert ana.login("another-long-password").status == 200 and len(ana.pull("notes").json["changes"]) == 1
    assert beta(boss, "reset.create", id=boss.id).status == 404
    # Supabase signs devices out by itself when a password changes; this database doesn't rely on it.
    as_server("POST", "/rest/v1/rpc/reset_done", {"code_id": beta(boss, "reset.create", id=ana.id).json["id"]})
    assert ana.rpc("me").status == 401


def test_the_beta_page_is_for_administrators(ana, boss):
    for what in ("state", "invite.create", "confirm"):
        assert ana.rpc("beta", what=what, args={"id": "notice"}).status == 403
    boss.login()
    assert beta(boss, "state").status == 403                                                   # without the second factor
    assert http("POST", "/rest/v1/rpc/beta", {"what": "state"}).status == 401


def test_feedback_reaches_the_portal_and_leaves_with_the_account(ana, boss, owner):
    assert ana.rpc("feedback_send", app="notes", kind="idea", message=" <b>Bigger</b> text ").status in (200, 204)
    for bad in ({"kind": "x", "message": "m"}, {"kind": "idea", "message": "  "}, {"kind": "idea", "message": "m" * 2001}):
        assert ana.rpc("feedback_send", app="notes", **bad).status == 422
    f = beta(boss, "state").json["feedback"][0]
    assert f["message"] == "<b>Bigger</b> text" and f["account"] == ana.id[:8] and ana.email not in json.dumps(f)
    assert ana.rpc("export_me").json["feedback"][0]["kind"] == "idea"
    assert beta(boss, "feedback.done", id=f["id"]).status == 200 and beta(boss, "feedback.done", id=f["id"]).status == 404
    assert [ana.rpc("feedback_send", app="notes", kind="other", message="m").status for _ in range(10)][-1] == 429
    assert ana("DELETE", "/functions/v1/account", {"password": PASSWORD}).status == 200
    assert owner.execute("select count(*) from cloud.feedback").fetchone()[0] == 0


def test_nothing_of_a_deleted_person_stays(boss, owner):
    """Looks through every table of both schemas for the address and the account number."""
    ready(owner, boss)
    gone, stays = joined(boss, "gone@example.org"), joined(boss, "stays@example.org")
    for p in (gone, stays):
        p.rpc("device_hello", name="Web")
        p.push("notes", change(plain("words")))
        p.rpc("feedback_send", app="notes", kind="idea", message="m")
        beta(boss, "reset.create", id=p.id)
    assert gone("DELETE", "/functions/v1/account", {"password": PASSWORD}).status == 200
    owner.execute("select cloud.forget()")

    def tables(word):
        names = owner.execute("select schemaname, tablename from pg_tables where schemaname in ('auth', 'cloud') and tablename <> 'schema_migrations'").fetchall()
        return {f"{s}.{t}" for s, t in names if owner.execute(f"select exists (select 1 from {s}.{t} x where x::text ilike %s)", (f"%{word}%",)).fetchone()[0]}
    assert tables("gone@example.org") == set()
    assert tables(gone.id) <= {"cloud.object_deletions", "cloud.audit_log"}                      # that an administrator made a code for this number
    assert {"auth.users", "auth.audit_log_entries"} <= tables("stays@example.org")


def test_usage_counts_testers_only_and_never_few(boss, ana, owner):
    ready(owner, boss)
    ana.rpc("consent_give", app="notes", policy_version="x")
    ana.push("notes", change(plain("no tester")))
    people = [joined(boss, f"t{n}@example.org") for n in range(2)]
    for p in people:
        p.push("notes", change(plain(1)), change(plain(2)))
    count = lambda: (owner.execute("delete from cloud.usage_days"), owner.execute("select cloud.count_usage()"), dict(owner.execute("select name, value from cloud.usage_days").fetchall()))[2]
    assert count() == {"testers": None, "testers_who_saved": None, "records": None, "records_changed": None}
    people.append(joined(boss, "t2@example.org"))
    assert count() == {"testers": 3, "testers_who_saved": None, "records": None, "records_changed": None}
    people[2].push("notes", change(plain(1)))
    assert count() == {"testers": 3, "testers_who_saved": 3, "records": 5, "records_changed": 5}
    assert {r[0] for r in owner.execute("select column_name from information_schema.columns where table_schema = 'cloud' and table_name = 'usage_days'")} == {"day", "name", "value"}


def test_one_person_cannot_fill_the_database(ana, owner):
    big = plain("x" * 48_000)
    first = change(big)
    for n in range(4):
        r = ana.push("northflint", *([first] if n == 0 else []), *(change(big) for _ in range(49)))
        assert r.status == 200
    owner.execute("update cloud.rate_limits set count = 0")
    assert ana.push("northflint", *(change(big) for _ in range(20))).status == 413
    items = owner.execute("select count(*) from cloud.sync_items").fetchone()[0]
    assert items == 197                                                                        # nothing of the refused push stayed
    assert ana.push("northflint", {**first, "base_version": 1, "body": None}).status == 200     # deleting always works
    # Earlier versions: the oldest go, and saving goes on.
    ids = [i for i, in owner.execute("select id::text from cloud.sync_items where not deleted limit 45").fetchall()]
    for v in range(1, 7):
        assert ana.push("northflint", *(change(plain(str(v) * 47_000), id=i, base=v) for i in ids)).status == 200
    size, oldest = owner.execute("select sum(length(body) + 200), min(version) from cloud.sync_history").fetchone()
    assert 9_000_000 < size <= 10_000_000 and oldest > 1


def test_the_limit_costs_little(ana, owner):
    owner.execute("""insert into cloud.sync_items (user_id, app, id, kind, body, version, seq) select %s, 'northflint', gen_random_uuid(), 'setting', '{"a": 1}', 1, n from generate_series(1, 1900) n""", (ana.id,))
    owner.execute("insert into cloud.sync_heads (user_id, app, head) values (%s, 'northflint', 1900) on conflict (user_id, app) do update set head = 1900", (ana.id,))
    times = []
    for _ in range(20):
        t = time.perf_counter()
        assert ana.push("northflint", change(plain(1))).status == 200
        times.append(time.perf_counter() - t)
    assert sorted(times)[10] < 0.5
