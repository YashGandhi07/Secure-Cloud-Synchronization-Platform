"use strict";
// Tokens live in memory only: reloading signs out. Every value is inserted as text, never as HTML.
let access = null, refreshToken = null, timer = null, generation = 0;
const $ = id => document.getElementById(id), SVG = "http://www.w3.org/2000/svg";

function el(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : k in e && k !== "list" ? e[k] = v : e.setAttribute(k, v);
  e.append(...children.flat().filter(c => c !== null && c !== undefined));
  return e;
}
function svg(tag, attrs, text) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}

let cloud = null;                                       // the project's address and publishable key, from cloud.json
async function raw(method, path, body) {
  const r = await fetch(cloud.url + path, {method, cache: "no-store", credentials: "omit", redirect: "error",
    headers: {apikey: cloud.key, ...(body ? {"Content-Type": "application/json"} : {}), ...(access ? {Authorization: `Bearer ${access}`} : {})}, body: body && JSON.stringify(body)});
  const text = await r.text(); let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { /* not ours */ }
  if (!r.ok) throw Object.assign(new Error(data?.message ?? data?.msg ?? `HTTP ${r.status}`), {status: r.status});
  return data;
}
let refreshing = null;
const keep = r => { access = r.access_token; refreshToken = r.refresh_token; return r; };
async function api(method, path, body) {
  try { return await raw(method, path, body); } catch (e) {
    if (e.status !== 401 || !refreshToken) throw e;
    const old = access; access = null;
    refreshing ??= raw("POST", "/auth/v1/token?grant_type=refresh_token", {refresh_token: refreshToken}).then(keep).finally(() => refreshing = null);
    try { await refreshing; } catch (f) { access ??= old; if (f.status === 400 || f.status === 401) signOut(); throw f; }
    return raw(method, path, body);
  }
}
const get = (what, args = {}) => api("POST", "/rest/v1/rpc/admin", {what, args}), change = get, beta = (what, args = {}) => api("POST", "/rest/v1/rpc/beta", {what, args});
const showCode = r => el("div", {}, el("h1", {}, "Copy it now"), el("p", {}, `It is shown once, works once, and only until ${new Date(r.expires_at).toLocaleString()}. Give it to the person directly.`), el("p", {}, el("code", {}, r.code)),
  button("Done", () => { $("dialog").replaceChildren(); $("dialog").close(); show(); }));

// --- Formatting ---
const units = (v, base, names) => { let i = 0; while (Math.abs(v) >= base && i < names.length - 1) { v /= base; i++; } return `${v.toFixed(i && v < 100 ? 1 : 0)} ${names[i]}`; };
const bytes = v => v == null ? "–" : units(Number(v), 1000, ["B", "kB", "MB", "GB", "TB"]);
const number = v => v == null ? "–" : Number(v).toLocaleString();
const ms = v => v == null ? "–" : `${Number(v).toFixed(v < 10 ? 1 : 0)} ms`;
const when = t => t ? el("time", {dateTime: t, title: new Date(t).toLocaleString()}, ago(t)) : "never";
function ago(t) { const s = (Date.now() - new Date(t)) / 1000; return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : new Date(t).toLocaleDateString(); }
const state = (ok, yes, no) => ok == null ? el("span", {className: "muted"}, "? not checked yet") : el("span", {className: ok ? "good" : "bad"}, ok ? `✓ ${yes}` : `✕ ${no}`);
const result = b => b.ok && b.detail.startsWith("empty") ? el("span", {className: "muted"}, "nothing to check") : state(b.ok, "succeeded", "failed");
const tile = (label, value, note) => el("div", {className: "tile"}, el("span", {className: "muted"}, label), el("b", {}, String(value)), el("span", {className: "muted"}, note ?? ""));
function table(columns, data, empty = "Nothing yet.") {
  if (!data.length) return el("p", {className: "muted"}, empty);
  return el("div", {className: "scroll"}, el("table", {}, el("thead", {}, el("tr", {}, columns.map(([h, , c]) => el("th", {className: c ?? "", scope: "col"}, h)))),
    el("tbody", {}, data.map(r => el("tr", {}, columns.map(([, f, c]) => el("td", {className: c ?? ""}, f(r) ?? "–")))))));
}

// --- Charts: one series each, gaps left open, table behind a button ---
function chart(title, data, format, hours, full) {
  const H = 150, L = 8, R = 8, T = 14, B = 20, box = el("figure", {className: "chart"}), pts = data.points.map(p => ({t: +new Date(p.at), v: p.value, max: p.max}));
  const holder = el("div"), toggle = el("button", {className: "quiet", type: "button", onclick: () => { const on = holder.dataset.table = holder.dataset.table ? "" : "1"; toggle.textContent = on ? "Chart" : "Table"; draw(); }}, "Table");
  box.append(el("figcaption", {}, el("span", {}, el("strong", {}, title), " ", el("span", {className: "muted"}, pts.length ? `now ${format(pts.at(-1).v)}` : "")), toggle), holder);
  let width = 0;
  function draw() {
    holder.replaceChildren();
    if (!pts.length) return holder.append(el("p", {className: "muted"}, `No readings in the last ${hours} h.`));
    if (holder.dataset.table) return holder.append(table([["Time", p => new Date(p.t).toLocaleTimeString()], ["Mean", p => format(p.v), "num"], ["Highest", p => format(p.max), "num"]], pts.slice().reverse().slice(0, 60)));
    const W = Math.max(240, holder.clientWidth || 340), end = Date.now(), start = end - hours * 3.6e6, step = data.bucket_seconds * 1000, raw = Math.max(...pts.map(p => p.v)) || 10;
    const mag = 10 ** Math.floor(Math.log10(raw)), top = full ?? [1, 2, 4, 10].map(m => m * mag).find(m => m >= raw);
    const x = t => L + (t - start) / (end - start) * (W - L - R), y = v => H - B - v / top * (H - T - B);
    const s = svg("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${title}, last ${hours} hours, now ${format(pts.at(-1).v)}`});
    for (const v of [top / 2, top]) s.append(svg("line", {x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid"}), svg("text", {x: L, y: y(v) - 3}, format(v)));
    s.append(svg("line", {x1: L, x2: W - R, y1: y(0), y2: y(0), class: "axis"}), svg("text", {x: L, y: H - 5}, new Date(start).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})), svg("text", {x: W - R, y: H - 5, "text-anchor": "end"}, "now"));
    let d = "", last = null;
    for (const p of pts) { if (p.t < start) continue; d += `${last !== null && p.t - last <= step * 2.5 ? "L" : "M"}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`; last = p.t; }
    const cross = svg("line", {y1: T, y2: H - B, class: "cross", visibility: "hidden"}), dot = svg("circle", {r: 4, class: "dot", cx: x(pts.at(-1).t), cy: y(pts.at(-1).v)}), tip = el("div", {className: "tip", hidden: true});
    s.append(svg("path", {d, class: "series"}), cross, dot);
    const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("cx", x(pts.at(-1).t)); dot.setAttribute("cy", y(pts.at(-1).v)); };
    s.addEventListener("pointermove", e => {
      const r = s.getBoundingClientRect(), at = start + ((e.clientX - r.left) / r.width * W - L) / (W - L - R) * (end - start), p = pts.reduce((a, b) => Math.abs(b.t - at) < Math.abs(a.t - at) ? b : a);
      for (const k of ["x1", "x2"]) cross.setAttribute(k, x(p.t));
      cross.setAttribute("visibility", "visible"); dot.setAttribute("cx", x(p.t)); dot.setAttribute("cy", y(p.v));
      tip.replaceChildren(el("strong", {}, format(p.v)), ` ${new Date(p.t).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`); tip.hidden = false;
      tip.style.left = `${Math.min(x(p.t) / W * r.width + 12, r.width - 110)}px`;
    });
    s.addEventListener("pointerleave", leave);
    holder.append(s, tip);
  }
  new ResizeObserver(() => { if (holder.clientWidth !== width) { width = holder.clientWidth; draw(); } }).observe(holder);
  return box;
}

// --- Dialogs ---
function ask(title, fields, action, run) {
  const d = $("dialog"), error = el("p", {className: "bad", role: "alert"});
  const inputs = fields.map(f => el(f.type === "area" ? "textarea" : "input", {name: f.name, type: f.type === "area" ? undefined : f.type ?? "text", required: !f.optional && f.type !== "checkbox", ...(f.type === "checkbox" ? {checked: !!f.value} : {value: f.value ?? ""}), autocomplete: f.autocomplete ?? "off"}));
  const go = el("button", {className: "main"}, action);
  const form = el("form", {onsubmit: async e => { e.preventDefault(); go.disabled = true; error.textContent = "";
    try { const r = await run(Object.fromEntries(fields.map((f, i) => [f.name, f.type === "checkbox" ? inputs[i].checked : inputs[i].value]))); if (r instanceof Node) d.replaceChildren(r); else { d.close(); show(); } } catch (x) { error.textContent = x.message; } go.disabled = false; }},
  el("h1", {}, title), fields.map((f, i) => el("label", {className: f.type === "checkbox" ? "check" : ""}, f.type === "checkbox" ? [inputs[i], f.label] : [f.label, inputs[i]])), error,
  el("div", {className: "row"}, go, el("button", {type: "button", onclick: () => d.close()}, "Cancel")));
  d.replaceChildren(form); d.showModal();
}
const button = (text, onclick) => el("button", {type: "button", onclick}, text);

const limits = (usage, plan) => table([["What", x => x[1]], ["Used", x => x[2](usage[x[0]]), "num"], ["Limit", x => x[2](plan[x[0]]), "num"], ["Share", x => { const p = usage[x[0]] / plan[x[0]] * 100; return el("span", {className: p > 80 ? "bad" : p > 60 ? "warn" : ""}, `${p < 1 && p > 0 ? "under 1" : p.toFixed(0)}%`); }, "num"]],
  [["database_bytes", "Database", bytes], ["storage_bytes", "Files", bytes], ["function_calls", "Function calls this month", number], ["monthly_users", "Accounts active this month", number], ["connections", "Database connections now", number]]);

// --- Sections ---
let source = null, hours = 1;
const sections = {
  Overview: async () => {
    const o = await get("overview"), r = o.requests_last_hour;
    return [el("div", {className: "tiles"},
      tile("Open incidents", o.incidents_open, o.incidents_open ? "See Incidents" : "Nothing is wrong"), tile("Registered accounts", number(o.accounts.registered), `${o.accounts.second_factor} with two-factor, ${o.accounts.suspended} suspended`),
      tile("Active accounts", number(o.active_users.day), `today; ${o.active_users.month} in 30 days`), tile("Devices signed in", number(o.active_users.devices)), tile("Requests", number(r.total), `last hour; mean ${ms(r.mean_ms)}`), tile("Server errors", number(r.errors), "last hour")),
    el("p", {}, "Monitoring: ", state(o.watched_at && Date.now() - new Date(o.watched_at) < 300000, "running", "silent"), " ", when(o.watched_at)),
    el("h2", {}, "Free plan"), limits(o.usage, o.plan),
    el("h2", {}, "Backups"), table([["Kind", b => b.kind === "drill" ? "restore drill" : "backup"], ["Result", b => result(b)], ["Finished", b => when(b.finished_at)], ["Size", b => bytes(b.bytes), "num"], ["Detail", b => b.detail, "wide"]], o.backups),
    el("h2", {}, "Deployments"), table([["Application", d => d.app], ["Version", d => d.version], ["Result", d => state(d.status === "deployed", "deployed", d.status.replace("_", " "))], ["When", d => when(d.at)]], o.deployments, "No deployment has been recorded.")];
  },
  Servers: async () => {
    const all = (await get("sources"));
    if (!all.length) return [el("p", {className: "muted"}, "No machine has reported yet.")];
    source = all.some(s => s.id === source) ? source : all[0].id;
    const named = {"cpu.percent": ["CPU", v => `${v.toFixed(0)}%`], "memory.percent": ["Memory in use", v => `${v.toFixed(0)}%`], "disk.percent": ["Disk in use", v => `${v.toFixed(0)}%`], "load.1m": ["Load, 1 minute", v => v.toFixed(2)], "swap.percent": ["Swap in use", v => `${v.toFixed(0)}%`], "cpu.steal_percent": ["CPU time withheld", v => `${v.toFixed(0)}%`], "db.query_ms": ["Database answer time", v => `${v.toFixed(1)} ms`], "db.connections": ["Connections", v => v.toFixed(0)], "db.size_bytes": ["Database size", v => bytes(v)], "storage.size_bytes": ["File storage", v => bytes(v)], "db.inconsistencies": ["Inconsistent records, checked daily", v => v.toFixed(0)], "db.longest_transaction_seconds": ["Longest open transaction", v => `${v.toFixed(1)} s`], "db.cache_hit_percent": ["Served from memory", v => `${v.toFixed(0)}%`], "net.received_bytes_per_s": ["Network in", v => `${bytes(v)}/s`], "net.sent_bytes_per_s": ["Network out", v => `${bytes(v)}/s`]};
    const have = Object.keys(all.find(s => s.id === source).latest ?? {}).filter(k => named[k]).sort((a, b) => Object.keys(named).indexOf(a) - Object.keys(named).indexOf(b));
    const data = await Promise.all(have.map(k => get("metrics", {source, name: k, hours})));
    const pick = (label, value, options, set) => el("label", {}, label, el("select", {onchange: e => { set(e.target.value); show(); }}, options.map(([v, t]) => el("option", {value: v, selected: v == value}, t))));
    return [el("div", {className: "row"}, pick("Machine", source, all.map(s => [s.id, `${s.id} (${s.online ? "online" : "silent"})`]), v => source = v), pick("Period", hours, [[1, "1 hour"], [6, "6 hours"], [24, "24 hours"], [168, "7 days"]], v => hours = +v)),
      el("h2", {}, source), el("div", {className: "charts"}, have.map((k, i) => chart(named[k][0], data[i], named[k][1], hours, k.endsWith(".percent") ? 100 : undefined))),
      el("h2", {}, "Machines"), table([["Machine", s => s.id], ["Application", s => s.app], ["State", s => state(s.online, "reporting", "silent")], ["Last reading", s => when(s.last_seen)], ["CPU", s => s.latest?.["cpu.percent"] == null ? "–" : `${s.latest["cpu.percent"].toFixed(0)}%`, "num"], ["Memory", s => s.latest?.["memory.percent"] == null ? "–" : `${s.latest["memory.percent"].toFixed(0)}%`, "num"], ["Up for", s => s.latest?.["uptime.seconds"] == null ? "–" : `${(s.latest["uptime.seconds"] / 86400).toFixed(1)} days`, "num"]], all)];
  },
  Sync: async () => {
    const s = await get("sync"), names = {applied: "Changes saved", conflict: "Conflicts merged by devices", device_offline: "Device was offline", device_refused: "Refused by the server", device_storage: "Local storage failed", device_decrypt: "Couldn't decrypt", device_other: "Other failure on a device"};
    return [el("p", {className: "note"}, "Totals per application only. Whose data it is, and what it contains, isn't available here."),
      table([["Application", t => t.app], ["Accounts with sync on", t => number(t.consenting_users), "num"], ["Items", t => number(t.items), "num"], ["Settings and content", t => bytes(t.bytes), "num"], ["Files", t => bytes(t.file_bytes), "num"], ["Last change", t => when(t.last_change)]], s.totals),
      el("h2", {}, "Activity and failures"), table([["Application", o => o.app], ["Outcome", o => /^device_(?!offline)/.test(o.outcome) ? el("span", {className: "bad"}, `✕ ${names[o.outcome]}`) : names[o.outcome]], ["Last hour", o => number(o.hour ?? 0), "num"], ["Last 24 hours", o => number(o.day), "num"]], s.outcomes, "No synchronisation in the last 24 hours.")];
  },
  Data: async () => {
    const d = await get("data"), request = button("Back up and test a restore", async e => { e.target.disabled = true; try { await change("backup.request", {kind: "drill"}); $("asked").textContent = "Requested. The backup program looks every two hours; to run it now, start the workflow “Watch” on GitHub."; } catch (x) { $("asked").textContent = x.message; } });
    return [el("h2", {}, "Largest tables"), table([["Table", b => el("code", {}, b.name)], ["Size", b => bytes(b.bytes), "num"], ["Rows, estimated", b => number(b.rows), "num"]], d.tables),
      el("h2", {}, "Backups and restore drills"), el("div", {className: "row"}, request, el("span", {id: "asked", className: "muted", role: "status"})), el("p", {className: "muted"}, "A drill restores the newest backup into a separate Supabase and compares every table and file with the original."),
      table([["Started", b => when(b.started_at)], ["Database", b => b.database], ["Kind", b => b.kind === "drill" ? "restore drill" : "backup"], ["Result", b => b.finished_at ? result(b) : "running"], ["Size", b => bytes(b.bytes), "num"], ["SHA-256", b => b.sha256 ? el("code", {}, b.sha256) : "–"], ["Detail", b => b.detail, "wide"]], d.backups),
      el("h2", {}, "Independent integrity reports"), table([["Received", r => when(r.received_at)], ["Scenario", r => r.scenario], ["Build", r => r.build], ["Verdict", r => state(["passed", "pass"].includes(r.verdict), "passed", r.verdict)], ["Record", r => el("code", {}, r.sha256)]], d.integrity, "IntegrityCore hasn't sent a report. The platform works without it.")];
  },
  Incidents: async () => [table([["Opened", i => when(i.opened_at)], ["Severity", i => el("span", {className: i.resolved_at ? "muted" : i.severity === "critical" ? "bad" : "warn"}, i.severity)], ["What", i => el("div", {}, el("strong", {}, i.title), el("div", {className: "muted"}, i.detail)), "wide"],
    ["State", i => i.resolved_at ? el("span", {}, "resolved ", when(i.resolved_at)) : i.acknowledged_at ? "acknowledged" : button("Acknowledge", async () => { await change("incident.acknowledge", {id: i.id}); show(); })]], await get("incidents"), "No incident has been recorded.")],
  Security: async () => {
    const s = await get("security");
    return [el("h2", {}, "Security events"), table([["When", e => when(e.at)], ["Event", e => e.kind.replaceAll("_", " ")], ["Account", e => e.user_id ? el("code", {}, e.user_id.slice(0, 8)) : "–"], ["Detail", e => Object.keys(e.detail).length ? el("code", {}, JSON.stringify(e.detail)) : "–", "wide"]], s.events), el("p", {className: "muted"}, "Sign-ins and wrong passwords are in Supabase's own log: Dashboard, Logs, Auth (kept for one day on the Free plan)."),
      el("h2", {}, "Administrator actions"), table([["When", a => when(a.at)], ["By", a => /^[0-9a-f-]{36}$/.test(a.actor) ? el("code", {}, a.actor.slice(0, 8)) : a.actor], ["Action", a => a.action], ["Target", a => a.target ? el("code", {}, a.target) : "–"], ["Detail", a => Object.keys(a.detail).length ? el("code", {}, JSON.stringify(a.detail)) : "–", "wide"]], s.audit)];
  },
  Logs: async () => {
    const l = await get("logs");
    return [el("h2", {}, "Errors"), table([["When", e => when(e.at)], ["Application", e => e.app], ["Level", e => e.level], ["Message", e => e.message, "wide"], ["Trace", e => e.trace_id ? el("code", {}, e.trace_id) : "–"]], l.errors, "No errors in the last 30 days."),
      el("h2", {}, "Requests, last 24 hours"), table([["Route", r => el("code", {}, r.route)], ["Count", r => number(r.count), "num"], ["Refused", r => number(r.refused ?? 0), "num"], ["Failed", r => number(r.failed ?? 0), "num"], ["Mean", r => ms(r.mean_ms), "num"], ["Slowest", r => ms(r.max_ms), "num"]], l.requests)];
  },
  Limits: async () => {
    const d = await get("data");
    return [el("p", {className: "note"}, `Supabase ${d.plan.name} plan. The limits were read from its price list on ${d.plan.checked}; the use is measured in the project itself. On this plan nothing can be charged: at a limit the service stops accepting more.`), limits(d.usage, d.plan),
      el("p", {className: "muted"}, "Not measurable from inside the project: traffic (5 GB a month), Realtime messages (2 million a month) and connections (200). They are in the Supabase dashboard under Usage.")];
  },
  Applications: async () => {
    const a = await get("apps");
    const flag = f => ask(f.key ? `Flag ${f.key}` : "New flag", [...(f.key ? [] : [{name: "app", label: "Application"}, {name: "key", label: "Name (lower case, digits, _)"}]), {name: "enabled", label: "On", type: "checkbox", value: f.enabled}, {name: "rollout", label: "Percent of installs", type: "number", value: f.rollout ?? 100}, {name: "min_version", label: "From version", value: f.min_version ?? "0.0.0"}, {name: "description", label: "Purpose", value: f.description, optional: true}], "Save",
      v => change("flag.set", {app: f.app ?? v.app, key: f.key ?? v.key, enabled: v.enabled, rollout: +v.rollout, min_version: v.min_version, description: v.description}));
    return [table([["Application", x => x.name], ["Sync", x => ({none: "not used", encrypted: "end-to-end encrypted", plain: "on"})[x.sync_mode]], ["Oldest supported", x => x.min_version], ["Latest", x => x.latest_version], ["Configuration", x => el("code", {}, JSON.stringify(x.config)), "wide"],
      ["", x => button("Edit", () => ask(x.name, [{name: "min_version", label: "Oldest supported version", value: x.min_version}, {name: "latest_version", label: "Latest version", value: x.latest_version}, {name: "config", label: "Configuration (JSON; public)", type: "area", value: JSON.stringify(x.config, null, 1)}], "Save", v => { let config; try { config = JSON.parse(v.config); } catch { throw new Error("The configuration isn't valid JSON."); } return change("app.configure", {...v, config, id: x.id}); }))]], a.apps),
      el("h2", {}, "Feature flags"), el("div", {className: "row"}, button("New flag", () => flag({}))), table([["Application", f => f.app], ["Flag", f => el("code", {}, f.key)], ["State", f => f.enabled ? el("span", {className: "good"}, `✓ on for ${f.rollout}%`) : el("span", {className: "muted"}, "off")], ["From version", f => f.min_version], ["Purpose", f => f.description, "wide"], ["", f => button("Edit", () => flag(f))]], a.flags),
      el("h2", {}, "Application credentials"), el("div", {className: "row"}, button("New credential", () => ask("New credential", [{name: "app", label: "Application"}, {name: "label", label: "Label"}, {name: "scopes", label: "Scopes, separated by commas: metrics, errors, integrity, deployments, verify, backup, collect"}], "Create", async v => {
        const r = await change("credential.create", {app: v.app, label: v.label, scopes: v.scopes.split(",").map(s => s.trim()).filter(Boolean)});
        return el("div", {}, el("h1", {}, "Copy it now"), el("p", {}, "It is shown once; only a hash is kept."), el("p", {}, el("code", {}, r.secret)), button("Done", () => { $("dialog").replaceChildren(); $("dialog").close(); show(); })); }))),
      table([["Application", c => c.app], ["Label", c => c.label], ["Scopes", c => c.scopes.join(", ")], ["Last used", c => when(c.last_used_at)], ["", c => c.revoked_at ? el("span", {className: "muted"}, "revoked") : button("Revoke", () => ask(`Revoke ${c.label}?`, [], "Revoke", () => change("credential.revoke", {id: c.id})))]], a.credentials)];
  },
  Beta: async () => {
    const b = await beta("state"), hand = c => c.by_hand && !c.ok ? button("Confirm", () => ask("Is this true?", [{name: "yes", label: c.what, type: "checkbox"}], "Confirm", v => { if (!v.yes) throw new Error("Tick the box if it is true."); return beta("confirm", {id: c.id}); })) : null;
    const total = k => d => d.totals[k] == null ? "fewer than 3 people" : number(d.totals[k]), open = c => !c.used_at && new Date(c.expires_at) > Date.now();
    return [el("div", {className: "tiles"}, tile("Testers", `${b.members} of ${b.places}`), tile("Open invitations", number(b.codes.filter(c => c.kind === "join" && open(c)).length)), tile("Unread feedback", number(b.feedback.filter(f => !f.done_at).length))),
      el("h2", {}, "Ready?"), table([["Condition", c => c.what, "wide"], ["State", c => state(c.ok, "yes", "not yet")], ["", hand]], b.checks),
      el("h2", {}, "Invitations and password codes"), el("div", {className: "row"}, button("Invite somebody", () => ask("New invitation", [], "Create", async () => showCode(await beta("invite.create"))))),
      table([["Made", c => when(c.created_at)], ["For", c => c.kind === "join" ? "an invitation" : "a new password"], ["Number", c => el("code", {}, c.id.slice(0, 8))], ["State", c => c.used_at ? el("span", {}, "used ", when(c.used_at)) : open(c) ? `open until ${new Date(c.expires_at).toLocaleString()}` : "expired"],
        ["", c => open(c) ? button("Withdraw", () => ask("Withdraw this code?", [], "Withdraw", () => beta("code.withdraw", {id: c.id}))) : null]], b.codes),
      el("h2", {}, "Feedback"), table([["When", f => when(f.at)], ["Account", f => el("code", {}, f.account)], ["Kind", f => f.kind], ["Message", f => f.message, "wide"], ["", f => f.done_at ? el("span", {className: "muted"}, "done") : button("Done", async () => { await beta("feedback.done", {id: f.id}); show(); })]], b.feedback),
      el("h2", {}, "Use, one line a day"), el("p", {className: "note"}, "Only people who joined with a code count, so your own account and tests don't. Nothing is kept when fewer than three people are behind a number."),
      table([["Day", d => d.day], ["Testers", total("testers"), "num"], ["Who saved something", total("testers_who_saved"), "num"], ["Records", total("records"), "num"], ["Records changed", total("records_changed"), "num"]], b.usage)];
  },
  Accounts: async () => {
    const [list, devices, s] = await Promise.all([get("accounts"), get("devices"), get("settings")]);
    const act = (u, action, text) => button(text, () => ask(`${text}: ${u.email}`, [{name: "reason", label: "Reason (kept in the audit log)"}], text, v => change(`account.${action}`, {...v, id: u.id})));
    return [el("p", {className: "note"}, "Registration is closed. People join with an invitation, see Beta."),
      el("div", {className: "row"}, el("span", {}, s.maintenance_notice ? `Notice shown in applications: “${s.maintenance_notice}”` : "No notice is shown in applications."), button("Change notice", () => ask("Notice", [{name: "maintenance_notice", label: "Shown in applications", value: s.maintenance_notice, optional: true}], "Save", v => change("settings.change", v)))),
      el("h2", {}, "Accounts"), table([["Account", u => u.email], ["Role", u => u.role], ["Two-factor", u => u.second_factor ? "on" : "off"], ["Devices", u => number(u.devices), "num"], ["Created", u => when(u.created_at)], ["Last seen", u => when(u.last_seen)], ["State", u => u.suspended ? el("span", {className: "bad"}, "✕ suspended") : u.confirmed ? "active" : "not confirmed"],
        ["", u => u.role === "admin" ? null : el("div", {className: "row"}, act(u, "sign-out", "Sign out"), button("Password code", () => ask(`New password: ${u.email}`, [{name: "sure", label: "I have made sure that this person asked me", type: "checkbox"}], "Create", async v => { if (!v.sure) throw new Error("First make sure who is asking."); return showCode(await beta("reset.create", {id: u.id})); })), u.suspended ? act(u, "reinstate", "Reinstate") : act(u, "suspend", "Suspend"))]], list),
      el("h2", {}, "Devices signed in"), table([["Device", d => d.name], ["Application", d => d.app], ["Account", d => el("code", {}, d.account)], ["Signed in", d => when(d.created_at)], ["Last seen", d => when(d.last_seen)]], devices)];
  }
};

// --- Navigation and sign-in ---
const current = () => decodeURIComponent(location.hash.slice(1)) in sections ? decodeURIComponent(location.hash.slice(1)) : "Overview";
async function show() {
  if (!access) return;
  const mine = ++generation, name = current();
  clearTimeout(timer);
  for (const a of $("nav").children) a.textContent === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  try {
    const content = await sections[name]();
    if (mine !== generation) return;
    const busy = document.activeElement?.tagName === "SELECT" || document.querySelector("#main [data-table='1']");
    if (!busy || $("main").dataset.section !== name) { $("main").replaceChildren(el("h1", {}, name), ...content.filter(Boolean)); $("main").dataset.section = name; }
    $("fresh").textContent = `Updated ${new Date().toLocaleTimeString()}`;
  } catch (e) {
    if (mine !== generation) return;
    if (e.status === 403) return signOut(e.message);
    // Old numbers on screen must not look current.
    if ($("main").dataset.section !== name) $("main").replaceChildren(el("h1", {}, name));
    $("fresh").textContent = `Not updating: ${e.message}`;
  }
  if (access) timer = setTimeout(() => document.hidden || $("dialog").open ? (timer = setTimeout(show, 5000)) : show(), 10000);
}
addEventListener("hashchange", show);
addEventListener("visibilitychange", () => { if (!document.hidden) show(); });
$("out").addEventListener("click", async () => { try { await api("POST", "/auth/v1/logout?scope=local"); } catch { /* the session ends by itself */ } signOut(); });

function signOut(message = "") {
  access = refreshToken = null; generation++; clearTimeout(timer);
  $("bar").hidden = true; if ($("dialog").open) $("dialog").close(); delete $("main").dataset.section;
  signIn(message);
}
function field(label, props) { return el("label", {}, label, el("input", {required: true, ...props})); }
function signIn(message = "") {
  access = refreshToken = null;
  const error = el("p", {className: "bad", role: "alert"}, message);
  $("main").replaceChildren(el("form", {className: "sign panel", onsubmit: async e => {
    e.preventDefault(); error.textContent = "";
    try {
      const {user} = keep(await raw("POST", "/auth/v1/token?grant_type=password", Object.fromEntries(new FormData(e.target)))), factors = user.factors ?? [], proven = factors.find(f => f.status === "verified");
      proven ? secondFactor(proven.id) : await enrol(factors);
    } catch (x) { error.textContent = x.message; }
  }}, el("h1", {}, "Personal Cloud"), field("Email", {name: "email", type: "email", autocomplete: "username"}), field("Password", {name: "password", type: "password", autocomplete: "current-password"}), error, el("button", {className: "main"}, "Sign in")));
}
async function prove(factor, code) {
  const {id} = await api("POST", `/auth/v1/factors/${factor}/challenge`, {});
  keep(await api("POST", `/auth/v1/factors/${factor}/verify`, {challenge_id: id, code}));
}
const digits = () => field("Six-digit code", {name: "code", inputMode: "numeric", pattern: "\\d{6}", autocomplete: "one-time-code"});
async function begin() {
  if ((await api("POST", "/rest/v1/rpc/me", {})).role !== "admin") return signIn("This account isn't an administrator.");
  api("POST", "/rest/v1/rpc/device_hello", {name: "Management portal", app: "platform"}).catch(() => {});
  enter();
}
function secondFactor(factor) {
  const error = el("p", {className: "bad", role: "alert"});
  $("main").replaceChildren(el("form", {className: "sign panel", onsubmit: async e => {
    e.preventDefault(); error.textContent = "";
    try { await prove(factor, new FormData(e.target).get("code")); await begin(); } catch (x) { error.textContent = x.message; }
  }}, el("h1", {}, "Second factor"), digits(), error, el("button", {className: "main"}, "Continue"), el("button", {type: "button", className: "quiet", onclick: () => ask("Lost your authenticator?", [{name: "code", label: "One of your recovery codes"}], "Remove the second factor", async v => { await api("POST", "/functions/v1/account/recover", v); signIn("Second factor removed. Sign in again to set up a new one."); })}, "I lost my authenticator")));
  $("main").querySelector("input").focus();
}
async function enrol(started) {
  for (const f of started) await api("DELETE", `/auth/v1/factors/${f.id}`);        // begun earlier, never finished
  const {id, totp} = await api("POST", "/auth/v1/factors", {factor_type: "totp", friendly_name: "Authenticator"}), error = el("p", {className: "bad", role: "alert"});
  $("main").replaceChildren(el("form", {className: "sign panel", onsubmit: async e => {
    e.preventDefault(); error.textContent = "";
    try {
      await prove(id, new FormData(e.target).get("code"));
      const codes = await api("POST", "/rest/v1/rpc/recovery_codes_new", {});
      $("main").replaceChildren(el("div", {className: "sign panel"}, el("h1", {}, "Keep these recovery codes"), el("p", {}, "Each works once if you lose your authenticator. They won't be shown again."), el("ol", {className: "codes"}, codes.map(c => el("li", {}, c))), el("button", {className: "main", onclick: begin}, "I've saved them")));
    } catch (x) { error.textContent = x.message; }
  }}, el("h1", {}, "Set up two-factor"), el("p", {}, "Administration needs a second factor. Add this key to your authenticator app, then enter its code."), el("p", {}, el("code", {}, totp.secret.match(/.{1,4}/g).join(" "))), digits(), error, el("button", {className: "main"}, "Turn on")));
}
function enter() {
  $("bar").hidden = false;
  $("nav").replaceChildren(...Object.keys(sections).map(n => el("a", {href: `#${n}`}, n)));
  show();
}
fetch("cloud.json", {cache: "no-store"}).then(r => r.json()).then(c => { cloud = c; $("env").textContent = c.name; signIn(); }).catch(() => $("main").replaceChildren(el("p", {}, "cloud.json is missing: it names the Supabase project.")));
