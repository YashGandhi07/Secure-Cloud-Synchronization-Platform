"""Sends this computer's CPU and memory readings from NORTHFLINT to the cloud.

NORTHFLINT itself isn't changed and stays loopback-only: this runs its read-only collector as a separate process and
makes outgoing requests only. The device id is dropped; the machine is known by the name you give it.

    PC_TOKEN=... python3 bridges/northflint.py --cloud https://... --name macbook [--every 30] [--once]"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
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


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cloud", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--backend", type=Path, default=Path.home() / "Documents/aether-x/backend")
    p.add_argument("--every", type=float, default=30)
    p.add_argument("--once", action="store_true")
    a = p.parse_args()
    token = os.environ.get("PC_TOKEN")
    if not token:
        p.error("set PC_TOKEN to a credential with the 'metrics' scope")
    if not a.cloud.startswith(("https://", "http://127.0.0.1:")):
        p.error("the cloud address must use https")
    while True:
        try:
            body = json.dumps({"source": a.name, **read(a.backend)}).encode()
            with urllib.request.urlopen(urllib.request.Request(f"{a.cloud}/v1/ingest/metrics", body, {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}), timeout=15) as r:
                print(json.load(r), flush=True)
        except urllib.error.HTTPError as e:
            print(f"refused: HTTP {e.code}", file=sys.stderr)
            if e.code in (401, 403) or a.once:
                return 1
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:      # offline: this reading is skipped, not invented later
            print(f"not sent: {type(e).__name__}", file=sys.stderr)
            if a.once:
                return 1
        if a.once:
            return 0
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main())
