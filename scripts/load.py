"""Many devices at once, and nothing acknowledged may be lost: load.py [--local] --devices 100 --people 10 --seconds 40

Uses throwaway accounts, removed at the end. Each device writes, then reads, then pauses. The live project's Free plan allows 5 GB of
traffic a month, and the server 300 requests a minute per person: keep live runs short; look for the limits of the design locally."""
import argparse
import base64
import http.client
import json
import statistics
import sys
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests/live"))
from people import Person, Project, people


class Line:
    """One device's connection, kept open like a real client's."""

    def __init__(self, project: Project, person: Person) -> None:
        u = urlsplit(project.url)
        self.make = lambda: (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=30)
        self.key, self.person, self.conn = project.key, person, None

    def rpc(self, name: str, **args: object) -> tuple[int | str, dict | None, float]:
        started = time.perf_counter()
        try:
            self.conn = self.conn or self.make()
            self.conn.request("POST", f"/rest/v1/rpc/{name}", json.dumps(args),
                              {"apikey": self.key, "Authorization": f"Bearer {self.person.token}", "Content-Type": "application/json"})
            r = self.conn.getresponse()
            body = r.read()
            return r.status, json.loads(body) if r.status == 200 else None, (time.perf_counter() - started) * 1000
        except (OSError, http.client.HTTPException) as e:
            print("no answer:", name, type(e).__name__, time.strftime("%H:%M:%SZ", time.gmtime()), f"after {time.perf_counter() - started:.1f} s", flush=True)
            if self.conn:
                self.conn.close()
            self.conn = None
            return type(e).__name__, None, 0


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--local", action="store_true")
    p.add_argument("--devices", type=int, default=100)
    p.add_argument("--people", type=int, default=10)
    p.add_argument("--seconds", type=float, default=40)
    p.add_argument("--pause", type=float, default=5.0)
    p.add_argument("--renew", type=float, default=600, help="seconds between sign-ins; a token lasts 15 minutes")
    a = p.parse_args()
    if 120 / a.pause * a.devices / a.people > 290:
        p.error("that is more than the 300 requests a minute the server allows each person: more people or a longer pause")
    project, times, answers, guard = Project(a.local), {"sync_push": [], "sync_pull": []}, Counter(), threading.Lock()
    with people(project, a.people) as who:
        for x in who:
            x.sign_in()
            x.rpc("consent_give", app="northflint", policy_version="load")
        kept: list[dict] = [{} for _ in range(a.devices)]
        begin = time.monotonic() + 1

        def device(n: int) -> None:
            line, mine, cursor, i = Line(project, who[n % a.people]), kept[n], 0, 0

            def call(name: str, **args: object) -> dict | None:
                status, r, ms = line.rpc(name, app="northflint", **args)
                with guard:
                    answers[f"{name} {status}"] += 1
                    if status == 200:
                        times[name].append(ms)
                return r
            time.sleep(max(0, begin - time.monotonic()) + a.pause * n / a.devices)
            while time.monotonic() < begin + a.seconds:
                item, i = str(uuid.UUID(int=(n << 64) + i % 10 + 1)), i + 1
                body = base64.b64encode(json.dumps({"name": item, "value": [n, i, "x" * 300]}).encode()).decode()
                r = call("sync_push", changes=[{"id": item, "kind": "load", "base_version": mine.get(item, (0,))[0], "body": body, "blobs": []}]) or {}
                for x in r.get("applied", []):
                    mine[item] = (x["version"], body)
                for x in r.get("conflicts", []):                  # an answer got lost, so this device didn't know the change had arrived
                    mine[item] = (x["version"], x["body"])
                time.sleep(a.pause / 2)
                if r := call("sync_pull", since=cursor):
                    cursor = r["cursor"]
                time.sleep(a.pause / 2)
        threads = [threading.Thread(target=device, args=(n,)) for n in range(a.devices)]
        [t.start() for t in threads]
        while time.monotonic() < begin + a.seconds:
            time.sleep(min(a.renew, max(0, begin + a.seconds - time.monotonic())))
            for x in who:
                x.sign_in()
        [t.join() for t in threads]

        lost = 0
        for k, x in enumerate(who):
            there, cursor = {}, 0
            while True:
                r = x.rpc("sync_pull", app="northflint", since=cursor)[1]
                there |= {c["id"]: (c["version"], c["body"]) for c in r["changes"]}
                cursor = r["cursor"]
                if not r["more"]:
                    break
            for n in range(k, a.devices, a.people):
                lost += sum(there.get(i) != v and there.get(i, (0,))[0] <= v[0] for i, v in kept[n].items())
    print(f"{a.devices} devices of {a.people} people, {a.seconds:.0f} s, {'local' if a.local else 'live'}")
    for name, t in times.items():
        q = statistics.quantiles(t, n=100, method="inclusive")
        print(f"{name}: {len(t) / a.seconds:.0f}/s, median {q[49]:.0f} ms, 95% {q[94]:.0f} ms, 99% {q[98]:.0f} ms, worst {max(t):.0f} ms")
    print("answers:", dict(answers), "\nacknowledged changes lost:", lost)
    sys.exit(bool(lost) or any(not k.endswith(" 200") for k in answers))


if __name__ == "__main__":
    main()
