import base64
import hashlib
import json
import os
import random
import secrets
import threading
import time
import uuid

import psycopg
import pytest


def plain(value):
    return base64.b64encode(json.dumps(value).encode()).decode()


def cipher(n=60):
    return base64.b64encode(b"\xff" + secrets.token_bytes(n)).decode()


def change(body, id=None, base=0, kind="setting"):
    return {"id": id or str(uuid.uuid4()), "kind": kind, "base_version": base, "body": body}


def push(p, app, *changes):
    return p("POST", f"/v1/sync/{app}", json={"changes": list(changes)})


@pytest.fixture
def ana(person):
    p = person("ana@example.org")
    for app in ("northflint", "sealed"):
        p("PUT", f"/v1/me/consents/{app}", json={"policy_version": "2026-12"})
    return p


def test_nothing_syncs_without_consent(person):
    p = person()
    assert push(p, "sealed", change(cipher())).status_code == 403
    assert p("GET", "/v1/sync/sealed").status_code == 403


def test_withdrawing_erases_the_server_copy(ana, owner):
    push(ana, "sealed", change(cipher()))
    assert ana("DELETE", "/v1/me/consents/sealed").status_code == 204
    assert owner.execute("select count(*) from sync_items where app = 'sealed'").fetchone()[0] == 0
    assert push(ana, "sealed", change(cipher())).status_code == 403


def test_an_encrypting_app_refuses_readable_data(ana):
    assert push(ana, "sealed", change(plain({"diary": "something private that is long enough"}))).status_code == 422
    assert push(ana, "sealed", change(cipher(5))).status_code == 422
    assert push(ana, "sealed", change(cipher(), kind="cvv")).status_code == 422
    assert push(ana, "integritycore", change(cipher())).status_code == 404


def test_conflict_returns_the_servers_copy_and_changes_nothing(ana):
    item = push(ana, "northflint", change(plain("one"))).json()["applied"][0]
    assert push(ana, "northflint", change(plain("phone"), item["id"], 1)).json()["applied"][0]["version"] == 2
    r = push(ana, "northflint", change(plain("laptop"), item["id"], 1), change(plain("unrelated"))).json()
    assert r["conflicts"][0]["body"] == plain("phone") and len(r["applied"]) == 1
    merged = push(ana, "northflint", change(plain("merged"), item["id"], r["conflicts"][0]["version"])).json()
    assert merged["applied"][0]["version"] == 3


def test_a_retried_push_is_harmless(ana):
    ch = change(plain("x"))
    first, second = push(ana, "northflint", ch).json(), push(ana, "northflint", ch).json()
    assert first["applied"][0]["version"] == second["applied"][0]["version"] == 1 and not second["conflicts"]


def test_deletions_reach_other_devices(ana):
    item = push(ana, "northflint", change(plain("x"))).json()
    push(ana, "northflint", change(None, item["applied"][0]["id"], 1))
    r = ana("GET", f"/v1/sync/northflint?since={item['cursor']}").json()
    assert r["changes"][0]["deleted"] and r["changes"][0]["body"] is None


def test_waiting_pull_returns_when_another_device_writes(ana):
    got = {}

    def wait():
        started = time.monotonic()
        got["r"] = ana("GET", "/v1/sync/northflint?since=0&wait=15").json()
        got["s"] = time.monotonic() - started
    t = threading.Thread(target=wait)
    t.start()
    time.sleep(1.5)
    push(ana, "northflint", change(plain("live")))
    t.join()
    assert got["r"]["changes"][0]["body"] == plain("live") and got["s"] < 6


def test_other_people_see_and_change_nothing(ana, person):
    item = push(ana, "northflint", change(plain("ana's"))).json()["applied"][0]
    ben = person("ben@example.org")
    ben("PUT", "/v1/me/consents/northflint", json={"policy_version": "1"})
    assert ben("GET", "/v1/sync/northflint").json()["changes"] == []
    guess = push(ben, "northflint", change(plain("ben's"), item["id"], 1)).json()
    assert guess["conflicts"][0] == {"id": item["id"], "version": 0, "deleted": True, "blobs": [], "body": None}    # no hint that it exists
    assert push(ben, "northflint", change(plain("ben's"), item["id"], 0)).json()["applied"][0]["version"] == 1
    assert ana("GET", "/v1/sync/northflint").json()["changes"][0]["body"] == plain("ana's")


def test_admin_cannot_read_synced_items_even_in_the_database(ana):
    push(ana, "sealed", change(cipher()))
    with psycopg.connect(os.environ["PLATFORM_DATABASE_URL"]) as c:
        c.execute("select set_config('app.mode', 'admin', true)")
        assert c.execute("select count(*) from sync_items").fetchone()[0] == 0
        assert c.execute("select count(*) from consents").fetchone()[0] == 0
        assert c.execute("select items from sync_totals() where app = 'sealed'").fetchone()[0] == 1


def test_devices_working_offline_and_at_once_converge(ana):
    """Four devices edit the same items concurrently, merging on conflict. Every acknowledged addition must survive and all
    devices must end identical. A lost update or a skipped cursor fails this."""
    ids = [str(uuid.uuid4()) for _ in range(3)]
    acked, failures = [set() for _ in range(4)], []
    final = [None] * 4

    def device(n):
        rng, local, cursor = random.Random(n), {}, 0

        def pull():
            nonlocal cursor
            while True:
                r = ana("GET", f"/v1/sync/northflint?since={cursor}").json()
                for x in r["changes"]:
                    local[x["id"]] = (x["version"], set(json.loads(base64.b64decode(x["body"]))))
                cursor = r["cursor"]
                if not r["more"]:
                    return
        try:
            for step in range(12):
                if rng.random() < 0.4:                     # otherwise "offline": edits an old copy
                    pull()
                item, mark = rng.choice(ids), f"{n}-{step}"
                version, value = local.get(item, (0, set()))
                while True:
                    r = push(ana, "northflint", change(plain(sorted(value | {mark})), item, version)).json()
                    if r["applied"]:
                        acked[n].add((item, mark))
                        break
                    c = r["conflicts"][0]
                    version, value = c["version"], set(json.loads(base64.b64decode(c["body"]))) if c["body"] else set()
            barrier.wait()
            pull()
            final[n] = local
        except Exception as e:
            failures.append(e)
            barrier.abort()
    barrier = threading.Barrier(4)
    threads = [threading.Thread(target=device, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not failures
    assert final[0] == final[1] == final[2] == final[3]
    for item, mark in set().union(*acked):
        assert mark in final[0][item][1]


def test_flags_versions_and_configuration(http, boss):
    assert boss("PUT", "/v1/admin/apps/sealed", json={"min_version": "1.2.0", "latest_version": "1.10.0", "config": {"tips": 3}}).status_code == 200
    boss("PUT", "/v1/admin/apps/sealed/flags/new_home", json={"enabled": True, "rollout": 30, "min_version": "1.9.0"})
    old = http.get("/v1/apps/sealed/config?version=1.1.9").json()
    assert not old["supported"] and old["config"] == {"tips": 3} and not old["flags"]["new_home"]
    on = [http.get(f"/v1/apps/sealed/config?version=1.10.0&install={i}").json()["flags"]["new_home"] for i in range(300)]
    assert 60 < sum(on) < 120
    assert on[:20] == [http.get(f"/v1/apps/sealed/config?version=1.10.0&install={i}").json()["flags"]["new_home"] for i in range(20)]
    boss("PUT", "/v1/admin/apps/sealed/flags/new_home", json={"enabled": False, "rollout": 100})
    assert not http.get("/v1/apps/sealed/config?version=9.0.0&install=1").json()["flags"]["new_home"]


def upload(p, app, data, name=None):
    h = name or hashlib.sha256(data).hexdigest()
    return h, p("PUT", f"/v1/files/{app}/{h}", content=data)


def test_files(ana, person, owner):
    data = secrets.token_bytes(300_000)
    h, r = upload(ana, "northflint", data)
    assert r.json() == {"stored": True} and upload(ana, "northflint", data)[1].json() == {"stored": False}
    assert push(ana, "northflint", {**change(plain({"name": "a.bin"})), "blobs": [h]}).json()["applied"][0]["blobs"] == [h]
    assert ana("GET", f"/v1/files/northflint/{h}").content == data
    ben = person("ben@example.org")
    ben("PUT", "/v1/me/consents/northflint", json={"policy_version": "1"})
    assert ben("GET", f"/v1/files/northflint/{h}").status_code == 404
    assert ana("GET", f"/v1/files/sealed/{h}").status_code == 404                                   # nor another application
    assert push(ben, "northflint", {**change(plain("x")), "blobs": [h]}).status_code == 422
    stored = [open(os.path.join(os.environ["PLATFORM_OBJECT_STORE"], f), "rb").read() for f in os.listdir(os.environ["PLATFORM_OBJECT_STORE"])]
    assert stored and not any(data[:64] in s for s in stored)


def test_file_refusals(ana):
    assert upload(ana, "northflint", b"x", "0" * 64)[1].status_code == 422
    assert upload(ana, "sealed", b"readable text")[1].status_code == 422
    assert upload(ana, "northflint", secrets.token_bytes(5_000_000))[1].status_code == 413
    assert upload(ana, "northflint", secrets.token_bytes(3_000_000))[1].status_code == 201
    assert upload(ana, "northflint", secrets.token_bytes(3_000_000))[1].status_code == 413          # quota: 5 MB in tests


def test_unused_contents_are_collected_and_used_ones_kept(ana, owner):
    from app.config import WorkerSettings
    from app.worker import Worker
    (kept, _), (old, _), (unused, _) = (upload(ana, "northflint", secrets.token_bytes(1000)) for _ in range(3))
    item = push(ana, "northflint", {**change(plain(1)), "blobs": [old]}).json()["applied"][0]
    push(ana, "northflint", {**change(plain(2), item["id"], 1), "blobs": [kept]})
    owner.execute("update blobs set created_at = now() - interval '2 days'")
    w = Worker(WorkerSettings())
    w.retention()
    assert {r[0] for r in owner.execute("select sha256 from blobs")} == {kept, old}                 # an earlier version still needs `old`
    name = str(owner.execute("select object from object_deletions").fetchone()[0])
    folder = os.environ["PLATFORM_OBJECT_STORE"]
    assert name in os.listdir(folder)
    owner.execute("update object_deletions set after = now() - interval '1 second'")
    w.retention()
    assert name not in os.listdir(folder)


def test_earlier_versions(ana):
    item = push(ana, "northflint", change(plain(0))).json()["applied"][0]
    for n in range(1, 14):
        push(ana, "northflint", change(plain(n), item["id"], n))
    old = ana("GET", f"/v1/sync/northflint/items/{item['id']}/versions").json()
    assert [v["version"] for v in old] == list(range(13, 3, -1))
    assert push(ana, "northflint", change(old[-1]["body"], item["id"], 14)).json()["applied"][0]["body"] == plain(3)


def test_sync_monitoring_counts_without_naming_anyone(ana, boss, owner):
    from app.config import WorkerSettings
    from app.worker import Worker
    push(ana, "northflint", change(plain(1)))
    for _ in range(5):
        assert ana("POST", "/v1/sync/northflint/report", json={"failure": "decrypt"}).status_code == 202
    out = boss("GET", "/v1/admin/sync").json()
    assert {(o["outcome"], o["hour"]) for o in out["outcomes"]} == {("applied", 1), ("device_decrypt", 5)}
    Worker(WorkerSettings()).security()
    assert owner.execute("select title from incidents").fetchone()[0] == "Synchronisation is failing on northflint devices"


def test_saved_is_said_only_after_the_commit(http, person, monkeypatch):
    p, order = person(), []
    p("PUT", "/v1/me/consents/northflint", json={"policy_version": "1"})
    commit = psycopg.Connection.commit

    async def spy(scope, receive, send):
        async def tell(message):
            if message["type"] == "http.response.start":
                order.append("reply")
            await send(message)
        await http.app(scope, receive, tell)

    def slow(conn):
        time.sleep(0.05)
        commit(conn)
        order.append("commit")
    monkeypatch.setattr(psycopg.Connection, "commit", slow)
    from fastapi.testclient import TestClient
    r = TestClient(spy).post("/v1/sync/northflint", json={"changes": [change(plain(1))]}, headers={"Authorization": f"Bearer {p.access}"})
    assert r.status_code == 200 and "commit" in order and order[-1] == "reply"


def test_a_crowd_doesnt_lock_itself_out(http, person):
    """More simultaneous requests than connections and threads: they queue instead of each waiting for what another holds."""
    people = [person(f"p{n}@example.org") for n in range(3)]
    for p in people:
        p("PUT", "/v1/me/consents/northflint", json={"policy_version": "1"})
    start, codes = threading.Barrier(180), []

    def one(n):
        start.wait()
        p = people[n % 3]
        codes.append((push(p, "northflint", change(plain(n))) if n % 6 else p("GET", "/v1/sync/northflint?since=0&wait=1")).status_code)
    threads = [threading.Thread(target=one, args=(n,)) for n in range(180)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert codes == [200] * 180
