"""How the database answers the queries behind sync when it is as full as the Free plan allows: query-plans.py  (local stack only)

Fills a throwaway account set with items inside one transaction, runs EXPLAIN ANALYZE, compares with the index left out, and rolls back."""
import re
import sys
import time

import psycopg

DB = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
PEOPLE, ITEMS = 200, 2000                                      # 400,000 items of 300 bytes: about a third of the 500 MB
PERSON = "(select id from auth.users where email = 'plan100@plans.invalid')"
QUERIES = {
    "pull, nothing new": f"select * from cloud.sync_items s where s.user_id = {PERSON} and s.app = 'northflint' and s.seq > {ITEMS} order by s.seq limit 200",
    "pull, the last 20 changes": f"select * from cloud.sync_items s where s.user_id = {PERSON} and s.app = 'northflint' and s.seq > {ITEMS - 20} order by s.seq limit 200",
    "push, look up one item": f"select * from cloud.sync_items i where i.user_id = {PERSON} and i.app = 'northflint' and i.id = (select id from cloud.sync_items where seq = 7 and user_id = {PERSON} and app = 'northflint')",
    "push, count a person's items": f"select count(*) from cloud.sync_items i where i.user_id = {PERSON} and i.app = 'northflint' and not i.deleted",
}


def measure(conn, query: str) -> tuple[float, str]:
    times = []
    for _ in range(7):
        plan = "\n".join(r[0] for r in conn.execute("explain (analyze, buffers) " + query))
        times.append(float(re.search(r"Execution Time: ([\d.]+)", plan).group(1)))
    return sorted(times)[3], ", ".join(dict.fromkeys(re.findall(r"(?:Index Only|Index|Bitmap Heap|Seq|Parallel Seq) Scan(?: using \S+)? on sync_items", plan)))


def main() -> None:
    with psycopg.connect(DB) as conn:
        started = time.monotonic()
        conn.execute("insert into auth.users (id, email, aud, role) select gen_random_uuid(), 'plan' || n || '@plans.invalid', 'authenticated', 'authenticated' from generate_series(1, %s) n", (PEOPLE,))
        conn.execute("""insert into cloud.sync_items (user_id, app, id, kind, body, version, seq)
            select u.id, 'northflint', gen_random_uuid(), 'setting', convert_to('{"name": "x", "value": "' || repeat(md5(n::text), 8) || '"}', 'UTF8'), 1, n
            from generate_series(1, %s) n, auth.users u where u.email like 'plan%%@plans.invalid'""", (ITEMS,))
        conn.execute("analyze cloud.sync_items")
        size = conn.execute("select pg_size_pretty(pg_total_relation_size('cloud.sync_items'))").fetchone()[0]
        print(f"{PEOPLE * ITEMS:,} items, {size}, filled in {time.monotonic() - started:.0f} s\n")
        with_index = {name: measure(conn, q) for name, q in QUERIES.items()}
        conn.execute("drop index cloud.sync_items_user_id_app_seq_idx")
        print("| Query | Time | How | Without the index on (user_id, app, seq) |\n|---|---|---|---|")
        for name, q in QUERIES.items():
            ms, how = with_index[name]
            print(f"| {name} | {ms:.2f} ms | {how} | {measure(conn, q)[0]:.2f} ms |")
        conn.rollback()


if __name__ == "__main__":
    sys.exit(main())
