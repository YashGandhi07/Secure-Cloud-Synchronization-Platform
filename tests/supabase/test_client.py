"""The Python client, the backup program and the bridges, end to end against a local Supabase whose parts get killed."""
import os
import random
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from conftest import DB, KEY, PASSWORD, ROOT, SECRET, URL, api
from personal_cloud import Cloud, CloudError, Offline, merge
from storm import storm

PROJECT = "personal-cloud"
BACKUP = [sys.executable, str(ROOT / "backup/cloud_backup.py")]


def docker(*args):
    subprocess.run(["docker", *args], check=True, capture_output=True)


def until(check, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if r := check():
                return r
        except (OSError, CloudError, psycopg.Error, AssertionError):
            pass
        time.sleep(0.3)
    raise AssertionError("timed out")


@pytest.fixture
def device(person, tmp_path):
    made, p = [], person()

    def make():
        c = Cloud(URL, KEY, "northflint", tmp_path / f"d{len(made)}")
        assert c.sign_in(p.email, PASSWORD)
        c.email = p.email
        c.allow_sync("e2e")
        made.append(c)
        return c
    make.person = p
    yield make
    [c.stop() for c in made]


def test_merge():
    assert merge({"a": 1, "b": 1}, {"a": 2, "b": 1}, {"a": 1, "b": 3, "c": 4}) == {"a": 2, "b": 3, "c": 4}
    assert merge({"a": 1, "b": 1}, {"b": 1}, {"a": 1, "b": 2}) == {"b": 2}          # deleted here, untouched there
    assert merge({"a": 1}, {}, {"a": 5}) == {"a": 5} and merge({"a": 1}, {"a": 5}, {}) == {"a": 5}      # an edit beats a deletion
    assert merge(None, 1, 2) == 1 and merge(1, 1, 2) == 2


def test_two_devices_offline_edits_files_and_history(device, tmp_path):
    a, b = device(), device()
    a.put("theme", {"dark": True, "size": 12})
    big = tmp_path / "big.bin"
    big.write_bytes(random.Random(1).randbytes(9_000_000))
    a.put_file("report", big)
    a.sync()
    b.sync()
    assert b.get("theme") == {"dark": True, "size": 12}
    b.get_file("report", tmp_path / "copy.bin")
    assert (tmp_path / "copy.bin").read_bytes() == big.read_bytes()
    a.put("theme", {"dark": False, "size": 12})
    b.put("theme", {"dark": True, "size": 14})
    b.put("new", 1)
    b.sync()
    a.sync()
    b.sync()
    assert a.get("theme") == b.get("theme") == {"dark": False, "size": 14} and a.get("new") == 1
    a.delete("new")
    a.sync()
    b.sync()
    assert b.get("new") is None and b.names() == ["report", "theme"]


def test_many_devices_mostly_offline_with_lost_replies(device):
    print("", storm([device() for _ in range(5)], 150, seed=12))


def test_turning_sync_off_and_on_again(device, tmp_path):
    a, b = device(), device()
    (tmp_path / "f").write_bytes(b"contents")
    a.put_file("f", tmp_path / "f")
    a.sync()
    b.stop_sync()
    with pytest.raises(CloudError):
        a.sync()
    a.allow_sync("e2e")
    a.sync()
    c = device()
    c.sync()
    c.get_file("f", tmp_path / "g")
    assert (tmp_path / "g").read_bytes() == b"contents"


def test_an_item_first_met_as_deleted_can_come_back(device):
    a, b = device(), device()
    a.put("note", 1)
    a.sync()
    a.delete("note")
    a.sync()
    b.sync()                                                     # all this device ever hears of it is the deletion
    a.put("note", 2)
    a.sync()
    b.sync()
    assert b.names() == ["note"] and b.get("note") == 2


def test_a_second_factor_is_asked_for(device, tmp_path):
    from conftest import totp
    p = device.person
    p.second_factor()
    c = Cloud(URL, KEY, "northflint", tmp_path / "x")
    assert c.sign_in(p.email, PASSWORD) is False
    time.sleep(30 - time.time() % 30 + 1)                         # each code works once
    assert c.sign_in(p.email, PASSWORD, totp(p.secret)) is True
    c.allow_sync("e2e")
    c.sync()


def test_changes_arrive_live(device):
    a, b = device(), device()
    arrived = threading.Event()
    b.start(lambda _: arrived.set())
    assert b.listening.wait(20)                                   # by Realtime, not by asking every few seconds
    delays = []
    for n in range(10):
        time.sleep(0.5)
        arrived.clear()
        a.put("live", n)
        started = time.monotonic()
        a.sync()
        assert arrived.wait(10) and b.get("live") == n
        delays.append(time.monotonic() - started)
    print(f"\narrived after {sorted(delays)[5]:.2f} s in the middle, {max(delays):.2f} s at most")


def test_live_channels_are_private(device, person, tmp_path):
    def listens(email, topic_of):
        c = Cloud(URL, KEY, "northflint", tmp_path / uuid.uuid4().hex)
        c.sign_in(email, PASSWORD)
        c._set("person", topic_of)
        c._listen()
        try:
            return c.listening.wait(4)
        finally:
            c.stop()
    ana, ben = device.person, person("ben")
    assert listens(ben.email, ben.id) and not listens(ben.email, ana.id)


def test_without_live_updates_it_still_syncs(device, monkeypatch):
    a, b = device(), device()
    monkeypatch.setattr(b, "_listen", lambda: None)
    b.start()
    a.put("x", 1)
    a.sync()
    until(lambda: b.get("x") == 1, 15)


def test_a_killed_client_loses_nothing(device, tmp_path):
    """A process writing and syncing is killed with SIGKILL at random moments. Everything it reported as saved must arrive."""
    folder, email = tmp_path / "killed", device.person.email
    c = Cloud(URL, KEY, "northflint", folder)
    c.sign_in(email, PASSWORD)
    c.allow_sync("e2e")
    script = f"""
import sys, pathlib, threading; sys.path.insert(0, {str(ROOT / "clients/python")!r})
from personal_cloud import Cloud
c = Cloud({URL!r}, {KEY!r}, "northflint", pathlib.Path({str(folder)!r})); c.start(); n = int(sys.argv[1])
while True:
    c.put(f"k{{n % 25}}", n); print(n, flush=True); n += 1; threading.Event().wait(0.004)
"""
    last, rng = 0, random.Random(7)
    for _ in range(8):
        p = subprocess.Popen([sys.executable, "-c", script, str(last + 1)], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        time.sleep(rng.uniform(0.1, 0.9))
        p.send_signal(signal.SIGKILL)
        out = p.communicate()[0].split()
        last = int(out[-1]) if out else last + 1
    survivor, other = Cloud(URL, KEY, "northflint", folder), device()
    survivor.sync()
    other.sync()
    assert last > 100 and survivor.pending() == 0
    values = {n: survivor.get(n) for n in survivor.names()}
    assert max(values.values()) >= last and values == {n: other.get(n) for n in other.names()}


@pytest.mark.parametrize("part", ["db", "rest", "kong", "realtime"])
def test_a_part_of_the_server_dies(device, part):
    """Killed while two devices work in the background. They queue, reconnect by themselves, and nothing confirmed is lost."""
    a, b = device(), device()
    a.put("before", 1)
    a.sync()
    a.start()
    b.start()
    docker("kill", f"supabase_{part}_{PROJECT}")
    try:
        for n in range(20):
            a.put(f"during{n}", n)
            time.sleep(0.05)
    finally:
        docker("start", f"supabase_{part}_{PROJECT}")
    until(lambda: a.pending() == 0 and len(b.names()) == 21, 150)
    assert b.get("before") == 1 and b.get("during19") == 19


def test_offline_client(tmp_path):
    c = Cloud("http://127.0.0.1:9", KEY, "northflint", tmp_path / "o")
    c.put("a", 1)
    c.db.execute("insert into state values ('refresh', 'x')")
    with pytest.raises(Offline):
        c.sync()
    assert c.get("a") == 1 and c.pending() == 1
    with pytest.raises(ValueError):
        Cloud("http://example.org", KEY, "northflint", tmp_path / "p")


@pytest.fixture
def backup(credential, owner, tmp_path):
    env = {**os.environ, "SOURCE_DB_URL": DB, "SCRATCH_DB_URL": DB, "API_URL": f"{URL}/functions/v1/api", "BACKUP_TOKEN": credential("platform", "backup"),
           "BACKUP_KEY": subprocess.run([*BACKUP, "key"], capture_output=True, text=True, check=True).stdout.strip(), "TARGET_DB_URL": DB, "TARGET_URL": URL, "TARGET_SECRET_KEY": SECRET}
    owner.execute("select cron.alter_job(jobid, active := false) from cron.job")
    yield lambda *args, **more: subprocess.run([*BACKUP, *map(str, args)], capture_output=True, text=True, env={**env, **more})
    owner.execute("select cron.alter_job(jobid, active := true) from cron.job")


def test_server_restored_from_an_older_backup(device, backup, owner, tmp_path):
    """The whole disaster: the server loses everything. Accounts, second factors, data and files come back from the backup; what
    was confirmed after it is still on the devices, which notice and send it again."""
    a, b, away = device(), device(), device()
    for n in range(5):
        a.put(f"old{n}", {"v": 1})
    a.put("deleted later", 1)
    (tmp_path / "old").write_bytes(os.urandom(5000))
    a.put_file("old file", tmp_path / "old")
    [d.sync() for d in (a, b, away)]
    r = backup("backup", tmp_path / "copies")
    assert r.returncode == 0, r.stdout + r.stderr
    a.put("old0", {"v": 2})
    a.put("old0", {"v": 3})
    a.delete("deleted later")
    (tmp_path / "f").write_bytes(os.urandom(5000))
    b.put_file("new file", tmp_path / "f")
    [d.sync() for d in (a, b, a)]
    assert a.pending() == b.pending() == 0                       # all confirmed, and none of it is in the backup
    away.put("old1", {"v": 1, "offline": True})
    archive = next((tmp_path / "copies").glob("*.pcbak"))
    assert "already has accounts" in (r := backup("restore", archive)).stderr, r.stderr      # never over a living project
    owner.execute("delete from auth.users")
    r = backup("restore", archive)
    assert r.returncode == 0 and "1 of 1 files sent" in r.stdout, r.stdout + r.stderr
    for d in (a, b, away):
        assert d.sign_in(d.email, PASSWORD)                      # sessions aren't in backups
    [d.sync() for d in (a, b, away, a, b)]
    want = {"old0": {"v": 3}, "old1": {"v": 1, "offline": True}, "old2": {"v": 1}, "old3": {"v": 1}, "old4": {"v": 1}, "new file": a.get("new file"), "old file": a.get("old file")}
    for d in (a, b, away, device()):
        d.sync()
        assert {n: d.get(n) for n in d.names()} == want and d.pending() == 0
    for name, source in (("new file", "f"), ("old file", "old")):
        away.get_file(name, tmp_path / "copy")
        assert (tmp_path / "copy").read_bytes() == (tmp_path / source).read_bytes()


def test_drills_compare_everything_and_notice_damage(device, backup, owner, credential, tmp_path):
    secret, folder = credential("integritycore", "verify"), tmp_path / "copies"
    canary = api("POST", "/v1/verify/canaries", secret, raw=b"written by someone else").json["id"]
    a = device()
    (tmp_path / "f").write_bytes(os.urandom(9000))
    a.put_file("file", tmp_path / "f")
    a.sync()
    assert backup("backup", folder).returncode == 0
    r = backup("drill", folder)
    assert r.returncode == 0 and "rows identical; 2 files intact" in r.stdout, r.stdout + r.stderr
    # The drill replaced this database by the backup, in which this backup itself isn't recorded yet: only the drill is.
    assert owner.execute("select kind, ok from cloud.backups").fetchall() == [("drill", True)]
    assert api("GET", f"/v1/verify/canaries/{canary}/restored", secret).data == b"written by someone else"
    archive = next(folder.glob("*.pcbak"))
    whole = archive.read_bytes()
    assert b"northflint" not in whole and device.person.email.encode() not in whole
    for damaged in (whole[:-1], whole[:300] + bytes([whole[300] ^ 1]) + whole[301:]):
        archive.write_bytes(damaged)
        r = backup("drill", folder)
        assert r.returncode == 1 and "FAILED" in r.stdout
    archive.write_bytes(whole)
    assert "wrong key" in backup("drill", folder, BACKUP_KEY="A" * 43 + "=").stdout
    piece = next((folder / "files" / device.person.id).iterdir())
    piece.write_bytes(next((folder / "files/canaries").iterdir()).read_bytes())                 # a valid file in the wrong place
    assert "a stored file is damaged" in backup("drill", folder).stdout
    assert owner.execute("select count(*) from cloud.incidents where subject = 'backup:failed'").fetchone()[0] >= 1


def test_the_script_for_two_physical_devices(person):
    p = person()
    ends = [subprocess.Popen([sys.executable, str(ROOT / "scripts/device-test.py"), URL, KEY, p.email, end], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             env={**os.environ, "DEVICE_TEST_PASSWORD": PASSWORD}) for end in ("one", "two")]
    outs = [e.communicate(timeout=120)[0] for e in ends]
    assert all("PASS, but both ends ran on one computer" in o for o in outs), outs


def test_the_outside_watch(owner, credential):
    def watch(url=f"{URL}/functions/v1/api", *args, **env):
        return subprocess.run([sys.executable, str(ROOT / "scripts/uptime.py"), url, *(args or ("--tries", "1"))], capture_output=True, text=True, env={**os.environ, **env})
    owner.execute("select cloud.watch()")
    assert watch().returncode == 0
    owner.execute("insert into cloud.incidents (subject, severity, title) values ('test', 'critical', 'test')")
    assert "healthy" in watch().stdout
    assert watch("http://127.0.0.1:9").returncode == 1
    token = credential("platform", "backup")
    assert watch(f"{URL}/functions/v1/api", "--due", BACKUP_TOKEN=token).stdout.strip() == "due=yes"
    owner.execute("insert into cloud.backups (database, kind, started_at, finished_at, ok) values ('supabase', 'drill', now(), now(), true)")
    assert watch(f"{URL}/functions/v1/api", "--due", BACKUP_TOKEN=token).stdout.strip() == "due=no"


@pytest.mark.skipif(not (Path.home() / "Documents/aether-x/backend/.venv").exists(), reason="needs NORTHFLINT on this machine")
def test_northflint_bridge(credential, owner, tmp_path):
    def bridge(cloud):
        return subprocess.run([sys.executable, str(ROOT / "bridges/northflint.py"), "--cloud", cloud, "--name", "this-mac", "--once", "--spool", str(tmp_path / "spool")],
                              capture_output=True, text=True, env={**os.environ, "PC_TOKEN": credential("northflint", "metrics")})
    assert "waiting 1" in bridge("http://127.0.0.1:9").stderr                 # no connection: the reading is kept
    r = bridge(f"{URL}/functions/v1/api")
    assert r.returncode == 0 and "sent 2, waiting 0" in r.stdout, r.stderr
    assert owner.execute("select count(distinct at) from cloud.metrics where source = 'this-mac'").fetchone()[0] == 2
    rows = dict(owner.execute("select name, value from cloud.metrics where source = 'this-mac' order by at").fetchall())
    assert rows["memory.total_bytes"] == os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
