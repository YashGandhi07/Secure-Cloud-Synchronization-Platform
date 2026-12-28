// Offline-first synchronisation for browsers, Node 22+ and Deno. No packages.
//
//   const cloud = await Cloud.open("https://PROJECT.supabase.co", "sb_publishable_...", "northflint", new BrowserStore("myapp"));
//   await cloud.signIn(email, password); await cloud.allowSync("2026-12");   // the person's explicit choice
//   await cloud.put("theme", { dark: true });                                // saved on this device at once, also with no network
//   await cloud.sync();                                                      // or cloud.start() to keep in step
//
// The same rules as clients/python/personal_cloud.py, and both read each other's data: a change counts as sent only after the
// server confirms it; when two devices changed one item, objects merge field by field; an edit beats a deletion. One Cloud per
// store at a time: in a browser, take a Web Lock if several tabs may be open (examples/notes does). Whole numbers beyond 2^53
// lose precision in JavaScript; store such values as text.

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
type Change = { id: string; kind?: string; version: number; body: string | null; blobs: string[]; updated_at: string };
type Item = { id: string; name: string; kind: string; value: string | null; version: number; base: string | null; dirty: boolean; edit: number; blobs: string[]; was: number };
type Session = { access_token: string; refresh_token: string; user: { id: string; factors?: { id: string; status: string }[] } };

export class CloudError extends Error {
  readonly status: number;
  constructor(status: number, message: string) { super(message); this.name = "CloudError"; this.status = status; }
}
export class Offline extends CloudError {
  constructor() { super(0, "The cloud can't be reached; changes are kept and will be sent later."); this.name = "Offline"; }
}

/** Where a device keeps its data. `write` must store all entries or none; undefined removes one. */
export interface Store {
  read(): Promise<Map<string, unknown>>;                                     // everything except pieces of files
  piece(hash: string): Promise<Uint8Array | undefined>;
  write(entries: [key: string, value: unknown][]): Promise<void>;            // pieces have keys "piece:<hash>"
}

export class MemoryStore implements Store {
  readonly data = new Map<string, unknown>();
  read() { return Promise.resolve(new Map([...this.data].filter(([k]) => !k.startsWith("piece:")))); }
  piece(hash: string) { return Promise.resolve(this.data.get(`piece:${hash}`) as Uint8Array | undefined); }
  write(entries: [string, unknown][]) {
    for (const [k, v] of entries) if (v === undefined) this.data.delete(k); else this.data.set(k, structuredClone(v));
    return Promise.resolve();
  }
}

export class BrowserStore implements Store {
  private readonly db: Promise<IDBDatabase>;
  constructor(name: string) {
    this.db = new Promise((done, fail) => {
      const r = indexedDB.open(name, 1);
      r.onupgradeneeded = () => { r.result.createObjectStore("data"); };
      r.onsuccess = () => done(r.result);
      r.onerror = () => fail(r.error);
    });
  }
  private async run<T>(mode: IDBTransactionMode, work: (s: IDBObjectStore) => IDBRequest<T> | void): Promise<T | undefined> {
    const t = (await this.db).transaction("data", mode, { durability: "strict" }), r = work(t.objectStore("data"));
    return new Promise((done, fail) => { t.oncomplete = () => done(r?.result); t.onerror = t.onabort = () => fail(t.error); });
  }
  async read() {
    const out = new Map<string, unknown>();
    await this.run("readonly", (s) => {
      const r = s.openCursor();
      r.onsuccess = () => {
        const c = r.result;
        if (!c) return;
        const key = String(c.key);
        if (key.startsWith("piece:")) return c.continue("piece;");           // ";" follows ":", so this jumps over all pieces
        out.set(key, c.value);
        c.continue();
      };
    });
    return out;
  }
  piece(hash: string) { return this.run("readonly", (s) => s.get(`piece:${hash}`)) as Promise<Uint8Array | undefined>; }
  async write(entries: [string, unknown][]) {
    await this.run("readwrite", (s) => { for (const [k, v] of entries) if (v === undefined) s.delete(k); else s.put(v, k); });
  }
}

const PIECE = 4_000_000, NAMESPACE = "6f0d1c1e3f0e4c629a510f6f6b1f7a10";
const utf8 = new TextEncoder(), hex = (b: ArrayBuffer | Uint8Array) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
const sha256 = async (data: Uint8Array) => hex(await crypto.subtle.digest("SHA-256", data as BufferSource));
const isObject = (v: Json | undefined): v is { [key: string]: Json } => typeof v === "object" && v !== null && !Array.isArray(v);
const later = (a: string, b: string) => Date.parse(a) - Date.parse(b);

/** JSON with sorted keys, so that equal values are equal texts. */
export function canonical(v: Json): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`;
  if (isObject(v)) return `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(",")}}`;
  if (typeof v === "number" && !Number.isFinite(v)) throw new TypeError("not a JSON value");
  return JSON.stringify(v);
}

export type Merge = (base: Json, mine: Json, theirs: Json) => Json;

/** Between half and all of a pause, so that not all devices come back at the same moment. */
const spread = () => 0.5 + Math.random() / 2;

/** The usual rule. An application can pass its own to Cloud.open, for example to keep both versions of a text. */
export function merge(base: Json, mine: Json, theirs: Json): Json {
  const same = (a: Json | undefined, b: Json | undefined) => a === undefined || b === undefined ? a === b : canonical(a) === canonical(b);
  if (same(mine, theirs) || same(theirs, base)) return mine;
  if (same(mine, base)) return theirs;
  if (!isObject(mine) || !isObject(theirs)) return mine;
  const old = isObject(base) ? base : {}, out: { [key: string]: Json } = {};
  const own = (o: { [key: string]: Json }, k: string) => Object.hasOwn(o, k) ? o[k] : undefined;
  for (const k of new Set([...Object.keys(theirs), ...Object.keys(mine)])) {
    const b = own(old, k), m = own(mine, k), t = own(theirs, k);
    const v = same(m, b) ? t : same(t, b) ? m : m === undefined ? t : t === undefined ? m : merge(b ?? null, m, t);     // one side deleted what the other edited: keep the edit
    if (v !== undefined) Object.defineProperty(out, k, { value: v, enumerable: true, configurable: true, writable: true });
  }
  return out;
}

export class Cloud {
  readonly url: string;
  private access: string | null = null;
  private syncing: Promise<unknown> = Promise.resolve();
  private renewing: Promise<void> | null = null;
  private held = 0;                                                          // changes that only another device can send
  private wake: () => void = () => {};
  private socket: WebSocket | null = null;
  private stopped = true;
  listening = false;

  private readonly key: string;
  readonly app: string;
  private readonly store: Store;
  private readonly items = new Map<string, Item>();
  private readonly state = new Map<string, string>();
  private readonly fetcher: typeof fetch;
  private readonly merge: Merge;

  private constructor(url: string, key: string, app: string, store: Store, fetcher: typeof fetch, rule: Merge) {
    this.merge = rule;
    this.url = url.replace(/\/+$/, "");
    this.key = key;
    this.app = app;
    this.store = store;
    this.fetcher = fetcher;
  }

  static async open(url: string, key: string, app: string, store: Store, options: { merge?: Merge; fetch?: typeof fetch } = {}): Promise<Cloud> {
    if (!/^https:\/\/|^http:\/\/(127\.0\.0\.1|localhost):/.test(url)) throw new Error("the cloud address must use https");
    const c = new Cloud(url, key, app, store, options.fetch ?? ((...a) => fetch(...a)), options.merge ?? merge);
    for (const [k, v] of await store.read()) if (k.startsWith("item:")) c.items.set(k.slice(5), v as Item); else c.state.set(k.slice(6), v as string);
    return c;
  }

  // --- Account ---

  /** False means a second factor is needed. The password is sent once and never kept. */
  async signIn(email: string, password: string, secondFactor = "", device = "Web"): Promise<boolean> {
    let r: Session = await this.send("POST", "/auth/v1/token?grant_type=password", { email, password });
    const factor = r.user.factors?.find((f) => f.status === "verified")?.id;
    if (factor) {
      if (!secondFactor) { await this.send("POST", "/auth/v1/logout?scope=local", undefined, r.access_token); return false; }
      const challenge = await this.send("POST", `/auth/v1/factors/${factor}/challenge`, {}, r.access_token);
      r = await this.send("POST", `/auth/v1/factors/${factor}/verify`, { challenge_id: challenge.id, code: secondFactor }, r.access_token);
    }
    if (this.state.has("person") && this.state.get("person") !== r.user.id) {      // or one person's unsent data would go into the other's account
      await this.send("POST", "/auth/v1/logout?scope=local", undefined, r.access_token);
      throw new CloudError(409, "This device holds another account's data. Erase it here first.");
    }
    await this.keep(r);
    await this.rpc("device_hello", { name: device, app: this.app });
    return true;
  }
  /** Works while the project's registration is open. True: signed in; false: an email has to be confirmed first. */
  async createAccount(email: string, password: string, device = "Web"): Promise<boolean> {
    const r = await this.send("POST", "/auth/v1/signup", { email, password });
    if (!r.access_token) return false;
    await this.keep(r);
    await this.rpc("device_hello", { name: device, app: this.app });
    return true;
  }
  /** Ends this device's session. Local data stays. */
  async signOut(): Promise<void> {
    await this.call("POST", "/auth/v1/logout?scope=local").catch((e) => { if (!(e instanceof CloudError && [401, 403].includes(e.status))) throw e; });      // 401 or 403: it had ended already
    this.stop();
    this.access = null;
    await this.set({ refresh: undefined });
  }
  /** Removes everything from this device, unsent changes included, so that somebody else can sign in. Sign out first. */
  async eraseDevice(): Promise<void> {
    const pieces = [...this.items.values()].flatMap((i) => i.blobs);
    const keys = [...[...this.items.keys()].map((id) => `item:${id}`), ...[...this.state.keys()].map((k) => `state:${k}`), ...pieces.map((h) => `piece:${h}`)];
    this.items.clear();
    this.state.clear();
    await this.store.write(keys.map((k): [string, unknown] => [k, undefined]));
  }
  /** Erases the account and everything the server holds for it. Local data stays. */
  async deleteAccount(password: string): Promise<void> {
    await this.call("DELETE", "/functions/v1/account", { password });
    this.stop();
    this.access = null;
    await this.forgetServer();
    await this.set({ refresh: undefined, granted: undefined });
  }
  get signedIn(): boolean { return this.state.has("refresh"); }

  /** Records the person's consent. Call it only after they have actually agreed. */
  async allowSync(policyVersion: string): Promise<void> {
    const { granted_at } = await this.rpc("consent_give", { app: this.app, policy_version: policyVersion });
    if (this.state.has("granted") && this.state.get("granted") !== granted_at) await this.forgetServer();                    // it was off in between, so the server's copy was erased
    await this.set({ granted: granted_at });
  }
  /** Withdraws consent; the server erases its copy. Local data stays and counts as unsent. */
  async stopSync(): Promise<void> {
    await this.rpc("consent_withdraw", { app: this.app });
    await this.forgetServer();
  }
  private forgetServer() {
    return this.commit([...this.items.values()].map((i) => ({ ...i, version: 0, base: null, dirty: i.value !== null, edit: i.edit + 1 })), { cursor: "0", ...this.uploads() });
  }
  /** The server came back from a backup, so confirmed changes may be missing there. Everything here is compared again. */
  private serverWentBack(restored: string) {
    return this.commit([...this.items.values()].map((i) => ({ ...i, was: Math.max(i.was, i.version), version: 0, dirty: i.dirty || i.value !== null, edit: i.edit + 1 })),
      { cursor: "0", restored, ...this.uploads() });
  }
  private uploads() { return Object.fromEntries([...this.state.keys()].filter((k) => k.startsWith("uploaded:")).map((k) => [k, undefined])); }
  private keep(r: Session) { this.access = r.access_token; return this.set({ refresh: r.refresh_token, person: r.user.id }); }

  // --- Local data ---

  get<T extends Json = Json>(name: string): T | undefined {
    for (const i of this.items.values()) if (i.name === name && i.value !== null) return JSON.parse(i.value);
    return undefined;
  }
  names(): string[] { return [...this.items.values()].filter((i) => i.value !== null).map((i) => i.name).sort(); }
  /** Edits not confirmed by the server yet. */
  pending(): number { return [...this.items.values()].filter((i) => i.dirty).length; }
  put(name: string, value: Json, kind = "setting"): Promise<void> { return this.edit(name, kind, canonical(value), []); }
  delete(name: string): Promise<void> { return this.edit(name, "deleted", null, []); }

  private async edit(name: string, kind: string, value: string | null, blobs: string[]) {
    const id = await this.idOf(name), i = this.items.get(id);                // from the name, so two devices that create "theme" offline edit one item
    await this.commit([{ id, name, kind: value === null && i ? i.kind : kind, value, blobs, version: i?.version ?? 0, base: i?.base ?? null, was: i?.was ?? 0, dirty: true, edit: (i?.edit ?? 0) + 1 }]);
    this.wake();
  }
  private async idOf(name: string) {                                         // UUID version 5
    const space = Uint8Array.from(NAMESPACE.match(/../g)!, (x) => parseInt(x, 16)), text = utf8.encode(`${this.app}/${name}`), all = new Uint8Array(16 + text.length);
    all.set(space); all.set(text, 16);
    const h = new Uint8Array(await crypto.subtle.digest("SHA-1", all)).slice(0, 16);
    h[6] = h[6] & 15 | 80; h[8] = h[8] & 63 | 128;
    return hex(h).replace(/(.{8})(.{4})(.{4})(.{4})(.{12})/, "$1-$2-$3-$4-$5");
  }

  /** Memory changes only after the store has the data. */
  private async commit(items: Item[], state: Record<string, string | undefined> = {}) {
    // What is in memory first: another edit may start while the store writes, and must build on this one.
    for (const i of items) this.items.set(i.id, i);
    for (const [k, v] of Object.entries(state)) if (v === undefined) this.state.delete(k); else this.state.set(k, v);
    await this.store.write([...items.map((i): [string, unknown] => [`item:${i.id}`, i]), ...Object.entries(state).map(([k, v]): [string, unknown] => [`state:${k}`, v])]);
  }
  private set(state: Record<string, string | undefined>) { return this.commit([], state); }

  /** What was confirmed before this moment is also in a backup whose restore was tested. Newer changes are on the server and on the
   * devices only; pending() counts those that are on this device only. */
  async backedUpUntil(): Promise<Date | null> { const t = await this.rpc("backup_time"); return t ? new Date(t) : null; }

  // --- Files ---

  async putFile(name: string, fileName: string, data: Uint8Array): Promise<void> {
    const pieces: string[] = [];
    for (let at = 0; at < data.length; at += PIECE) {
      const piece = data.slice(at, at + PIECE), h = await sha256(piece);
      await this.store.write([[`piece:${h}`, piece]]);
      pieces.push(h);
    }
    await this.edit(name, "file", canonical({ file: fileName, size: data.length, pieces }), [...new Set(pieces)]);
  }
  /** Downloads what isn't here yet and checks every piece. */
  async getFile(name: string): Promise<Uint8Array> {
    const info = this.get<{ size: number; pieces: string[] }>(name);
    if (!info) throw new CloudError(404, "No such file.");
    const out = new Uint8Array(info.size);
    let at = 0;
    for (const h of info.pieces) {
      const data = await this.store.piece(h) ?? await this.fetchPiece(h);
      out.set(data, at);
      at += data.length;
    }
    return out;
  }
  private async fetchPiece(h: string) {
    const path = await this.rpc("file_path", { app: this.app, sha256: h }), data: Uint8Array = await this.call("GET", `/storage/v1/object/authenticated/files/${path}`);
    if (await sha256(data) !== h) throw new CloudError(0, "A downloaded piece is damaged.");
    await this.store.write([[`piece:${h}`, data]]);
    return data;
  }

  // --- Synchronisation ---

  /** Receives, merges and sends until both sides agree. Safe to interrupt anywhere and to call again. */
  sync(): Promise<{ received: number; sent: number; pending: number }> {
    const run = this.syncing.then(async () => {
      let received = await this.pull(), sent = 0;
      for (let n = 0; n < 20; n++) {
        const [applied, conflicts] = await this.push();
        sent += applied;
        if (!applied && !conflicts) break;
      }
      received += await this.pull();
      return { received, sent, pending: this.pending() };
    });
    this.syncing = run.catch(() => {});
    return run;
  }

  private async pull(): Promise<number> {
    for (let count = 0;;) {
      const r: { changes: Change[]; cursor: number; more: boolean; restored_at: string | null } = await this.rpc("sync_pull", { app: this.app, since: Number(this.state.get("cursor") ?? 0) });
      if (r.restored_at && r.restored_at !== this.state.get("restored")) {
        if (Number(this.state.get("cursor") ?? 0)) { await this.serverWentBack(r.restored_at); continue; }
        await this.set({ restored: r.restored_at });
      }
      const absent = await this.absent(r.changes);
      await this.commit(r.changes.map((c) => this.receive(c, absent)).filter((i) => i !== null), { cursor: String(r.cursor) });       // together, so a crash can't skip a change
      count += r.changes.length;
      if (!r.more) return count;
    }
  }

  /** Pieces of unsent files among these changes that this device only knows of. Asked first, so that receive() can't be interrupted by an edit. */
  private async absent(changes: Change[]): Promise<Set<string>> {
    const absent = new Set<string>();
    for (const c of changes) {
      const i = this.items.get(c.id);
      if (i?.dirty) for (const h of i.blobs) if (!await this.store.piece(h)) absent.add(h);
    }
    return absent;
  }

  private receive(c: Change, absent: Set<string>): Item | null {
    const packed = c.body ? JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(c.body), (x) => x.charCodeAt(0)))) as { name: string; value: Json } : null;
    const i = this.items.get(c.id), theirs = packed ? canonical(packed.value) : null;
    if (i && c.version <= i.version) return null;
    let value = theirs, dirty = false, blobs = c.blobs, base = i?.base ?? null;
    const older = !!i?.was && c.version <= i.was;                            // this device has seen a later version than the restored server offers
    if (i && older && later(c.updated_at, this.state.get("restored")!) <= 0) {
      if (i.value !== theirs) { value = i.value; dirty = true; blobs = value === null ? [] : i.blobs; }       // straight from the backup: this device's copy is the newer one
    } else if (i?.dirty && i.value !== theirs) {
      if (older) base = null;                                                // edited since the restore, on top of something old: neither side simply wins
      if (i.blobs.some((h) => absent.has(h))) value = theirs;                // a file this device only knows of: it wasn't changed here, and couldn't be sent
      else if (theirs === null) value = i.value === base ? null : i.value;        // an edit beats a deletion: nothing typed is ever lost
      else if (i.value !== null && (i.blobs.length || c.blobs.length)) value = i.value;      // a file as a whole: a mixture of two is neither. The other stays in the history
      else if (i.value !== null) value = canonical(this.merge(base === null ? null : JSON.parse(base), JSON.parse(i.value), JSON.parse(theirs)));
      dirty = value !== theirs;
      if (dirty) blobs = value === null ? [] : i.blobs;
    }
    return { id: c.id, name: packed?.name ?? i?.name ?? "", kind: c.kind ?? "setting", value, version: c.version, base: theirs, dirty, edit: (i?.edit ?? 0) + 1, blobs, was: 0 };
  }

  /** After a restore this device may know of a file it never opened. Only a device that has the contents can send them. */
  private async available(h: string): Promise<boolean> {
    if (this.state.has(`uploaded:${h}`) || await this.store.piece(h)) return true;
    try { await this.fetchPiece(h); return true; } catch (e) { if (e instanceof CloudError && e.status === 404) return false; throw e; }
  }

  private async push(): Promise<[number, number]> {
    const rows: Item[] = [];
    this.held = 0;
    for (const i of [...this.items.values()].filter((x) => x.dirty)) {
      let all = true;
      for (const h of i.blobs) all &&= await this.available(h);
      if (all) rows.push(i); else this.held++;
      if (rows.length === 20) break;
    }
    if (!rows.length) return [0, 0];
    for (const h of rows.flatMap((i) => i.blobs)) {
      if (this.state.has(`uploaded:${h}`)) continue;
      await this.call("PUT", `/functions/v1/files/${this.app}/${h}`, await this.store.piece(h));
      await this.set({ [`uploaded:${h}`]: "1" });
    }
    const body = (i: Item) => {
      if (i.value === null) return null;
      let s = "";
      for (const b of utf8.encode(canonical({ name: i.name, value: JSON.parse(i.value) }))) s += String.fromCharCode(b);
      return btoa(s);
    };
    let r: { applied: Change[]; conflicts: Change[] };
    try {
      r = await this.rpc("sync_push", { app: this.app, changes: rows.map((i) => ({ id: i.id, kind: i.kind, base_version: i.version, blobs: i.blobs, body: body(i) })) });
    } catch (e) {
      if (e instanceof CloudError && e.status === 422) await this.set(this.uploads());        // perhaps the server collected an old upload: send contents again
      throw e;
    }
    const absent = await this.absent(r.conflicts);                               // before anything is read from the items: edits go on during an await
    const changed: Item[] = [], sent = new Map(rows.map((i) => [i.id, i]));
    for (const a of r.applied) {
      const now = this.items.get(a.id)!, then = sent.get(a.id)!;
      // An edit made while this was on its way stays marked unsent, now on top of the confirmed version.
      if (now.version < a.version) changed.push({ ...now, version: a.version, base: then.value, was: 0, dirty: now.edit !== then.edit });
    }
    for (const c of r.conflicts) {
      const next = c.version === 0 ? { ...this.items.get(c.id)!, version: 0, base: null } : this.receive(c, absent);                 // 0: the server no longer has it, so create it again
      if (next) changed.push(next);
    }
    await this.commit(changed);
    return [r.applied.length, r.conflicts.length];
  }

  /** Keeps in step until stop(): other devices' changes arrive within a second or so; failures back off to a minute. */
  start(onChange: () => void = () => {}, onError: (e: CloudError) => void = () => {}): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.listen();
    const rest = (seconds: number) => new Promise<void>((done) => {
      const timer = setTimeout(done, seconds * 1000);
      this.wake = () => { clearTimeout(timer); done(); };
    });
    const loop = async () => {
      for (let pause = 1; !this.stopped;) {
        let woken = false;
        this.wake = () => { woken = true; };
        try {
          if ((await this.sync()).received) onChange();
          pause = 1;
          if (!woken && !this.stopped) await rest(this.listening ? 300 : 5);
        } catch (e) {
          if (!(e instanceof CloudError)) throw e;
          onError(e);
          const end = Date.now() + pause * spread() * 1000;                  // an edit alone doesn't make the connection better
          while (!this.stopped && Date.now() < end) await rest((end - Date.now()) / 1000);
          pause = Math.min(60, pause * 2);
        }
      }
    };
    void loop();
  }
  stop(): void { this.stopped = true; this.wake(); this.socket?.close(); }

  /** Hears from the server that something changed, never what. If that fails, syncing goes on, only less promptly. */
  private listen(pause = 1): void {
    if (this.stopped || (this.socket && this.socket.readyState < 2)) return;
    const topic = `realtime:sync:${this.state.get("person")}:${this.app}`;
    void (this.access ? Promise.resolve() : this.refresh()).then(() => {
      const s = this.socket = new WebSocket(`${this.url.replace(/^http/, "ws")}/realtime/v1/websocket?apikey=${encodeURIComponent(this.key)}&vsn=1.0.0`);
      const say = (event: string, payload: unknown, to = topic, ref: string | null = "1") => s.send(JSON.stringify({ topic: to, event, payload, ref, join_ref: "1" }));
      let told = this.access;
      const beat = setInterval(() => {
        if (s.readyState !== 1) return;
        if (this.access !== told) say("access_token", { access_token: told = this.access }, topic, null);                    // the server drops the channel when the token it knows expires
        say("heartbeat", {}, "phoenix", "0");
      }, 20000);
      s.onopen = () => say("phx_join", { config: { private: true, broadcast: { self: false } }, access_token: this.access });
      s.onmessage = (m) => {
        const d = JSON.parse(m.data);
        if (d.topic !== topic) return;
        if (d.event === "phx_reply" && d.ref === "1") {
          if (d.payload.status !== "ok") { this.access = null; return s.close(); }
          this.listening = true;
          pause = 1;
          this.wake();                                                       // something may have changed before this worked
        } else if (d.event === "broadcast") this.wake();
        else if (d.event === "phx_error" || d.event === "phx_close") s.close();
      };
      s.onclose = () => { clearInterval(beat); this.listening = false; setTimeout(() => this.listen(Math.min(60, pause * 2)), pause * spread() * 1000); };
    }, () => { setTimeout(() => this.listen(Math.min(60, pause * 2)), pause * spread() * 1000); });
  }

  // --- Transport ---

  // deno-lint-ignore no-explicit-any
  rpc(name: string, args: Record<string, unknown> = {}): Promise<any> { return this.call("POST", `/rest/v1/rpc/${name}`, args); }

  private async call(method: string, path: string, body?: unknown) {
    if (this.access) {
      try { return await this.send(method, path, body, this.access); } catch (e) { if (!(e instanceof CloudError) || e.status !== 401) throw e; }
    }
    await this.refresh();
    return this.send(method, path, body, this.access);
  }
  private refresh(): Promise<void> {
    return this.renewing ??= (async () => {
      const token = this.state.get("refresh");
      if (!token) throw new CloudError(401, "Sign in first.");
      try { await this.keep(await this.send("POST", "/auth/v1/token?grant_type=refresh_token", { refresh_token: token })); } catch (e) {
        if (e instanceof Offline || (e instanceof CloudError && e.status === 429)) throw e;
        throw new CloudError(401, "Sign in again.");
      }
    })().finally(() => { this.renewing = null; });
  }
  // deno-lint-ignore no-explicit-any
  private async send(method: string, path: string, body?: unknown, token?: string | null): Promise<any> {
    const headers: Record<string, string> = { apikey: this.key };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (!(body instanceof Uint8Array)) headers["Content-Type"] = "application/json";
    let status: number, type: string, data: Uint8Array;
    try {
      const r = await this.fetcher(this.url + path, { method, headers, body: body instanceof Uint8Array ? body as BufferSource : body === undefined ? undefined : JSON.stringify(body), redirect: "error", signal: AbortSignal.timeout(30000) });
      [status, type, data] = [r.status, r.headers.get("content-type") ?? "", new Uint8Array(await r.arrayBuffer())];
    } catch { throw new Offline(); }
    if ([502, 503, 504].includes(status)) throw new Offline();
    if (status < 400 && !type.includes("json")) return data;
    // deno-lint-ignore no-explicit-any
    let said: any = null;
    try { said = data.length ? JSON.parse(new TextDecoder().decode(data)) : null; } catch { /* not JSON: the status says enough */ }
    if (status >= 400) throw new CloudError(status, String(said?.message ?? said?.msg ?? "Refused."));
    return said;
  }
}
