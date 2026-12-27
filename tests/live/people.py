"""Throwaway accounts on the linked live project (or the local stack), always removed again. Never printed: keys, passwords, addresses."""
import json
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "clients/python"), str(ROOT / "tests")]


def cli(*args: str) -> dict:
    out = subprocess.run([ROOT / "scripts/supabase.sh", *args], capture_output=True, text=True, check=True, cwd=ROOT).stdout
    return json.loads(out[out.index("{"):])


class Project:
    def __init__(self, local: bool = False) -> None:
        if local:
            s = cli("status", "-o", "json")
            self.url, self.key, self.secret = s["API_URL"], s.get("PUBLISHABLE_KEY") or s["ANON_KEY"], s.get("SECRET_KEY") or s["SERVICE_ROLE_KEY"]
        else:
            ref = (ROOT / "supabase/.temp/project-ref").read_text().strip()
            keys = cli("projects", "api-keys", "--project-ref", ref, "--reveal", "--output-format", "json")["keys"]
            self.url = f"https://{ref}.supabase.co"
            self.key, self.secret = (next(k["api_key"] for k in keys if k["type"] == t) for t in ("publishable", "secret"))

    def http(self, method: str, path: str, body: object = None, token: str | None = None, key: str | None = None, **headers: str):
        """(status, parsed answer)"""
        h = {"apikey": key or self.key, "Content-Type": "application/json", **headers}
        if token:
            h["Authorization"] = f"Bearer {token}"
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data, h, method=method), timeout=40) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                status, raw = e.code, e.read()
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw

    def server(self, method: str, path: str, body: object = None):
        return self.http(method, path, body, key=self.secret, token=None if self.secret.startswith("sb_") else self.secret)


class Person:
    def __init__(self, project: Project) -> None:
        self.project, self.email, self.password = project, f"synthetic-{secrets.token_hex(6)}@test.invalid", secrets.token_urlsafe(24)
        status, r = project.server("POST", "/auth/v1/admin/users", {"email": self.email, "password": self.password, "email_confirm": True})
        assert status == 200, status
        self.id, self.token = r["id"], None

    def sign_in(self) -> None:
        status, r = self.project.http("POST", "/auth/v1/token?grant_type=password", {"email": self.email, "password": self.password})
        assert status == 200, f"sign-in: {status}"
        self.token = r["access_token"]

    def rpc(self, name: str, /, **args: object):
        return self.project.http("POST", f"/rest/v1/rpc/{name}", args, token=self.token)

    def remove(self) -> None:
        self.project.server("DELETE", f"/auth/v1/admin/users/{self.id}")


@contextmanager
def people(project: Project, n: int):
    made = []
    try:
        for _ in range(n):
            made.append(Person(project))
        yield made
    finally:
        for p in made:
            p.remove()
        left = sum(project.server("GET", f"/auth/v1/admin/users/{p.id}")[0] == 200 for p in made)
        print(f"{len(made)} throwaway accounts removed" if not left else f"{left} THROWAWAY ACCOUNTS LEFT")
