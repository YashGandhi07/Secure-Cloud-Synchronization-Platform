"""Two real devices, one account: proves synchronisation between machines on different networks.

On your Mac, scripts/two-devices.sh makes a folder with everything and waits. Copy the folder to the other computer
(Mac, Windows or Linux, Python 3.10+, nothing to install) and run there:  python device-test.py

By hand, with an account of your own:  python device-test.py https://PROJECT.supabase.co PUBLISHABLE_KEY EMAIL one     (on the other: two)

They find each other through the server. Each edits the same item while offline, and prints PASS
or FAIL with measured times. The two device clocks aren't compared: the time is a round trip on one clock, halved."""
import getpass
import hashlib
import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients/python"))
from personal_cloud import Cloud


def wait(cloud, name, wanted, seconds=1800):
    end = time.monotonic() + seconds
    while not wanted(cloud.get(name)):
        if time.monotonic() > end:
            sys.exit(f"FAIL: '{name}' never arrived from the other device")
        cloud.sync(wait=20)
    return cloud.get(name)


def main(url: str, key: str, email: str, me: str, password: str | None = None) -> None:
    other = {"one": "two", "two": "one"}[me]
    folder = Path(tempfile.mkdtemp(prefix="cloud-device-test-"))
    cloud = Cloud(url, key, "northflint", folder)
    password = password or os.environ.pop("DEVICE_TEST_PASSWORD", None) or getpass.getpass("Password: ")
    if not cloud.sign_in(email, password, device=f"device test {me}"):
        sys.exit("Use an account without a second factor.")
    cloud.allow_sync("device-test")
    cloud.sync()
    if me == "one":                                              # a fresh run, whatever an earlier one left behind
        for name in cloud.names():
            cloud.delete(name)
        run = os.urandom(4).hex()
        cloud.put("run", run)
        cloud.sync()
        print("Waiting for the second device ...", flush=True)
    else:
        run = wait(cloud, "run", bool)
    print("this device:", platform.system(), platform.machine(), flush=True)
    cloud.put(f"hello {me}", {"run": run, "system": platform.system(), "host": hashlib.sha256(platform.node().encode()).hexdigest()[:8]})
    cloud.sync()
    peer = wait(cloud, f"hello {other}", lambda v: v and v["run"] == run)
    same = peer["host"] == hashlib.sha256(platform.node().encode()).hexdigest()[:8]
    print("other device:", peer["system"], "(WARNING: the same computer)" if same else "(a different computer)", flush=True)

    trips = []
    for n in range(10):
        if me == "one":
            started = time.monotonic()
            cloud.put("ping", {"run": run, "n": n})
            cloud.sync()
            wait(cloud, "pong", lambda v, n=n: v and v["run"] == run and v["n"] >= n)
            trips.append(time.monotonic() - started)
        else:
            wait(cloud, "ping", lambda v, n=n: v and v["run"] == run and v["n"] >= n)
            cloud.put("pong", {"run": run, "n": n})
            cloud.sync()

    if me == "one":
        cloud.put("shared", {"run": run, "title": "x"})
        cloud.sync()
    wait(cloud, "shared", lambda v: v and v["run"] == run)
    cloud.put(f"ready {me}", run)
    cloud.sync()
    wait(cloud, f"ready {other}", lambda v: v == run)
    cloud.put("shared", {**cloud.get("shared"), f"offline edit {me}": 1})      # neither has told the other: a true conflict
    data = os.urandom(3_000_000)
    (folder / "file").write_bytes(data)
    cloud.put_file(f"file {me}", folder / "file")
    cloud.put(f"sum {me}", {"run": run, "sha256": hashlib.sha256(data).hexdigest()})
    time.sleep(3)
    cloud.sync()
    both = wait(cloud, "shared", lambda v: "offline edit one" in v and "offline edit two" in v)
    digest = wait(cloud, f"sum {other}", lambda v: v and v["run"] == run)["sha256"]
    wait(cloud, f"file {other}", bool)
    cloud.get_file(f"file {other}", folder / "theirs")
    if hashlib.sha256((folder / "theirs").read_bytes()).hexdigest() != digest:
        sys.exit("FAIL: the other device's file is different")
    cloud.put(f"done {me}", run)
    cloud.sync()
    wait(cloud, f"done {other}", lambda v: v == run)
    if trips:
        one_way = sorted(t / 2 for t in trips)
        print(f"device to device: median {one_way[len(one_way) // 2]:.2f} s, worst {one_way[-1]:.2f} s of {len(one_way)}")
    print("both offline edits kept:", {k: v for k, v in both.items() if k != "run"})
    print("PASS" if not same else "PASS, but both ends ran on one computer")


if __name__ == "__main__":
    here = Path(__file__).resolve().parent / "account.json"
    if len(sys.argv) == 1 and here.exists():                     # the copied folder, on the other computer
        a = json.loads(here.read_text())
        main(a["url"], a["key"], a["email"], "two", a["password"])
    elif len(sys.argv) == 3 and sys.argv[2] in ("one", "two"):
        a = json.loads(Path(sys.argv[1]).read_text())
        main(a["url"], a["key"], a["email"], sys.argv[2], a["password"])
    elif len(sys.argv) == 5 and sys.argv[4] in ("one", "two"):
        main(*sys.argv[1:])
    else:
        sys.exit(__doc__)
