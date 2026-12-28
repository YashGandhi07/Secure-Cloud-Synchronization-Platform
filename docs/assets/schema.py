"""Writes diagrams/database.mmd from the local database: the tables of synchronisation, with their real columns and foreign keys."""
from pathlib import Path

import psycopg

SHOWN = ["users", "apps", "devices", "consents", "sync_heads", "sync_items", "sync_history", "blobs"]
with psycopg.connect("postgresql://postgres:postgres@127.0.0.1:54322/postgres") as c:
    links = c.execute("""select f.relname, t.relname, (select count(*) from pg_index i where i.indrelid = f.oid and i.indisprimary and i.indnatts = cardinality(k.conkey) and i.indkey::int2[] <@ k.conkey)
        from pg_constraint k join pg_class f on f.oid = conrelid join pg_class t on t.oid = confrelid where contype = 'f' and connamespace = 'cloud'::regnamespace order by 2, 1""").fetchall()
    columns = c.execute("""select r.relname, a.attname, format_type(a.atttypid, null), coalesce(a.attnum = any (i.indkey), false), exists (select 1 from pg_constraint k where k.conrelid = r.oid and contype = 'f' and a.attnum = any (k.conkey))
        from pg_class r join pg_attribute a on a.attrelid = r.oid and attnum > 0 and not attisdropped left join pg_index i on i.indrelid = r.oid and i.indisprimary
        where relnamespace = 'cloud'::regnamespace and relkind = 'r' order by r.relname, attnum""").fetchall()
lines = ["erDiagram", '  users["auth.users (Supabase)"] {', "    uuid id PK", "  }"]
for table in SHOWN[1:]:
    lines.append(f"  {table} {{")
    lines += [f"    {kind.replace('timestamp with time zone', 'timestamptz').replace('[]', '_array')} {name}{' ' + ', '.join(k for k, on in (('PK', key), ('FK', link)) if on) if key or link else ''}"
              for t, name, kind, key, link in columns if t == table]
    lines.append("  }")
lines += [f'  {to} ||--{"o|" if one else "o{"} {of} : ""' for of, to, one in links if of in SHOWN and to in SHOWN and not (to == "apps" and of in ("blobs", "sync_heads"))]
(Path(__file__).parent / "diagrams/database.mmd").write_text("\n".join(lines) + "\n")
