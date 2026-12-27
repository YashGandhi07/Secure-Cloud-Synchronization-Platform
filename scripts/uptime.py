"""Asks from outside whether the server is well: scripts/uptime.py URL [--tries 3 | --due]

Exit 1 when it isn't. Standard library only, no account."""
import argparse
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request


def look(url: str) -> str:
    """Empty when all is well."""
    try:
        with urllib.request.urlopen(f"{url}/v1/uptime", timeout=20) as r:
            json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return "needs attention: " + ", ".join(k for k, v in json.load(e).items() if not v)
        except (ValueError, AttributeError):
            return f"HTTP {e.code}"
    except (OSError, ValueError) as e:
        return f"no answer ({type(getattr(e, 'reason', e)).__name__})"
    if url.startswith("https://"):
        host = url.removeprefix("https://").split("/")[0]
        with socket.create_connection((host, 443), 20) as s, ssl.create_default_context().wrap_socket(s, server_hostname=host) as t:
            days = (ssl.cert_time_to_seconds(t.getpeercert()["notAfter"]) - time.time()) / 86400
        if days < 10:
            return f"the certificate expires in {days:.0f} days and wasn't renewed"
    return ""


def due(url: str) -> bool:
    """Whether a backup should run now: someone asked, or the last tested one is over 11 hours old. In doubt, yes."""
    if os.environ.get("NOW") == "true":
        return True
    try:
        r = urllib.request.Request(f"{url}/v1/backup/state", headers={"Authorization": f"Bearer {os.environ['BACKUP_TOKEN']}"})
        with urllib.request.urlopen(r, timeout=20) as answer:
            state = json.load(answer)
        return bool(state["asked"]) or state["hours_since_last"] is None or state["hours_since_last"] > 11
    except (OSError, ValueError, KeyError):
        return True


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("url")
    p.add_argument("--tries", type=int, default=3, help="a minute apart, so one lost packet isn't an outage")
    p.add_argument("--due", action="store_true", help="print due=yes or due=no for the backup; needs BACKUP_TOKEN")
    a = p.parse_args()
    if a.due:
        print("due=" + ("yes" if due(a.url.rstrip("/")) else "no"))
        return 0
    for n in range(a.tries):
        if not (problem := look(a.url.rstrip("/"))):
            break
        if n < a.tries - 1:
            time.sleep(60)
    print(time.strftime("%Y-%m-%dT%H:%M:%S%z"), problem or "ok", flush=True)
    return bool(problem)


if __name__ == "__main__":
    sys.exit(main())
