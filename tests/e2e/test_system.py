"""End to end, against a real copy of the whole stack: gateway, API, worker, PostgreSQL and mailbox."""
import json
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "clients/python"), str(ROOT / "tests")]
from personal_cloud import Cloud, CloudError, Offline, merge  # noqa: E402
from storm import storm  # noqa: E402

URL, MAIL = os.environ["E2E_URL"], os.environ["E2E_MAIL"]
COMPOSE = os.environ["E2E_COMPOSE"].split()
PASSWORD = "e2e-only-" + os.urandom(6).hex()


def compose(*args, **kw):
    return subprocess.run([*COMPOSE, *args], check=True, capture_output=True, text=True, **kw).stdout


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.load(r)


def until(check, seconds=40):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if r := check():
                return r
        except (OSError, CloudError):
            pass
        time.sleep(0.3)
    raise AssertionError("timed out")


@pytest.fixture
def account():
    compose("exec", "-T", "db", "psql", "-qU", "platform_admin", "platform", "-c", "delete from rate_limits")    # one address makes every test account
    email = f"p{os.urandom(4).hex()}@example.org"
    c = Cloud(URL, "northflint", Path("/tmp") / f"pc-{os.urandom(6).hex()}")
    c._send("POST", "/v1/auth/register", {"email": email, "password": PASSWORD})

    def code():
        for m in get(f"{MAIL}/api/v1/search?query=to:{email}")["messages"]:
            if f := re.search(r"\b\d{8}\b", get(f"{MAIL}/api/v1/message/{m['ID']}")["Text"]):
                return f[0]
    c._send("POST", "/v1/auth/verify", {"email": email, "code": until(code)})
    return email


@pytest.fixture
def device(account, tmp_path):
    made = []

    def make():
        c = Cloud(URL, "northflint", tmp_path / f"d{len(made)}")
        assert c.sign_in(account, PASSWORD)
        c.email = account
        c.allow_sync("e2e")
        made.append(c)
        return c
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


def test_background_sync_is_near_real_time(device):
    a, b = device(), device()
    arrived = threading.Event()
    b.start(lambda _: arrived.set())
    time.sleep(1)
    a.put("live", 1)
    started = time.monotonic()
    a.sync()
    assert arrived.wait(10) and b.get("live") == 1
    print(f"\narrived after {time.monotonic() - started:.2f} s")


def test_a_killed_client_loses_nothing(device, account, tmp_path):
    """A process writing and syncing is killed with SIGKILL at random moments. Everything it reported as saved must arrive."""
    folder = tmp_path / "killed"
    c = Cloud(URL, "northflint", folder)
    c.sign_in(account, PASSWORD)
    c.allow_sync("e2e")
    script = f"""
import sys, pathlib, threading; sys.path.insert(0, {str(ROOT / "clients/python")!r})
from personal_cloud import Cloud
c = Cloud({URL!r}, "northflint", pathlib.Path({str(folder)!r})); c.start(); n = int(sys.argv[1])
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
    survivor, other = Cloud(URL, "northflint", folder), device()
    survivor.sync()
    other.sync()
    assert last > 100 and survivor.pending() == 0
    values = {n: survivor.get(n) for n in survivor.names()}
    assert max(values.values()) >= last and values == {n: other.get(n) for n in other.names()}


def test_database_crash_and_recovery(device):
    """PostgreSQL is killed under load. Clients queue, nothing confirmed is lost, and an incident opens and closes by itself."""
    a, b = device(), device()
    a.put("before", 1)
    a.sync()
    compose("kill", "-s", "KILL", "db")
    a.put("during", 2)
    with pytest.raises(CloudError):
        a.sync()
    assert a.get("during") == 2 and a.pending() == 1
    subject = lambda word: [m for m in get(f"{MAIL}/api/v1/messages")["messages"] if word in m["Subject"]]
    until(lambda: subject("[critical] The database is not answering"))
    compose("start", "db")
    until(lambda: a.sync()["pending"] == 0)
    b.sync()
    assert (b.get("before"), b.get("during")) == (1, 2)
    until(lambda: subject("[resolved] The database is not answering"))


def test_api_restart_is_ridden_out(device):
    a, b = device(), device()
    a.start()
    b.start()
    for n in range(30):
        a.put(f"x{n}", n)
        if n == 10:
            compose("restart", "-t", "2", "api")
    until(lambda: len(b.names()) == 30)


def test_offline_client(tmp_path):
    c = Cloud("http://127.0.0.1:9", "northflint", tmp_path / "o")
    c.put("a", 1)
    c.db.execute("insert into state values ('refresh', 'x')")
    with pytest.raises(Offline):
        c.sync()
    assert c.get("a") == 1 and c.pending() == 1
    with pytest.raises(ValueError):
        Cloud("http://example.org", "northflint", tmp_path / "p")


def test_only_the_gateway_is_reachable():
    ports = {s["Service"]: [p["PublishedPort"] for p in s["Publishers"] or [] if p["PublishedPort"]] for s in map(json.loads, compose("ps", "--format", "json").splitlines())}
    assert ports["gateway"] and not ports["db"] and not ports["api"] and not ports["worker"]
    with pytest.raises(urllib.error.HTTPError):
        get(f"{URL}/anything-else")


def test_client_cannot_forge_its_address(device):
    """The gateway overwrites the header the API trusts, so rate limits can't be dodged by inventing addresses."""
    codes = []
    for n in range(24):
        req = urllib.request.Request(f"{URL}/v1/auth/verify", json.dumps({"email": f"a{n}@example.org", "code": "00000000"}).encode(), {"Content-Type": "application/json", "X-Client-Address": f"203.0.113.{n}"})
        try:
            urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            codes.append(e.code)
    assert codes[-1] == 429


def test_server_restored_from_an_older_backup(device, tmp_path):
    """The whole disaster: the server loses everything after the last backup. Devices still have it, notice, and send it again."""
    sql = lambda q, db="postgres": compose("exec", "-T", "db", "psql", "-qAtU", "platform_admin", db, "-c", q).strip()
    a, b, away = device(), device(), device()
    for n in range(5):
        a.put(f"old{n}", {"v": 1})
    a.put("deleted later", 1)
    [d.sync() for d in (a, b, away)]
    file = re.search(r"'file': '([^']+)'", compose("exec", "-T", "worker", "python", "-m", "app.backup", "backup", "platform"))[1]
    a.put("old0", {"v": 2})
    a.put("old0", {"v": 3})
    a.delete("deleted later")
    (tmp_path / "f").write_bytes(os.urandom(5000))
    b.put_file("new file", tmp_path / "f")
    [d.sync() for d in (a, b, a)]
    assert a.pending() == b.pending() == 0                       # all confirmed, and none of it is in the backup
    away.put("old1", {"v": 1, "offline": True})
    compose("stop", "api", "worker")
    sql("alter database platform rename to platform_damaged")
    compose("run", "--rm", "--no-deps", "-T", "worker", "sh", "-c", f'python -m app.backup restore /backups/{file} platform')
    compose("up", "-d")
    until(lambda: get(f"{URL}/healthz")["status"] == "ok")
    for d in (a, b, away):
        assert d.sign_in(a.email, PASSWORD)                      # the backup holds older sessions
    [d.sync() for d in (a, b, away, a, b)]
    want = {"old0": {"v": 3}, "old1": {"v": 1, "offline": True}, "old2": {"v": 1}, "old3": {"v": 1}, "old4": {"v": 1}, "new file": a.get("new file")}
    for d in (a, b, away, device()):
        d.sync()
        assert {n: d.get(n) for n in d.names()} == want and d.pending() == 0
    away.get_file("new file", tmp_path / "copy")
    assert (tmp_path / "copy").read_bytes() == (tmp_path / "f").read_bytes()


def test_the_script_for_two_physical_devices(account):
    ends = [subprocess.Popen([sys.executable, str(ROOT / "scripts/device-test.py"), URL, account, end], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             env={**os.environ, "DEVICE_TEST_PASSWORD": PASSWORD}) for end in ("one", "two")]
    outs = [p.communicate(timeout=120)[0] for p in ends]
    assert all("PASS, but both ends ran on one computer" in o for o in outs), outs


def test_the_outside_watch_notices_a_dead_worker_and_a_dead_server():
    watch = lambda: subprocess.run([sys.executable, str(ROOT / "scripts/uptime.py"), URL, "--tries", "1"], capture_output=True, text=True)
    until(lambda: watch().returncode == 0)
    compose("stop", "worker")
    compose("exec", "-T", "db", "psql", "-qU", "platform_admin", "platform", "-c", "update sources set last_seen = now() - interval '6 minutes'")
    r = watch()
    assert r.returncode == 1 and "monitoring" in r.stdout, r.stdout
    compose("start", "worker")
    compose("stop", "gateway")
    assert watch().returncode == 1
    compose("start", "gateway")
    until(lambda: watch().returncode == 0, 90)


def test_backups_ran_by_themselves():
    def done():
        return json.loads(compose("exec", "-T", "db", "psql", "-U", "platform_admin", "platform", "-Atc", "select json_agg(json_build_array(database, ok, detail)) from backups where kind = 'drill' and finished_at is not null"))
    rows = until(lambda: len(done() or []) >= 3 and done())
    assert {r[0] for r in rows} == {"platform", "northflint", "integritycore"} and all(r[1] for r in rows), rows


@pytest.mark.skipif(not (Path.home() / "Documents/aether-x/backend/.venv").exists(), reason="needs NORTHFLINT on this machine")
def test_northflint_bridge():
    token = compose("exec", "-T", "worker", "python", "-m", "app.manage", "credential", "northflint", "bridge", "metrics").strip()
    r = subprocess.run([sys.executable, str(ROOT / "bridges/northflint.py"), "--cloud", URL, "--name", "this-mac", "--once"], capture_output=True, text=True, env={**os.environ, "PC_TOKEN": token})
    assert r.returncode == 0, r.stderr
    rows = compose("exec", "-T", "db", "psql", "-U", "platform_admin", "platform", "-Atc", "select name, value from metrics where source = 'this-mac'").split()
    assert dict(x.split("|") for x in rows)["memory.total_bytes"] == str(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
