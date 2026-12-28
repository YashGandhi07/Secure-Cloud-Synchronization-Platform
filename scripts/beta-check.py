"""What strangers can reach, seen from outside, before anybody is invited: scripts/beta-check.py https://WEB-PAGE
Changes nothing: no account, no code. Uses the project in portal/cloud.json. Then confirm it in the portal under Beta."""
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
cloud = json.loads((ROOT / "portal/cloud.json").read_text())
failed = 0


def fetch(url, body=None, **headers):
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json", "User-Agent": "beta-check", **headers}), timeout=30) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read(), e.headers


def check(what, ok):
    global failed
    failed += not ok
    print("ok    " if ok else "FAILED", what, flush=True)


def main(page):
    at = lambda path, body=None, **h: fetch(cloud["url"] + path, body, apikey=cloud["key"], **h)
    settings = json.loads(at("/auth/v1/settings")[1])
    check("registration is closed", settings["disable_signup"] is True and not settings["external"].get("anonymous_users"))
    check("no other way to sign in than email", [k for k, on in settings["external"].items() if on] == ["email"])
    check("tables can't be reached", all(at(f"/rest/v1/{t}", **{"Accept-Profile": s})[0] in (401, 403, 404, 406) for t in ("codes", "feedback", "beta_members", "sync_items") for s in ("public", "cloud", "auth")))
    check("administration refuses strangers", all(at(f"/rest/v1/rpc/{f}", {"what": "state"})[0] in (401, 403, 404) for f in ("beta", "admin")))
    check("codes can't be checked directly", at("/rest/v1/rpc/code_check", {"code": "x", "kind": "join", "client": "x"})[0] in (401, 403, 404))
    check("a wrong invitation is refused", at("/functions/v1/account/join", {"code": "wrong", "email": "nobody@test.invalid", "password": "x" * 20, "notice": "beta-1", "adult": True})[0] in (400, 429))  # 429: tests/live has just used up the attempts
    status, up, _ = at("/functions/v1/api/v1/uptime")
    check("the project is up and healthy", status == 200 and all(json.loads(up).values()))

    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["node", ROOT / "examples/notes/serve.mjs", "build", folder], check=True, capture_output=True, env={**os.environ, "CLOUD_URL": cloud["url"], "CLOUD_KEY": cloud["key"]})
        served = {f.name: fetch(f"{page.rstrip('/')}/{ {'index.html': '', 'privacy.html': 'privacy'}.get(f.name, f.name)}") for f in Path(folder).iterdir() if f.name != "vercel.json"}
        check("the web page is this version, file by file", all(s == 200 and body == (Path(folder) / name).read_bytes() for name, (s, body, _) in served.items()))
    check("it is served encrypted, with its protection", page.startswith("https://") and all("default-src 'none'" in (h.get("Content-Security-Policy") or "") and h.get("Strict-Transport-Security") for _, _, h in served.values()))
    check("it holds no secret", not any(w in body for _, body, _ in served.values() for w in (b"sb_secret_", b"service_role", b"pca_")))
    print("\nall passed" if not failed else f"\n{failed} FAILED: don't invite anybody yet")
    return failed > 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else __doc__)
