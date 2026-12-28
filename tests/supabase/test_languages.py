"""The Python, TypeScript and Swift clients on one account, over a network that loses requests and answers: they must agree in the end."""
import http.client
import http.server
import json
import os
import random
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit

import pytest
from conftest import KEY, PASSWORD, ROOT, URL
from personal_cloud import Cloud, CloudError, Offline, merge

CASES = json.loads((ROOT / "clients/merge-cases.json").read_text())


@pytest.fixture(scope="session")
def programs():
    found = {}
    if shutil.which("node"):
        found["typescript"] = ["node", "--no-warnings", str(ROOT / "clients/typescript/device.ts")]
    if os.uname().sysname == "Darwin" and shutil.which("swift"):
        subprocess.run(["swift", "build", "-q", "--package-path", str(ROOT / "clients/swift")], check=True)
        found["swift"] = [str(ROOT / "clients/swift/.build/debug/device")]
    return found


@pytest.fixture
def network():
    """Forwards to the local stack. While `bad` is set, some requests never arrive and some answers never return."""
    state, target = {"bad": 0.0, "lost": 0, "rng": random.Random(7)}, urlsplit(URL).netloc

    class Proxy(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle_any(self):
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            sync = self.path.startswith("/rest/")
            if sync and state["rng"].random() < state["bad"]:
                state["lost"] += 1
                return self.hang_up()
            c = http.client.HTTPConnection(target, timeout=30)
            c.request(self.command, self.path, data, {k: v for k, v in self.headers.items() if k.lower() not in ("host", "accept-encoding")})
            r = c.getresponse()
            body = r.read()
            c.close()
            if sync and state["rng"].random() < state["bad"]:
                state["lost"] += 1
                return self.hang_up()
            self.send_response(r.status)
            self.send_header("Content-Type", r.headers.get("Content-Type") or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def hang_up(self):
            self.close_connection = True

        do_GET = do_POST = do_PUT = do_DELETE = handle_any

        def log_message(self, *_):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", state
    s.shutdown()


class Remote:
    """The same methods as the Python client, carried out by a program in another language."""

    def __init__(self, command, url, folder):
        folder.mkdir(exist_ok=True)
        self.command, self.url, self.folder = command, url, folder
        self.launch()

    def launch(self):
        self.p = subprocess.Popen([*self.command, self.url, KEY, str(self.folder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def crash(self):
        self.p.kill()
        self.p.wait()
        self.launch()

    def __call__(self, what, **args):
        self.p.stdin.write(json.dumps({"do": what, **args}) + "\n")
        self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        if "error" in r:
            raise Offline() if r["offline"] else CloudError(r["status"], r["error"])
        return r["ok"]

    def __getattr__(self, what):
        return lambda *a, **kw: self(what, **dict(zip(("name", "value"), a, strict=False)), **kw)


@pytest.fixture
def devices(programs, network, person, tmp_path):
    p, made = person(), {}
    made["python"] = Cloud(network[0], KEY, "northflint", tmp_path / "python")
    made["python"].sign_in(p.email, PASSWORD)
    made["python"].allow_sync("test")
    for name, command in programs.items():
        d = made[name] = Remote(command, network[0], tmp_path / name)
        assert d("sign_in", email=p.email, password=PASSWORD) is True
        d("allow")
    yield made
    for name in programs:
        made[name].p.kill()


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_all_merge_alike(programs, case, tmp_path):
    _, base, mine, theirs, expected = case
    assert merge(base, mine, theirs) == expected
    for name, command in programs.items():
        d = Remote(command, URL, tmp_path / name)
        assert d("merge", base=base, mine=mine, theirs=theirs) == expected, name
        d.p.kill()


@pytest.mark.parametrize("seed", range(4))
def test_mixed_devices_on_a_bad_network(devices, network, seed):
    rng, names, written, crashes = random.Random(seed), list(devices), {}, 0
    network[1].update(bad=0.12, rng=random.Random(seed))
    for step in range(45):
        who = rng.choice(names)
        d, item = devices[who], rng.choice(["one", "two", "drei/é"])
        d.put(item, {**(d.get(item) or {}), f"{who}{step}": [step, 0.5, "ü🙂", None]})
        written[item, f"{who}{step}"] = step
        if rng.random() < 0.2:
            d.put("gone", who) if d.get("gone") is None else d.delete("gone")
        if rng.random() < 0.4:
            try:
                d.sync()
            except Offline:
                pass
        if who != "python" and rng.random() < 0.1:
            d.crash()
            crashes += 1
    network[1]["bad"] = 0
    for _ in range(3):
        for d in devices.values():
            d.sync()
    copies = {who: {n: d.get(n) for n in d.names()} for who, d in devices.items()}
    assert all(c == copies["python"] for c in copies.values()), copies
    assert all(d.pending() == 0 for d in devices.values())
    assert all(copies["python"][item][key][0] == step for (item, key), step in written.items())
    assert network[1]["lost"] > 3


def test_files_between_languages(devices, tmp_path):
    for sender in devices:
        data = os.urandom(4_200_000)
        (tmp_path / "in").write_bytes(data)
        if sender == "python":
            devices[sender].put_file(sender, tmp_path / "in")
        else:
            devices[sender]("put_file", name=sender, path=str(tmp_path / "in"))
        devices[sender].sync()
        for receiver, d in devices.items():
            d.sync()
            out = tmp_path / f"{sender}-{receiver}"
            if receiver == "python":
                d.get_file(sender, out)
            else:
                d("get_file", name=sender, path=str(out))
            assert out.read_bytes() == data, f"{sender} to {receiver}"


@pytest.mark.parametrize("case", ["same size as before", "a plain value instead"])
def test_a_file_changed_on_two_devices_is_never_mixed(devices, tmp_path, case):
    """Merged field by field, one device's pieces would meet the other's size. In every language, the later device's version wins whole."""
    def file(d, name, data):
        (tmp_path / "in").write_bytes(data)
        d.put_file(name, tmp_path / "in") if isinstance(d, Cloud) else d("put_file", name=name, path=str(tmp_path / "in"))
    for late in devices:
        first = next(d for name, d in devices.items() if name != late)
        file(first, late, b"a" * 1000)
        for d in devices.values():
            d.sync()
        file(first, late, b"b" * 2000)
        first.sync()
        file(devices[late], late, b"c" * 1000) if case.startswith("same") else devices[late].put(late, {"note": 1})
        for d in [devices[late], *devices.values()]:
            d.sync()
        for name, d in devices.items():
            if case.startswith("same"):
                out = tmp_path / "out"
                d.get_file(late, out) if isinstance(d, Cloud) else d("get_file", name=late, path=str(out))
                assert out.read_bytes() == b"c" * 1000 and d.get(late)["size"] == 1000, (late, name)
            else:
                assert d.get(late) == {"note": 1}, (late, name)


def test_a_file_known_only_by_name_gives_way(devices, tmp_path):
    """The server's copy was erased, and one device never opened the file: it can't send it, and must take the new one."""
    def file(d, name, data):
        (tmp_path / "in").write_bytes(data)
        d.put_file(name, tmp_path / "in") if isinstance(d, Cloud) else d("put_file", name=name, path=str(tmp_path / "in"))
    def allow(d):
        d.allow_sync("test") if isinstance(d, Cloud) else d("allow")
    for reader in devices:
        writer = next(d for name, d in devices.items() if name != reader)
        file(writer, reader, f"old {reader}".encode())              # other bytes for each: a device mustn't have them from an earlier round
        for d in devices.values():
            d.sync()
        devices[reader].stop_sync()
        for d in devices.values():
            allow(d)
        file(writer, reader, b"new and longer")
        for d in [writer, devices[reader], *devices.values(), devices[reader]]:
            d.sync()
        out = tmp_path / "out"
        devices[reader].get_file(reader, out) if isinstance(devices[reader], Cloud) else devices[reader]("get_file", name=reader, path=str(out))
        assert out.read_bytes() == b"new and longer" and devices[reader].pending() == 0, reader


def test_changes_arrive_live_in_every_language(devices, programs, tmp_path):
    p = devices["python"]
    for name in programs:                                        # the proxy above doesn't carry WebSockets, so this goes straight to the stack
        d = devices[name]
        d.p.kill()
        d.url = URL
        d.launch()
        d("start")
    time.sleep(2)
    for n in range(3):
        p.put("ping", n)
        p.sync()
        started = time.monotonic()
        while any(devices[name].get("ping") != n for name in programs):
            assert time.monotonic() - started < 4, "too slow for a live update"       # without live updates it takes 5 seconds
            time.sleep(0.05)


def test_a_second_factor_in_every_language(ana, programs, tmp_path):
    from conftest import totp
    ana.second_factor()
    for name, command in programs.items():
        d = Remote(command, URL, tmp_path / name)
        assert d("sign_in", email=ana.email, password=PASSWORD) is False
        while True:                                              # a code can be used once
            try:
                assert d("sign_in", email=ana.email, password=PASSWORD, code=totp(ana.secret, time.time() + 30)) is True
                break
            except CloudError as e:
                assert e.status == 422
                time.sleep(3)
        d.p.kill()


def test_every_language_repairs_a_server_restored_from_an_older_backup(devices, owner):
    names = list(devices)

    def everyone(times=2):
        for _ in range(times):
            for d in devices.values():
                d.sync()
    for d in names:
        devices[d].put(d, {"before": 1})
    devices["python"].put("deleted later", 1)
    everyone()
    owner.execute("create temp table saved as select * from cloud.sync_items")
    head = owner.execute("select head from cloud.sync_heads").fetchone()[0]
    for d in names:                                              # confirmed by the server, then lost with it
        devices[d].put(d, {"before": 1, "after": 2})
        devices[d].put(f"new {d}", d)
    devices["python"].delete("deleted later")
    everyone()
    owner.execute("delete from cloud.sync_items")
    owner.execute("insert into cloud.sync_items select * from saved")
    owner.execute("update cloud.sync_heads set head = %s", (head,))
    owner.execute("insert into cloud.settings (key, value) values ('restored_at', to_jsonb(now()))")
    devices[names[-1]].put(names[-1], {"before": 1, "after": 2, "since": 3})      # an edit after the restore, before this device knows of it
    everyone(3)
    for who, d in devices.items():
        got = {n: d.get(n) for n in d.names()}
        assert got == {**{n: {"before": 1, "after": 2} for n in names}, names[-1]: {"before": 1, "after": 2, "since": 3}, **{f"new {n}": n for n in names}}, who
        assert d.pending() == 0


def test_turning_sync_off_and_on_in_every_language(devices):
    for who, d in devices.items():
        d.put(who, 1)
        d.sync()
        d.stop_sync()
        with pytest.raises(CloudError):
            d.sync()
        for each in devices.values():
            each.allow_sync("test") if each is devices["python"] else each("allow")
        d.sync()
        assert d.get(who) == 1 and d.pending() == 0


def test_signing_out_works_after_the_session_ended_elsewhere(devices, owner):
    for d in devices.values():
        d.put("kept", 1)
    owner.execute("delete from auth.sessions")
    for d in devices.values():
        with pytest.raises(CloudError):
            d.sync()
        d.sign_out()
        assert d.get("kept") == 1 and d.pending() == 1


def test_a_device_never_mixes_two_peoples_data(devices, person, owner):
    other = person("ben")
    for d in devices.values():
        d.put("mine", 1)                                          # not sent yet
        d.sign_out()
        with pytest.raises(CloudError, match="another account"):
            d.sign_in(email=other.email, password=PASSWORD)
    assert owner.execute("select count(*) from cloud.sync_items where user_id = %s", (other.id,)).fetchone()[0] == 0
    assert owner.execute("select count(*) from auth.sessions where user_id = %s", (other.id,)).fetchone()[0] == 1      # only the one the test made
