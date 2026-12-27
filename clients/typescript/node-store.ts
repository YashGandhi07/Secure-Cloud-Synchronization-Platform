// Keeps a device's data in one SQLite file. Node 24 (or 22.5+ with its experimental SQLite).
import { DatabaseSync } from "node:sqlite";
import type { Store } from "./personal-cloud.ts";

export class NodeStore implements Store {
  private readonly db: DatabaseSync;
  constructor(file: string) {
    this.db = new DatabaseSync(file);
    this.db.exec("pragma journal_mode = wal; pragma synchronous = full; create table if not exists data (key text primary key, value)");
  }
  read() {
    const rows = this.db.prepare("select key, value from data where key not like 'piece:%'").all() as { key: string; value: string }[];
    return Promise.resolve(new Map<string, unknown>(rows.map((r) => [r.key, JSON.parse(r.value)])));
  }
  piece(hash: string) {
    return Promise.resolve((this.db.prepare("select value from data where key = ?").get(`piece:${hash}`) as { value: Uint8Array } | undefined)?.value);
  }
  write(entries: [string, unknown][]) {
    this.db.exec("begin immediate");
    try {
      for (const [k, v] of entries) {
        if (v === undefined) this.db.prepare("delete from data where key = ?").run(k);
        else this.db.prepare("insert into data values (?, ?) on conflict (key) do update set value = excluded.value").run(k, v instanceof Uint8Array ? v : JSON.stringify(v));
      }
      this.db.exec("commit");
    } catch (e) {
      this.db.exec("rollback");
      throw e;
    }
    return Promise.resolve();
  }
}
