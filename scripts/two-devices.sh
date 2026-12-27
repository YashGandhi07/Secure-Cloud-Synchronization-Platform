#!/usr/bin/env bash
# Tests synchronisation between this Mac and another computer of yours, with a throwaway account on the live project.
# It makes the folder ~/Desktop/device-test: copy that to the other computer and run there:  python device-test.py
# With --github, a GitHub runner is the other computer: another machine, another network, another operating system.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
kit=$HOME/Desktop/device-test
[ ! -e "$kit" ] || { echo "$kit exists already; remove it first" >&2; exit 1; }
trap 'rm -rf "$kit"' EXIT
mkdir "$kit"; cp scripts/device-test.py clients/python/personal_cloud.py "$kit/"
.venv/bin/python - "$kit" "$@" <<'P'
import json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, "tests/live")
from people import Project, people
kit, local = Path(sys.argv[1]), "--local" in sys.argv
project = Project(local)
with people(project, 1) as (p,):
    (kit / "account.json").write_text(json.dumps({"url": project.url, "key": project.key, "email": p.email, "password": p.password}))
    if "--github" in sys.argv:                                   # the throwaway account travels as an encrypted secret and is deleted with it
        subprocess.run(["gh", "secret", "set", "DEVICE_TEST"], input=(kit / "account.json").read_text(), text=True, check=True, stdout=subprocess.DEVNULL)
        try:
            subprocess.run(["gh", "workflow", "run", "devices.yml", "--ref", os.environ.get("REF", "main")], check=True)
            code = subprocess.run([sys.executable, str(kit / "device-test.py"), str(kit / "account.json"), "one"]).returncode
        finally:
            subprocess.run(["gh", "secret", "delete", "DEVICE_TEST"], check=True)
        sys.exit(code)
    print(f"Copy the folder {kit} to the other computer (Windows, Linux or Mac with Python 3.10 or newer), then run there:\n    python device-test.py\n"
          "For a stronger test, put that computer on another network, such as a phone's hotspot. Waiting up to 30 minutes.", flush=True)
    sys.exit(subprocess.run([sys.executable, str(kit / "device-test.py"), str(kit / "account.json"), "one"]).returncode)
P
