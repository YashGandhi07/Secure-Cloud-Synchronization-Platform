// One device, driven by lines of JSON: {"do": "put", "name": ..., "value": ...}. See tests/supabase/test_languages.py.
import { readFileSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { createInterface } from "node:readline";
import { Cloud, CloudError, type Json, merge, Offline } from "./personal-cloud.ts";
import { NodeStore } from "./node-store.ts";

const [url, key, folder] = process.argv.slice(2);
const cloud = await Cloud.open(url, key, "northflint", new NodeStore(join(folder, "sync.db")));
// deno-lint-ignore no-explicit-any
const actions: Record<string, (q: any) => unknown> = {
  sign_in: (q) => cloud.signIn(q.email, q.password, q.code ?? ""),
  allow: () => cloud.allowSync("test"),
  sign_out: () => cloud.signOut(),
  stop_sync: () => cloud.stopSync(),
  put: (q) => cloud.put(q.name, q.value),
  delete: (q) => cloud.delete(q.name),
  get: (q) => cloud.get(q.name),
  names: () => cloud.names(),
  pending: () => cloud.pending(),
  sync: () => cloud.sync(),
  put_file: (q) => cloud.putFile(q.name, basename(q.path), new Uint8Array(readFileSync(q.path))),
  get_file: async (q) => writeFileSync(q.path, await cloud.getFile(q.name)),
  start: () => cloud.start(),
  stop: () => cloud.stop(),
  merge: (q: { base: Json; mine: Json; theirs: Json }) => merge(q.base, q.mine, q.theirs),
};
for await (const line of createInterface({ input: process.stdin })) {
  const q = JSON.parse(line);
  let answer: unknown;
  try { answer = { ok: await actions[q.do](q) ?? null }; } catch (e) {
    if (!(e instanceof CloudError)) throw e;
    answer = { error: e.message, status: e.status, offline: e instanceof Offline };
  }
  process.stdout.write(JSON.stringify(answer) + "\n");
}
process.exit(0);
