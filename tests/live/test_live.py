"""Against the live project, over the internet: python -m pytest tests/live -s
Four throwaway accounts, a few hundred requests. What would harm a live service (killing parts, filling space) is only tested locally."""
import hashlib
import os
import statistics
import subprocess
import time

import pytest
from people import ROOT, Project, people
from personal_cloud import Cloud, CloudError
from storm import storm


@pytest.fixture(scope="module")
def live():
    return Project(local=bool(os.environ.get("LOCAL")))


@pytest.fixture(scope="module")
def four(live):
    with people(live, 4) as made:
        for p in made:
            p.sign_in()
        yield made


@pytest.fixture
def device(live, tmp_path):
    made = []

    def make(p):
        c = Cloud(live.url, live.key, "northflint", tmp_path / str(len(made)))
        assert c.sign_in(p.email, p.password)
        c.allow_sync("live-test")
        made.append(c)
        return c
    yield make
    [c.stop() for c in made]


def test_the_doors_are_closed(live, four):
    ana, ben = four[:2]
    assert live.http("POST", "/auth/v1/signup", {"email": "synthetic-new@test.invalid", "password": "x" * 20})[0] in (400, 403, 422)
    for table in ("sync_items", "admins", "app_credentials", "metrics"):
        assert live.http("GET", f"/rest/v1/{table}", token=ana.token)[0] == 404
        assert live.http("GET", f"/rest/v1/{table}", token=ana.token, **{"Accept-Profile": "cloud"})[0] in (404, 406)
    assert live.http("POST", "/rest/v1/rpc/me", {})[0] in (401, 403)                                            # not signed in
    assert live.http("POST", "/rest/v1/rpc/me", {}, token=ana.token[:-6] + "AAAAAA")[0] == 401                  # forged
    assert ana.rpc("admin", what="users", args={})[0] in (401, 403)
    for f in ("machine", "backup_state", "recovery_code_use", "deletions"):
        assert ana.rpc(f)[0] in (401, 403, 404)
    assert live.http("GET", "/functions/v1/api/v1/backup/state", token="pca_wrong")[0] == 401
    assert live.http("POST", "/functions/v1/api/v1/collect", {}, token=ben.token)[0] == 401


def test_a_forged_address_gives_no_new_attempts(live):
    """Leaves this network's address without attempts at codes for an hour. Nothing else changes."""
    body = {"code": "wrong", "email": "nobody@test.invalid", "password": "x" * 20, "notice": "beta-1", "adult": True}
    assert 429 in [live.http("POST", "/functions/v1/account/join", body, **{"X-Forwarded-For": f"198.51.100.{n}"})[0] for n in range(21)]


def test_devices_agree_after_offline_edits_and_lost_replies(four, device):
    result = storm([device(four[0]) for _ in range(3)], steps=60, seed=2026)
    print(result)
    assert result["replies lost"] and result["requests that never left"]


def test_people_cannot_reach_each_other(live, four, device, tmp_path):
    ana, ben = device(four[1]), device(four[2])
    data = os.urandom(5_000_000)
    (tmp_path / "in").write_bytes(data)
    ana.put_file("photo", tmp_path / "in")
    ana.put("secret", "of ana")
    ana.sync()
    ben.sync()
    assert ben.names() == []
    second = device(four[1])
    second.sync()
    second.get_file("photo", tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == data
    piece = hashlib.sha256(data[:4_000_000]).hexdigest()
    path = ana._rpc("file_path", app="northflint", sha256=piece)
    with pytest.raises(CloudError) as e:
        ben._rpc("file_path", app="northflint", sha256=piece)
    assert e.value.status == 404
    assert live.http("GET", f"/storage/v1/object/authenticated/files/{path}", token=four[2].token)[0] in (400, 403, 404)
    assert live.http("GET", f"/storage/v1/object/public/files/{path}")[0] in (400, 403, 404)
    item = second._rpc("sync_pull", app="northflint", since=0)["changes"][0]
    r = ben._rpc("sync_push", app="northflint", changes=[{"id": item["id"], "kind": "setting", "base_version": item["version"], "body": item["body"], "blobs": []}])
    assert not r["applied"] or ana._rpc("sync_pull", app="northflint", since=0)["changes"][0] == item           # the same id is another item for ben


def test_changes_arrive_live(four, device):
    a, b = device(four[3]), device(four[3])
    arrived = {}
    b.start(lambda _: arrived.update({b.get("ping"): time.monotonic()}))
    assert _until(lambda: b.listening.is_set())
    times = []
    for n in range(1, 16):
        a.put("ping", n)
        started = time.monotonic()
        a.sync()
        assert _until(lambda n=n: n in arrived), "never arrived"
        times.append((arrived[n] - started) * 1000)
    print(f"device to device: median {statistics.median(times):.0f} ms, worst {max(times):.0f} ms of {len(times)}")


def _until(check, seconds=30):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    return check()


def test_sessions_export_and_deletion(live, four, device):
    p = four[3]
    phone = device(p)
    p.sign_in()
    p.rpc("device_hello", name="browser", app="northflint")
    other = next(d for d in p.rpc("devices")[1] if d["name"] == "Python")
    assert p.rpc("device_end", id=other["id"])[0] in (200, 204)
    assert "northflint" in str(p.rpc("export_me")[1])
    assert live.http("DELETE", "/functions/v1/account", {"password": "wrong"}, token=p.token)[0] == 401
    assert live.http("DELETE", "/functions/v1/account", {"password": p.password}, token=p.token)[0] == 200
    assert p.rpc("me")[0] in (401, 403)
    with pytest.raises(CloudError):
        phone._rpc("me")


def test_the_live_project_has_what_the_repository_says():
    out = subprocess.run([ROOT / "scripts/supabase.sh", "migration", "list", "--remote", "--output-format", "json"], capture_output=True, text=True, cwd=ROOT).stdout
    for f in (ROOT / "supabase/migrations").glob("*.sql"):
        assert out.count(f.name.split("_")[0]) >= 1, f.name
