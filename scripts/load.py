"""Load test of synchronisation, which also checks that nothing acknowledged was lost.

    load.py URL TOKENS_FILE --writers 40 --idle 100 --seconds 40

TOKENS_FILE has one access token per line, for accounts that already agreed to sync. Use only against your own server."""
import argparse
import asyncio
import base64
import json
import secrets
import statistics
import time
import uuid
from collections import Counter

import httpx


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("tokens")
    p.add_argument("--writers", type=int, default=40)
    p.add_argument("--idle", type=int, default=100)
    p.add_argument("--seconds", type=float, default=40)
    p.add_argument("--pause", type=float, default=0.5, help="between one device's requests; the server allows 300 a minute per person")
    a = p.parse_args()
    tokens = open(a.tokens).read().split()
    if len(tokens) <= a.writers:
        p.error("one token per writer, and at least one for idle devices")
    times, results, acked, end = {"push": [], "pull": []}, Counter(), {}, time.monotonic() + a.seconds
    async with httpx.AsyncClient(base_url=a.url, timeout=40, limits=httpx.Limits(max_connections=None)) as http:
        async def call(kind, method, path, token, **kw):
            started, trace = time.perf_counter(), secrets.token_hex(16)
            try:
                r = await http.request(method, path, headers={"Authorization": f"Bearer {token}", "traceparent": f"00-{trace}-{trace[:16]}-01"}, **kw)
            except httpx.HTTPError as e:
                results[f"{kind} {type(e).__name__}"] += 1
                print("no answer:", kind, type(e).__name__, trace, time.strftime("%H:%M:%SZ", time.gmtime()))      # look the trace up in the server's log
                return None
            if kind in times:
                times[kind].append((time.perf_counter() - started) * 1000)
            results[f"{kind} {r.status_code}"] += 1
            return r.json() if r.status_code == 200 else None

        async def writer(n):
            token, mine, cursor, i = tokens[n], {}, 0, 0
            await asyncio.sleep(a.pause * n / a.writers)
            while time.monotonic() < end:
                item, i = str(uuid.UUID(int=(n << 64) + i % 50)), i + 1
                body = base64.b64encode(json.dumps({"n": n, "i": i, "pad": "x" * 500}).encode()).decode()
                r = await call("push", "POST", "/v1/sync/northflint", token, json={"changes": [{"id": item, "kind": "load", "base_version": mine.get(item, (0,))[0], "body": body}]})
                for x in (r or {}).get("applied", []):
                    mine[item] = (x["version"], body)
                for x in (r or {}).get("conflicts", []):
                    mine[item] = (x["version"], x["body"])
                await asyncio.sleep(a.pause / 2)
                r = await call("pull", "GET", f"/v1/sync/northflint?since={cursor}", token)
                cursor = r["cursor"] if r else cursor
                await asyncio.sleep(a.pause / 2)
            acked[n] = mine

        async def idle(n):
            token = tokens[a.writers + n % (len(tokens) - a.writers)]
            await asyncio.sleep(n / max(1, a.idle))
            while time.monotonic() < end:
                await call("wait", "GET", f"/v1/sync/northflint?since=0&wait={max(1, min(15, int(end - time.monotonic())))}", token)
        await asyncio.gather(*map(writer, range(a.writers)), *map(idle, range(a.idle)))

        lost = 0
        for n, mine in acked.items():
            server, cursor = {}, 0
            while r := await call("check", "GET", f"/v1/sync/northflint?since={cursor}", tokens[n]):
                server |= {c["id"]: (c["version"], c["body"]) for c in r["changes"]}
                cursor = r["cursor"]
                if not r["more"]:
                    break
            lost += sum(server.get(i) != v and server.get(i, (0,))[0] <= v[0] for i, v in mine.items())
    print(f"{a.writers} devices writing, {a.idle} waiting, {a.seconds:.0f} s")
    for kind, t in times.items():
        q = statistics.quantiles(t, n=100)
        print(f"{kind}: {len(t) / a.seconds:.0f}/s, median {q[49]:.0f} ms, 95% {q[94]:.0f} ms, 99% {q[98]:.0f} ms, worst {max(t):.0f} ms")
    print("answers:", dict(sorted(results.items())), "\nacknowledged changes lost:", lost)
    raise SystemExit(bool(lost) or any(k.split()[1][0] == "5" or not k.split()[1].isdigit() for k in results))


asyncio.run(main())
