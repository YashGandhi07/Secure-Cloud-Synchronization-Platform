// What the three functions share. No packages: only Deno and the project's own addresses.
const URL_ = Deno.env.get("SUPABASE_URL")!;
const first = (json?: string) => { try { return Object.values(JSON.parse(json ?? "{}"))[0] as string | undefined; } catch { return undefined; } };
const SECRET = first(Deno.env.get("SUPABASE_SECRET_KEYS")) ?? Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const PUBLIC = first(Deno.env.get("SUPABASE_PUBLISHABLE_KEYS")) ?? Deno.env.get("SUPABASE_ANON_KEY")!;
const bearer = (key: string): Record<string, string> => key.startsWith("sb_") ? { apikey: key } : { apikey: key, Authorization: `Bearer ${key}` };

export class Refused extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function send(path: string, method: string, headers: Record<string, string>, body?: BodyInit) {
  const r = await fetch(URL_ + path, { method, headers, body, signal: AbortSignal.timeout(25000) });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw new Refused(r.status, e.message ?? e.msg ?? "Refused.");
  }
  return r;
}
/** With all rights. Only for what this file's callers have already allowed. */
export const server = (path: string, method = "GET", body?: unknown) =>
  send(path, method, { ...bearer(SECRET), "Content-Type": "application/json" }, body === undefined ? undefined : JSON.stringify(body));
export const store = (path: string, data: Uint8Array) =>
  send(`/storage/v1/object/files/${path}`, "POST", { ...bearer(SECRET), "Content-Type": "application/octet-stream", "x-upsert": "true" }, data as BufferSource);
/** With the rights of the person who called. */
export const person = (token: string, path: string, method = "GET", body?: unknown) =>
  send(path, method, { apikey: PUBLIC, Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body === undefined ? undefined : JSON.stringify(body));
/** The answer of a database function; null when it has none. */
export async function call(name: string, args: unknown) {
  const text = await (await server(`/rest/v1/rpc/${name}`, "POST", args)).text();
  return text ? JSON.parse(text) : null;
}

export const hex = (b: ArrayBuffer) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
export const sha256 = async (data: BufferSource) => hex(await crypto.subtle.digest("SHA-256", data));
export function base64(data: Uint8Array): string {
  let s = "";
  for (let i = 0; i < data.length; i += 0x8000) s += String.fromCharCode(...data.subarray(i, i + 0x8000));
  return btoa(s);
}
export const bytes = (b64: string) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));

/** Who is calling, for counting attempts. Whoever calls can write X-Forwarded-For; the first header is set by Cloudflare, in front of every Supabase project. */
export const address = (req: Request) => req.headers.get("cf-connecting-ip") ?? req.headers.get("x-forwarded-for")?.split(",")[0].trim() ?? "";

export function token(req: Request): string {
  const [scheme, value] = (req.headers.get("Authorization") ?? "").split(" ");
  if (scheme.toLowerCase() !== "bearer" || !value) throw new Refused(401, "Sign in first.");
  return value;
}

/** Reads a body that may have at most `most` bytes, whatever the request claimed. */
export async function body(req: Request, most: number): Promise<Uint8Array<ArrayBuffer>> {
  const parts: Uint8Array[] = [];
  let size = 0;
  for await (const part of req.body ?? []) {
    size += part.length;
    if (size > most) throw new Refused(413, "Request too large.");
    parts.push(part);
  }
  const all = new Uint8Array(size);
  let at = 0;
  for (const part of parts) { all.set(part, at); at += part.length; }
  return all;
}
export async function json(req: Request, most = 1_000_000): Promise<Record<string, unknown>> {
  try {
    const value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(await body(req, most)));
    if (value && typeof value === "object" && !Array.isArray(value)) return value;
  } catch (e) { if (e instanceof Refused) throw e; }
  throw new Refused(422, "Send a JSON object.");
}

const HEADERS = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, content-type, apikey, x-client-info", "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE" };

type Handler = (req: Request, path: string[]) => Promise<{ route: string; answer: unknown; status?: number; headers?: Record<string, string | undefined> }>;

/** Runs a handler, turns errors into answers, and counts the call: route and status, never an address, account or path. */
export function serve(name: string, handler: Handler): void {
  Deno.serve(async (req) => {
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: HEADERS });
    const started = performance.now(), trace = crypto.randomUUID().replaceAll("-", "");
    let route = name, status = 200, error: string | null = null, response: Response;
    const headers: Record<string, string> = { ...HEADERS, "X-Trace-Id": trace };
    try {
      const path = new URL(req.url).pathname.split("/").filter(Boolean);
      let parts: string[];
      try { parts = path.slice(path.indexOf(name) + 1).map(decodeURIComponent); } catch { throw new Refused(400, "Unreadable address."); }
      const r = await handler(req, parts);
      route = `${name}/${r.route}`;
      status = r.status ?? 200;
      Object.assign(headers, r.headers ?? {});
      response = r.answer instanceof Uint8Array ? new Response(r.answer as BufferSource, { status, headers: { ...headers, "Content-Type": "application/octet-stream" } })
        : Response.json(r.answer, { status, headers });
    } catch (e) {
      status = e instanceof Refused ? e.status : 500;
      // Never the message of an unexpected error: it can quote the values involved.
      if (status >= 500) error = `${name}: ${e instanceof Error ? e.name : "error"} ${e instanceof Refused ? e.status : ""}`.trim();
      const message = status >= 500 ? "Something went wrong." : (e as Error).message;
      response = Response.json({ message, detail: message, trace_id: trace }, { status, headers });
    }
    // deno-lint-ignore no-explicit-any
    (globalThis as any).EdgeRuntime?.waitUntil(call("note", { route, status, ms: performance.now() - started, error, trace }).catch(() => {}));
    return response;
  });
}
