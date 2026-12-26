"""A device writes without pause while the server is crashed three ways. Then a second device must hold everything.

    crash.py URL SEED_FILE        run from the project folder; needs scripts/vm.sh"""
import hashlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "clients/python"))
from personal_cloud import Cloud, CloudError  # noqa: E402

url, seed = sys.argv[1], Path(sys.argv[2]).read_text().strip()
derive = lambda what: hashlib.sha256(f"{seed}:{what}:0".encode()).hexdigest()
folder = Path(tempfile.mkdtemp())
sick = "dc ps -q {} | xargs docker inspect -f '{{{{.State.Pid}}}}' | xargs kill -9"
CRASHES = {"PostgreSQL killed": sick.format("db"), "every container killed": sick.format(""),
           "machine reset without shutdown": "systemd-run --on-active=4 /bin/sh -c 'echo 1 > /proc/sys/kernel/sysrq; echo b > /proc/sysrq-trigger' 2>&1 | tail -1"}


def device(name):
    c = Cloud(url, "northflint", folder / name)
    c.sign_in(f"synthetic-{derive('name')[:12]}@test.invalid", derive("password"))
    c.allow_sync("synthetic")
    return c


def healthy():
    try:
        with urllib.request.urlopen(f"{url}/healthz", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


a, n, confirmed, failures, stop = device("a"), 0, 0, 0, threading.Event()


def write():
    global n, confirmed, failures
    while not stop.is_set():
        n += 1
        a.put(f"item{n % 200}", n)
        try:
            a.sync()
            confirmed = n
        except CloudError:
            failures += 1
            time.sleep(0.3)


writer = threading.Thread(target=write)
writer.start()
for name, command in CRASHES.items():
    time.sleep(3)
    before, down = confirmed, []
    watch = threading.Event()

    def look():
        while not watch.is_set():
            if not healthy():
                down.append(time.monotonic())
            time.sleep(0.25)
    t = threading.Thread(target=look)
    t.start()
    subprocess.run([ROOT / "scripts/vm.sh"], input=command, text=True, capture_output=True)
    deadline = time.monotonic() + 240
    time.sleep(12)
    while time.monotonic() < deadline and not (healthy() and confirmed > before and (not down or time.monotonic() - down[-1] > 6)):
        time.sleep(0.5)
    watch.set()
    t.join()
    print(f"{name}: unavailable for {down[-1] - down[0]:.0f} s, writing again: {healthy()}" if down else f"{name}: NO OUTAGE SEEN", flush=True)
stop.set()
writer.join()
a.sync()
b = device("b")
b.sync()
same = all(a.get(k) == b.get(k) for k in a.names()) and a.names() == b.names()
print(f"{n} changes written, {failures} attempts failed and were retried, {a.pending()} unsent, second device identical: {same}")
sys.exit(not same or a.pending() > 0)
