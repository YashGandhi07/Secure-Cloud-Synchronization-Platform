"""Sends this computer's CPU and memory readings from NORTHFLINT to the cloud.

NORTHFLINT itself isn't changed and stays loopback-only: this runs its read-only collector as a separate process and
makes outgoing requests only. The device id is dropped; the machine is known by the name you give it. Without a connection,
readings wait in a file with the time they were taken, up to the 24 hours the server accepts, and are sent later.

    PC_TOKEN=... python3 bridges/northflint.py --cloud https://... --name macbook [--every 30] [--once]"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

FIELDS = {"cpu_utilization": "cpu.percent", "cpu_logical_count": "cpu.logical_count", "memory_total": "memory.total_bytes",
          "memory_available": "memory.available_bytes", "memory_utilization": "memory.percent", "uptime": "uptime.seconds"}


def read(backend: Path) -> dict:
    python = next((p for p in (backend / ".venv/bin/python", backend / ".venv/Scripts/python.exe") if p.exists()), None)
    if not python:
        raise FileNotFoundError("NORTHFLINT's Python environment")
    out = subprocess.run([python, "-m", "aether_telemetry", "--json"], cwd=backend, capture_output=True, text=True, timeout=30, check=True).stdout
    snapshot = json.loads(out)
    if snapshot["schema"] != "aether.telemetry.v1":
        raise ValueError(f"unknown telemetry format {snapshot['schema']}")
    # A reading NORTHFLINT marked unavailable is left out, never sent as zero.
    return {"at": snapshot["collected_at"], "values": {name: snapshot[f]["value"] for f, name in FIELDS.items() if snapshot[f]["available"]}}


def post(cloud: str, token: str, reading: dict) -> None:
    request = urllib.request.Request(f"{cloud}/v1/ingest/metrics", json.dumps(reading).encode(), {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=15).close()


class Spool:
    """Readings not yet confirmed, oldest first, in a file that survives a restart. The server ignores one it already has."""

    def __init__(self, file: Path, keep: int) -> None:
        self.file, self.keep = file, keep
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.waiting = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def _save(self) -> None:
        partial = self.file.with_suffix(".partial")
        partial.write_text("".join(json.dumps(r) + "\n" for r in self.waiting))
        partial.replace(self.file)

    def add(self, reading: dict) -> None:
        self.waiting = [*self.waiting, reading][-self.keep:]
        self._save()

    def send(self, deliver: Callable[[dict], None]) -> int:
        sent = 0
        try:
            for reading in self.waiting:
                try:
                    deliver(reading)
                except urllib.error.HTTPError as e:
                    if e.code != 422:                      # too old by now, or implausible: sending it again wouldn't help
                        raise
                sent += 1
        finally:
            self.waiting = self.waiting[sent:]
            self._save()
        return sent


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cloud", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--backend", type=Path, default=Path.home() / "Documents/aether-x/backend")
    p.add_argument("--every", type=float, default=30)
    p.add_argument("--once", action="store_true")
    p.add_argument("--spool", type=Path, help="file for readings that wait (default: in ~/.personal-cloud)")
    a = p.parse_args()
    token = os.environ.get("PC_TOKEN")
    if not token:
        p.error("set PC_TOKEN to a credential with the 'metrics' scope")
    if not a.cloud.startswith(("https://", "http://127.0.0.1:")):
        p.error("the cloud address must use https")
    spool = Spool(a.spool or Path.home() / f".personal-cloud/northflint-{a.name}.jsonl", keep=int(86400 / a.every))
    while True:
        failed = False
        try:
            spool.add({"source": a.name, **read(a.backend)})
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:      # no reading: none is invented
            print(f"no reading: {type(e).__name__}", file=sys.stderr)
            failed = True
        try:
            sent = spool.send(lambda reading: post(a.cloud, token, reading))
            print(f"sent {sent}, waiting {len(spool.waiting)}", flush=True)
        except urllib.error.HTTPError as e:
            print(f"refused: HTTP {e.code}, waiting {len(spool.waiting)}", file=sys.stderr)
            if e.code in (401, 403):
                return 1
            failed = True
        except OSError as e:
            print(f"offline ({type(e).__name__}), waiting {len(spool.waiting)}", file=sys.stderr)
            failed = True
        if a.once:
            return int(failed)
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main())
