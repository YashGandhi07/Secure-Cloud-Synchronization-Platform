"""Against the deployed server, over the internet. LIVE_URL, LIVE_SEED (see accounts.py), LIVE_DB, LIVE_STORE, LIVE_VAULT."""
import base64
import hashlib
import hmac
import json
import os
import random
import signal
import socket
import ssl
import statistics
import struct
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
from personal_cloud import Cloud  # noqa: E402
from storm import storm  # noqa: E402

URL, SEED = os.environ["LIVE_URL"], os.environ["LIVE_SEED"]
HOST = URL.removeprefix("https://")
derive = lambda what, n: hashlib.sha256(f"{SEED}:{what}:{n}".encode()).hexdigest()
email = lambda n: f"synthetic-{derive('name', n)[:12]}@test.invalid"


def http(method, url, body=None, token=None, **headers):
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **headers}, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def device(n, folder):
    """The first device of an account uses the session accounts.py prepared: the server allows 20 sign-ins in 15 minutes."""
    c = Cloud(URL, "northflint", folder)
    if n in prepared:
        prepared.remove(n)
        c._set("refresh", derive("refresh", n))
    else:
        assert c.sign_in(email(n), derive("password", n))
    c.allow_sync("synthetic")
    return c


prepared = set(range(6))


def test_two_devices_edit_offline_and_agree(tmp_path):
    a, b = device(0, tmp_path / "a"), device(0, tmp_path / "b")
    a.put("theme", {"dark": True, "size": 12})
    big = tmp_path / "big.bin"
    big.write_bytes(random.Random(1).randbytes(9_000_000))
    a.put_file("report", big)
    a.sync(), b.sync()
    b.get_file("report", tmp_path / "copy.bin")
    assert (tmp_path / "copy.bin").read_bytes() == big.read_bytes()
    a.put("theme", {"dark": False, "size": 12})                 # neither device has told the other
    b.put("theme", {"dark": True, "size": 14})
    b.sync(), a.sync(), b.sync()
    assert a.get("theme") == b.get("theme") == {"dark": False, "size": 14}
    a.delete("theme")
    a.sync(), b.sync()
    assert b.get("theme") is None


def test_changes_arrive_in_near_real_time(tmp_path):
    a, b = device(1, tmp_path / "a"), device(1, tmp_path / "b")
    b.start()
    time.sleep(2)
    took = []
    for n in range(12):
        a.put("live", n)
        started = time.monotonic()
        a.sync()
        while b.get("live") != n:
            assert time.monotonic() - started < 15, "didn't arrive"
            time.sleep(0.01)
        took.append(time.monotonic() - started)
        time.sleep(0.5)
    b.stop()
    print(f"\ndevice to device: median {statistics.median(took):.2f} s, worst {max(took):.2f} s of {len(took)}")


def test_a_killed_client_loses_nothing(tmp_path):
    folder = tmp_path / "killed"
    device(2, folder)
    script = f"""
import sys, pathlib, threading; sys.path.insert(0, {str(ROOT / "clients/python")!r})
from personal_cloud import Cloud
c = Cloud({URL!r}, "northflint", pathlib.Path({str(folder)!r})); c.start(); n = int(sys.argv[1])
while True:
    c.put(f"k{{n % 25}}", n); print(n, flush=True); n += 1; threading.Event().wait(0.01)
"""
    last, rng = 0, random.Random(7)
    for _ in range(6):
        p = subprocess.Popen([sys.executable, "-c", script, str(last + 1)], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        time.sleep(rng.uniform(0.3, 1.8))
        p.send_signal(signal.SIGKILL)
        out = p.communicate()[0].split()
        last = int(out[-1]) if out else last + 1
    survivor, other = Cloud(URL, "northflint", folder), device(2, tmp_path / "other")
    survivor.sync(), other.sync()
    values = {n: survivor.get(n) for n in survivor.names()}
    assert max(values.values()) >= last > 50 and survivor.pending() == 0 and values == {n: other.get(n) for n in other.names()}


def test_many_devices_mostly_offline_with_lost_replies(tmp_path):
    print("", storm([device(3, tmp_path / str(n)) for n in range(5)], 200, seed=int(time.time())))


def test_silent_waiting_is_always_answered(tmp_path):
    """A third of quiet connections used to die on the way home; the gateway's keep-alives prevent it. See deploy/Caddyfile."""
    d, answers = device(2, tmp_path / "w"), []
    d.sync()
    since = d._get("cursor")
    d._call("GET", "/v1/me")

    def wait():
        answers.append(http("GET", f"{URL}/v1/sync/northflint?since={since}&wait=12", token=d.access)[0])
    threads = [threading.Thread(target=wait) for _ in range(40)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert answers == [200] * 40


def test_people_are_separated(tmp_path):
    mine, theirs = device(4, tmp_path / "m"), device(5, tmp_path / "t")
    (tmp_path / "f").write_bytes(b"private " + os.urandom(16))
    mine.put_file("f", tmp_path / "f")
    mine.sync(), theirs.sync()
    piece = mine.get("f")["pieces"][0]
    assert theirs.names() == []
    assert http("GET", f"{URL}/v1/files/northflint/{piece}", token=theirs.access)[0] == 404
    assert http("GET", f"{URL}/v1/files/northflint/{piece}")[0] == 401
    for path in ("overview", "security", "accounts", "settings", "databases", "logs", "cloud", "apps"):
        assert http("GET", f"{URL}/v1/admin/{path}", token=theirs.access)[0] == 403, path


def test_forged_and_foreign_tokens_are_refused(tmp_path):
    good = device(4, tmp_path / "g")
    head, body, signature = good.access.split(".")
    pad = lambda s: s + "=" * (-len(s) % 4)
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    claims = json.loads(base64.urlsafe_b64decode(pad(body)))
    other = json.loads(good._send("POST", "/v1/sso/token", {"app": "lyra"}, good.access, raw=True))["access_token"]
    for token in (f"{head}.{enc({**claims, 'exp': claims['exp'] + 9999})}.{signature}", f"{enc({'alg': 'none', 'typ': 'JWT'})}.{body}.", other, "x"):
        assert http("GET", f"{URL}/v1/me", token=token)[0] == 401
    assert http("GET", f"{URL}/v1/me", token=good.access)[0] == 200
    good._call("POST", "/v1/auth/logout")
    assert http("GET", f"{URL}/v1/me", token=good.access)[0] == 401


def totp(secret, at):
    mac = hmac.digest(base64.b32decode(secret + "=" * (-len(secret) % 8)), struct.pack(">Q", int(at) // 30), "sha1")
    return f"{(struct.unpack('>I', mac[mac[-1] & 15:][:4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def test_an_account_from_second_factor_to_deletion(tmp_path):
    """One made-up account through its whole life: export, second factor, recovery code, stolen session, deletion."""
    who, password = email(5), derive("password", 5)
    d = device(5, tmp_path / "life")
    d.put("diary", {"text": "made up"})
    d.sync()
    exported = d._call("GET", "/v1/me/export")
    assert exported["items"] and all(json.loads(base64.b64decode(i["body"])) for i in exported["items"])
    status = lambda method, path, body=None, token=None: http(method, f"{URL}/v1{path}", body, token)[0]
    login = lambda **second: json.loads(http("POST", f"{URL}/v1/auth/login", {"email": who, "password": password, "device_name": "live", **second})[2])

    secret = d._call("POST", "/v1/me/mfa/setup", {"password": password})["secret"]
    now = time.time()
    recovery = d._call("POST", "/v1/me/mfa/confirm", {"code": totp(secret, now)})["recovery_codes"]
    assert "access_token" not in login() and login()["second_factor_required"]
    assert "access_token" not in login(second_factor=totp(secret, now))      # a code that was already used
    session = login(second_factor=recovery[0])
    assert "access_token" in session and "access_token" not in login(second_factor=recovery[0])

    first = session["refresh_token"]
    renewed = json.loads(http("POST", f"{URL}/v1/auth/refresh", {"refresh_token": first})[2])
    assert status("GET", "/me", token=renewed["access_token"]) == 200        # the owner's device received the new one
    assert status("POST", "/auth/refresh", {"refresh_token": first}) == 401  # a thief replays the old one
    assert status("GET", "/me", token=renewed["access_token"]) == 401        # so the session ends for both

    token = login(second_factor=recovery[1])["access_token"]
    assert status("DELETE", "/me", {"password": "wrong-password-123"}, token) in (401, 403, 422) and status("GET", "/me", token=token) == 200
    assert status("DELETE", "/me", {"password": password}, token) == 204
    assert status("GET", "/me", token=token) == 401 and "access_token" not in login(second_factor=recovery[2])


def test_registration_and_documentation_are_closed():
    status, _, body = http("POST", f"{URL}/v1/auth/register", {"email": "someone@test.invalid", "password": "long-enough-password-1"})
    assert status == 503 and b"aren't open" in body
    assert {http("GET", f"{URL}/{p}")[0] for p in ("docs", "openapi.json", ".env", ".git/config")} == {404}


def test_encryption_on_the_way():
    status, headers, _ = http("GET", f"http://{HOST}/healthz")
    assert status == 308 and headers["Location"].startswith("https://")
    status, headers, _ = http("GET", f"{URL}/healthz")
    assert status == 200 and "max-age" in headers["Strict-Transport-Security"] and "Server" not in headers
    with socket.create_connection((HOST, 443), 10) as s, ssl.create_default_context().wrap_socket(s, server_hostname=HOST) as t:
        assert t.version() in ("TLSv1.3", "TLSv1.2")
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.minimum_version = old.maximum_version = ssl.TLSVersion.TLSv1_1
    with pytest.raises((ssl.SSLError, OSError)), socket.create_connection((HOST, 443), 10) as s:
        old.wrap_socket(s, server_hostname=HOST)


def test_only_the_web_ports_answer():
    is_open = {}

    def knock(port):
        with socket.socket() as s:
            s.settimeout(4)
            is_open[port] = s.connect_ex((HOST, port)) == 0
    threads = [threading.Thread(target=knock, args=(p,)) for p in (22, 80, 443, 2019, 2375, 2376, 3389, 5432, 6432, 8000, 8025, 8080, 8090, 9042)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert sorted(p for p, o in is_open.items() if o) == [80, 443]


def test_database_storage_and_secrets_refuse_strangers():
    try:
        address = socket.gethostbyname(os.environ["LIVE_DB"])
        with socket.socket() as s:
            s.settimeout(4)
            assert s.connect_ex((address, 5432)) != 0
    except socket.gaierror:
        pass                                                    # the name means nothing outside the private network
    for container in ("backups", "objects", "releases"):
        assert http("GET", f"{os.environ['LIVE_STORE']}/{container}?restype=container&comp=list")[0] in (401, 403, 404, 409)
    assert http("GET", f"{os.environ['LIVE_VAULT']}secrets/platform-env?api-version=7.4")[0] in (401, 403)


def test_zz_guessing_is_limited_by_real_address():
    """Last: it uses up this address's allowance for ten minutes. Inventing addresses in headers doesn't help."""
    codes = [http("POST", f"{URL}/v1/auth/verify", {"email": f"a{n}@test.invalid", "code": "00000000"},
                  **{"X-Client-Address": f"203.0.113.{n}", "X-Forwarded-For": f"203.0.113.{n}"})[0] for n in range(23)]
    assert codes[:20] == [400] * 20 and codes[-1] == 429
