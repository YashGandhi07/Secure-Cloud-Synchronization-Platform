"""An account in the local Supabase, to try things with: scripts/dev.sh account NAME [admin]. The password is made up and shown once."""
import json
import secrets
import subprocess
import sys
import urllib.request
from pathlib import Path

import psycopg

if len(sys.argv) not in (2, 3) or not sys.argv[1].isalnum() or sys.argv[2:] not in ([], ["admin"]):
    sys.exit(__doc__)
s = json.loads(subprocess.run([Path(__file__).with_name("supabase.sh"), "status", "-o", "json"], capture_output=True, text=True, check=True).stdout)
if not s["API_URL"].startswith("http://127.0.0.1:"):
    sys.exit("only for the local Supabase")
email, password = f"{sys.argv[1].lower()}@example.org", secrets.token_urlsafe(12)
key = s["SERVICE_ROLE_KEY"]
r = urllib.request.Request(s["API_URL"] + "/auth/v1/admin/users", json.dumps({"email": email, "password": password, "email_confirm": True}).encode(),
                           {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
try:
    person = json.load(urllib.request.urlopen(r, timeout=20))["id"]
except urllib.error.HTTPError as e:
    sys.exit(json.load(e).get("msg", "refused"))
if sys.argv[2:]:
    with psycopg.connect(s["DB_URL"]) as c:
        c.execute("insert into cloud.admins (user_id) values (%s)", (person,))
print(email, password, "(administrator)" if sys.argv[2:] else "")
