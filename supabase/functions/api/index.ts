// For machines and programs with a credential from the portal, and for watchers without one. Paths are docs/API.md.
import { base64, body, bytes, call, json, Refused, serve, server, sha256, store, token } from "../_shared/server.ts";

const MACHINE: Record<string, string> = { metrics: "metrics", errors: "errors", integrity: "integrity", deployments: "deployments" };
const ID = /^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

async function machine(req: Request, scope: string): Promise<string> {
  const app = await call("machine", { secret_hash: await sha256(new TextEncoder().encode(token(req))), scope, client: req.headers.get("x-forwarded-for")?.split(",")[0].trim() ?? "" });
  if (!app) throw new Refused(401, "Unknown credential, or not allowed to do this.");
  return app;
}
const object = async (path: string) => {
  const r = await server(`/storage/v1/object/files/${path}`).catch((e) => { if (e instanceof Refused && [400, 404].includes(e.status)) return null; throw e; });
  return r && new Uint8Array(await r.arrayBuffer());
};
const missing = () => new Refused(404, "Not there (yet).");

serve("api", async (req, path) => {
  const [version, area, a, b, c] = path, what = `${req.method} ${area}`;
  if (path.length === 1 && version === "healthz") return { route: "healthz", answer: { status: "ok", ...(await call("uptime", {})) } };
  if (version !== "v1") throw new Refused(404, "Nothing here.");

  if (what === "GET uptime") {
    const r = await call("uptime", {});
    return { route: "uptime", answer: r, status: Object.values(r).every(Boolean) ? 200 : 503 };
  }
  if (what === "GET apps" && b === "config") {
    const q = new URL(req.url).searchParams;
    return { route: "config", answer: await call("app_config", { app: a, version: q.get("version") ?? "", install: q.get("install") ?? "" }) };
  }
  if (what === "POST ingest" && MACHINE[a]) {
    const app = await machine(req, MACHINE[a]);
    return { route: `ingest/${a}`, answer: await call("ingest", { app, what: a, body: await json(req, a === "integrity" ? 1_000_000 : 20_000) }), status: 202 };
  }

  if (area === "verify") {
    const app = await machine(req, "verify");
    if (req.method === "POST" && a === "canaries" && !b) {
      const data = await body(req, 65536);
      if (!data.length) throw new Refused(422, "Between 1 byte and 64 KB.");
      const { path: name, ...canary } = await call("canary_new", { app, body: base64(data) });
      await store(name, data);
      return { route: "verify/new", answer: canary, status: 201 };
    }
    if (req.method === "GET" && a === "canaries" && ID.test(b ?? "") && ["database", "objects", "restored"].includes(c)) {
      const r = await call("canary_read", { app, canary: b, place: c });
      const data = r?.path ? await object(r.path) : r?.body !== undefined && r !== null ? bytes(r.body) : null;
      if (!data) throw missing();
      return { route: `verify/${c}`, answer: data, headers: r.drill ? { "X-Drill": String(r.drill), "X-Drill-At": r.at } : {} };
    }
    if (req.method === "POST" && a === "drill") return { route: "verify/drill", answer: await call("drill_ask", { app }), status: 202 };
  }

  if (area === "backup") {
    await machine(req, "backup");
    if (req.method === "GET" && a === "state") return { route: "backup/state", answer: await call("backup_state", {}) };
    if (req.method === "GET" && a === "object" && /^[0-9a-z-]+$/i.test(b ?? "") && ID.test(c ?? "")) {
      const data = await object(`${b}/${c}`);
      if (!data) throw missing();
      return { route: "backup/object", answer: data };
    }
    if (req.method === "POST" && a === "done") return { route: "backup/done", answer: await call("backup_done", { body: await json(req, 6_000_000) }) };
  }

  // The database asks for this every minute while something waits to be deleted: only the Storage API can remove contents.
  if (what === "POST collect") {
    await machine(req, "collect");
    const waiting: string[] = await call("deletions", {});
    if (waiting.length) {
      await server("/storage/v1/object/files", "DELETE", { prefixes: waiting });
      await call("deletions", { done: waiting });
    }
    return { route: "collect", answer: { deleted: waiting.length } };
  }
  throw new Refused(404, "Nothing here.");
});
