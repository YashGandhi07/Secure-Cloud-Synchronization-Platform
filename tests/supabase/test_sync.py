import base64
import hashlib
import json
import random
import secrets
import threading
import time
import uuid

import pytest
from conftest import DB, acting, change, http, plain
import psycopg


def cipher(n=60):
    return base64.b64encode(b"\xff" + secrets.token_bytes(n)).decode()


def test_nothing_syncs_without_consent_or_sign_in(person):
    p = person()
    assert p.push("sealed", change(cipher())).status == 403 and p.pull("sealed").status == 403
    assert http("POST", "/rest/v1/rpc/sync_pull", {"app": "northflint"}).status in (401, 404)


def test_withdrawing_erases_the_server_copy(ana, owner):
    ana.push("sealed", change(cipher()))
    assert ana.rpc("consent_withdraw", app="sealed").status == 204
    assert owner.execute("select count(*) from cloud.sync_items").fetchone()[0] == 0
    assert ana.push("sealed", change(cipher())).status == 403


def test_an_encrypting_app_refuses_readable_data(ana):
    assert ana.push("sealed", change(plain({"diary": "something private that is long enough"}))).status == 422
    assert ana.push("sealed", change(cipher(5))).status == 422
    assert ana.push("sealed", change(cipher(), kind="cvv")).status == 422
    assert ana.push("integritycore", change(cipher())).status == 404


@pytest.mark.parametrize("bad", [{"body": "%%%"}, {"body": base64.b64encode(b"not json").decode()}, {"kind": "Bad Kind"}, {"id": "x"}, {"base_version": -1}, {"base_version": "1; drop"},
                                 {"blobs": "x"}, {"body": plain("x" * 50_000)}, {"body": base64.b64encode(b"\x00").decode()}])
def test_malformed_changes_are_refused_whole(ana, bad):
    r = ana.push("northflint", change(plain("fine")), {**change(plain("x")), **bad})
    assert r.status == 422, r.data
    assert ana.pull().json["changes"] == []


def test_conflict_returns_the_servers_copy_and_changes_nothing(ana):
    item = ana.push("northflint", change(plain("one"))).json["applied"][0]
    assert ana.push("northflint", change(plain("phone"), item["id"], 1)).json["applied"][0]["version"] == 2
    r = ana.push("northflint", change(plain("laptop"), item["id"], 1), change(plain("unrelated"))).json
    assert r["conflicts"][0]["body"] == plain("phone") and len(r["applied"]) == 1
    assert ana.push("northflint", change(plain("merged"), item["id"], r["conflicts"][0]["version"])).json["applied"][0]["version"] == 3


def test_a_retried_push_is_harmless(ana):
    ch = change(plain("x"))
    first, second = ana.push("northflint", ch).json, ana.push("northflint", ch).json
    assert first["applied"][0]["version"] == second["applied"][0]["version"] == 1 and not second["conflicts"]


def test_deletions_reach_other_devices(ana):
    r = ana.push("northflint", change(plain("x"))).json
    ana.push("northflint", change(None, r["applied"][0]["id"], 1))
    c = ana.pull(since=r["cursor"]).json["changes"][0]
    assert c["deleted"] and c["body"] is None


def test_other_people_see_and_change_nothing(ana, person):
    item = ana.push("northflint", change(plain("ana's"))).json["applied"][0]
    ben = person("ben")
    ben.rpc("consent_give", app="northflint", policy_version="1")
    assert ben.pull().json["changes"] == []
    assert ben.push("northflint", change(plain("ben's"), item["id"], 1)).json["conflicts"][0] == {"id": item["id"], "version": 0, "deleted": True, "blobs": [], "body": None}   # no hint that it exists
    assert ben.push("northflint", change(plain("ben's"), item["id"], 0)).json["applied"][0]["version"] == 1
    assert ana.pull().json["changes"][0]["body"] == plain("ana's")


def test_devices_working_offline_and_at_once_converge(ana):
    """Four devices edit the same items concurrently, merging on conflict. Every acknowledged addition must survive and all
    devices must end identical. A lost update or a skipped cursor fails this."""
    ids, acked, failures, final = [str(uuid.uuid4()) for _ in range(3)], [set() for _ in range(4)], [], [None] * 4
    barrier = threading.Barrier(4)

    def device(n):
        rng, local, cursor = random.Random(n), {}, 0

        def pull():
            nonlocal cursor
            r = ana.pull(since=cursor).json
            for x in r["changes"]:
                local[x["id"]] = (x["version"], set(json.loads(base64.b64decode(x["body"]))))
            cursor = r["cursor"]
        try:
            for step in range(12):
                if rng.random() < 0.4:                     # otherwise "offline": edits an old copy
                    pull()
                item, mark = rng.choice(ids), f"{n}-{step}"
                version, value = local.get(item, (0, set()))
                while True:
                    r = ana.push("northflint", change(plain(sorted(value | {mark})), item, version)).json
                    if r["applied"]:
                        acked[n].add((item, mark))
                        break
                    c = r["conflicts"][0]
                    version, value = c["version"], set(json.loads(base64.b64decode(c["body"]))) if c["body"] else set()
            barrier.wait(30)
            pull()
            final[n] = local
        except Exception as e:
            failures.append(e)
            barrier.abort()
    threads = [threading.Thread(target=device, args=(n,)) for n in range(4)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert not failures
    assert final[0] == final[1] == final[2] == final[3]
    assert all(mark in final[0][item][1] for item, mark in set().union(*acked))


def in_background(work):
    done = []
    t = threading.Thread(target=lambda: done.append(work()))
    t.start()
    time.sleep(0.7)
    return t, done


def test_a_cursor_never_skips_a_change_that_commits_late(ana):
    """One writer has written but not committed. A second one must wait and get a later number, or a device could read past the first."""
    ana.push("northflint", change(plain(0)))
    with psycopg.connect(DB) as slow:
        first = acting(slow, ana).execute("select public.sync_push('northflint', %s)", (json.dumps([change(plain(1))]),)).fetchone()[0]
        t, done = in_background(lambda: ana.push("northflint", change(plain(2))).json)
        assert not done
        slow.commit()
    t.join()
    assert done[0]["cursor"] == first["cursor"] + 1
    assert [c["body"] for c in ana.pull(since=first["cursor"]).json["changes"]] == [plain(2)]


def test_a_write_waits_for_a_withdrawal_in_progress(ana, owner):
    ana.push("northflint", change(plain(0)))
    with psycopg.connect(DB) as slow:
        acting(slow, ana).execute("select public.consent_withdraw('northflint')")
        t, done = in_background(lambda: ana.push("northflint", change(plain(1))).status)
        assert not done
        slow.commit()
    t.join()
    assert done == [403] and owner.execute("select count(*) from cloud.sync_items").fetchone()[0] == 0


def test_withdrawing_waits_for_a_write_in_progress(ana, owner):
    ana.push("northflint", change(plain(0)))
    with psycopg.connect(DB) as slow:
        acting(slow, ana).execute("select public.sync_push('northflint', %s)", (json.dumps([change(plain(1))]),))
        t, done = in_background(lambda: ana.rpc("consent_withdraw", app="northflint").status)
        assert not done
        slow.commit()
    t.join()
    assert done == [204] and owner.execute("select count(*) from cloud.sync_items").fetchone()[0] == 0


def test_the_database_itself_separates_people(ana, person):
    """Row-level security, without the filters the functions add: it must hold even if one of them were forgotten."""
    upload(ana, "northflint", b"ana's")
    ana.push("northflint", change(plain("ana's")))
    with psycopg.connect(DB, autocommit=True) as c:
        count = lambda table: c.execute(f"select count(*) from cloud.{table}").fetchone()[0]
        tables = ("sync_items", "blobs", "consents", "sync_heads")
        acting(c, ana)
        assert all(count(t) >= 1 for t in tables)
        c.execute("reset role")
        acting(c, person("ben"))
        assert [count(t) for t in tables] == [0, 0, 0, 0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("insert into cloud.consents (user_id, app, policy_version) values (%s, 'northflint', '1')", (ana.id,))


def test_withdrawing_while_another_device_writes_leaves_nothing_behind(ana, owner):
    def write():
        for n in range(15):
            ana.push("northflint", change(plain(n)))
    threads = [threading.Thread(target=write) for _ in range(3)]
    [t.start() for t in threads]
    time.sleep(0.15)
    assert ana.rpc("consent_withdraw", app="northflint").status == 204
    [t.join() for t in threads]
    assert owner.execute("select count(*) from cloud.sync_items").fetchone()[0] == 0


def upload(p, app, data, name=None):
    h = name or hashlib.sha256(data).hexdigest()
    return h, p("PUT", f"/functions/v1/files/{app}/{h}", raw=data)


def test_files(ana, person):
    data = secrets.token_bytes(300_000)
    h, r = upload(ana, "northflint", data)
    assert r.json == {"stored": True} and upload(ana, "northflint", data)[1].json == {"stored": False}
    assert ana.push("northflint", change(plain({"name": "a.bin"}), blobs=[h])).json["applied"][0]["blobs"] == [h]
    path = ana.rpc("file_path", app="northflint", sha256=h).json
    where = f"/storage/v1/object/authenticated/files/{path}"
    assert ana("GET", where).data == data
    ben = person("ben")
    ben.rpc("consent_give", app="northflint", policy_version="1")
    assert ben.rpc("file_path", app="northflint", sha256=h).status == 404
    assert ben("GET", where).status in (400, 404) and http("GET", where).status in (400, 401, 403, 404)          # even knowing the path
    assert http("GET", f"/storage/v1/object/public/files/{path}").status in (400, 404)
    assert ben("POST", "/storage/v1/object/list/files", {"prefix": ana.id}).json == []
    assert ana.rpc("file_path", app="sealed", sha256=h).status == 404                                         # nor another application
    assert ben.push("northflint", change(plain("x"), blobs=[h])).status == 422
    ana.rpc("consent_withdraw", app="northflint")
    assert ana("GET", where).status in (400, 404)


def test_only_the_server_writes_to_storage(ana):
    mine = f"/storage/v1/object/files/{ana.id}/{uuid.uuid4()}"
    assert ana("POST", mine, raw=b"x").status in (400, 403)
    h, _ = upload(ana, "northflint", b"kept")
    path = ana.rpc("file_path", app="northflint", sha256=h).json
    assert ana("PUT", f"/storage/v1/object/files/{path}", raw=b"changed").status in (400, 403, 404)
    ana("DELETE", "/storage/v1/object/files", {"prefixes": [path]})
    assert ana("GET", f"/storage/v1/object/authenticated/files/{path}").data == b"kept"


def test_file_refusals(ana, owner):
    assert upload(ana, "northflint", b"x", "0" * 64)[1].status == 422
    assert upload(ana, "sealed", b"readable text")[1].status == 422
    assert upload(ana, "northflint", secrets.token_bytes(4_200_000))[1].status == 413
    assert http("PUT", f"/functions/v1/files/northflint/{'0' * 64}", raw=b"x").status == 401
    owner.execute("insert into cloud.blobs (user_id, app, sha256, bytes, ready) select %s, 'northflint', encode(sha256(n::text::bytea), 'hex'), 4000000, true from generate_series(1, 50) n", (ana.id,))
    assert upload(ana, "northflint", b"one more")[1].status == 413                                          # 200 MB each


def test_a_half_finished_upload_counts_as_missing(ana, owner):
    h = hashlib.sha256(b"abc").hexdigest()
    assert ana.rpc("file_begin", app="northflint", sha256=h, bytes=3).json["stored"] is False                # and then the device lost its connection
    assert ana.push("northflint", change(plain(1), blobs=[h])).status == 422
    assert ana.rpc("file_done", app="northflint", sha256=h).status == 422                                     # saying so doesn't make it so
    assert upload(ana, "northflint", b"abc")[1].json == {"stored": True}


def test_unused_contents_are_collected_and_used_ones_kept(ana, owner, credential):
    (kept, _), (old, _), (unused, _) = (upload(ana, "northflint", secrets.token_bytes(1000)) for _ in range(3))
    gone = ana.rpc("file_path", app="northflint", sha256=unused).json
    item = ana.push("northflint", change(plain(1), blobs=[old])).json["applied"][0]
    ana.push("northflint", change(plain(2), item["id"], 1, blobs=[kept]))
    owner.execute("update cloud.blobs set created_at = now() - interval '2 days'")
    owner.execute("select cloud.tidy()")
    assert {r[0] for r in owner.execute("select sha256 from cloud.blobs")} == {kept, old}                      # an earlier version still needs `old`
    assert http("POST", "/functions/v1/api/v1/collect", {}, token=credential("platform", "collect")).json["deleted"] >= 1
    assert owner.execute("select count(*) from storage.objects where name = %s", (gone,)).fetchone()[0] == 0
    assert owner.execute("select count(*) from cloud.object_deletions").fetchone()[0] == 0


@pytest.mark.parametrize("damage, found", [
    (None, None),
    ("update cloud.sync_heads set head = 0", "items ahead of their counter"),
    ("update cloud.sync_items set seq = 1", "items sharing a position"),
    ("update cloud.sync_history set version = 9", "earlier versions not older than the item"),
    ("update cloud.blobs set ready = false", "items whose contents are missing"),
    ("delete from storage.objects", "contents without their stored object"),
    ("update storage.objects set metadata = metadata || '{\"size\": 1}'", "contents without their stored object"),
    ("delete from cloud.blobs", "stored objects nobody refers to")])
def test_disagreements_between_records_and_files_are_found(ana, owner, damage, found):
    owner.execute("set session_replication_role = replica")
    owner.execute("delete from storage.objects")                                 # what the tests before this one left
    owner.execute("set session_replication_role = origin")
    h, _ = upload(ana, "northflint", b"contents")
    item = ana.push("northflint", change(plain(1), blobs=[h])).json["applied"][0]
    ana.push("northflint", change(plain(2), item["id"], 1, blobs=[h]), change(plain(3)))
    owner.execute("update storage.objects set created_at = now() - interval '2 days'")
    if damage:
        owner.execute("set session_replication_role = replica")                  # past the triggers that would keep things in order
        owner.execute(damage)
        owner.execute("set session_replication_role = origin")
    result = dict(owner.execute("select * from cloud.inconsistencies()").fetchall())
    assert len(result) == 6 and (found in [k for k, n in result.items() if n] if damage else not any(result.values())), result
    owner.execute("select cloud.check_consistency()")
    opened = owner.execute("select detail from cloud.incidents where subject = 'database:consistency' and resolved_at is null").fetchall()
    assert (found in opened[0][0]) if damage else opened == []


def test_earlier_versions(ana, person):
    item = ana.push("northflint", change(plain(0))).json["applied"][0]
    for n in range(1, 14):
        ana.push("northflint", change(plain(n), item["id"], n))
    old = ana.rpc("sync_versions", app="northflint", id=item["id"]).json
    assert [v["version"] for v in old] == list(range(13, 3, -1))
    assert ana.push("northflint", change(old[-1]["body"], item["id"], 14)).json["applied"][0]["body"] == plain(3)
    ben = person("ben")
    ben.rpc("consent_give", app="northflint", policy_version="1")
    assert ben.rpc("sync_versions", app="northflint", id=item["id"]).json == []


def test_requests_are_limited(ana, owner):
    owner.execute("insert into cloud.rate_limits values ('sync:' || encode(sha256(convert_to(%s, 'UTF8')), 'hex'), now(), 300)", (ana.id,))
    assert ana.pull().status == 429 and ana.push("northflint", change(plain(1))).status == 429
    assert owner.execute("select count(*) from cloud.security_events where kind = 'rate_limited'").fetchone()[0] == 1


def test_a_crowd_is_served(person):
    people = [person(f"p{n}") for n in range(3)]
    for p in people:
        p.rpc("consent_give", app="northflint", policy_version="1")
    codes = []
    threads = [threading.Thread(target=lambda n=n: codes.append((people[n % 3].push("northflint", change(plain(n))) if n % 6 else people[n % 3].pull()).status)) for n in range(120)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert codes == [200] * 120
