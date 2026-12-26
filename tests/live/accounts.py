"""Runs in the server's worker container: makes or removes synthetic accounts. SEED decides their secrets, so none are printed.
Registration stays closed; addresses end in .invalid, which can never receive email."""
import hashlib
import os
import sys

import psycopg

from app import security as sec

seed = os.environ["SEED"]
derive = lambda what, n: hashlib.sha256(f"{seed}:{what}:{n}".encode()).hexdigest()
with psycopg.connect(os.environ["PLATFORM_OWNER_URL"]) as c:
    if sys.argv[1] == "make":
        for n in range(int(sys.argv[2])):
            hashed = sec.hash_password(derive("password", n)) if n < 6 else "none"
            u = c.execute("insert into users (email, email_verified_at, password_hash, display_name) values (%s, now(), %s, 'Synthetic') returning id",
                          (f"synthetic-{derive('name', n)[:12]}@test.invalid", hashed)).fetchone()[0]
            c.execute("insert into sessions (user_id, device_name, refresh_hash, expires_at) values (%s, 'synthetic', %s, now() + interval '3 hours')", (u, sec.token_hash(derive("refresh", n))))
            c.execute("insert into consents (user_id, app, policy_version) values (%s, 'northflint', 'synthetic')", (u,))
        print("made", n + 1)
    else:
        print("removed", c.execute("delete from users where email like 'synthetic-%@test.invalid'").rowcount, "of", c.execute("select count(*) from users").fetchone()[0], "left")
