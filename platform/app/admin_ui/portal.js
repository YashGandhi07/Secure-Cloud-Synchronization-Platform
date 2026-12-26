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

async function raw(method, path, body) {
  const r = await fetch(path, {method, cache: "no-store", credentials: "omit", redirect: "error",
    headers: {...(body ? {"Content-Type": "application/json"} : {}), ...(access ? {Authorization: `Bearer ${access}`} : {})}, body: body && JSON.stringify(body)});
  const data = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok) { const d = data?.detail; throw Object.assign(new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map(x => `${x.loc.at(-1)}: ${x.msg}`).join("; ") : `HTTP ${r.status}`), {status: r.status}); }
  return data;
}
let refreshing = null;
async function api(method, path, body) {
  try { return await raw(method, path, body); } catch (e) {
    if (e.status !== 401 || !refreshToken) throw e;
    refreshing ??= raw("POST", "/v1/auth/refresh", {refresh_token: refreshToken}).then(r => { access = r.access_token; refreshToken = r.refresh_token; }).finally(() => refreshing = null);
    try { await refreshing; } catch (f) { if (f.status === 401) signOut(); throw f; }
    return raw(method, path, body);
  }
}
const get = path => api("GET", `/v1/admin/${path}`);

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

// --- Sections ---
let source = null, hours = 1;
const sections = {
  Overview: async () => {
    const o = await get("overview"), r = o.requests_last_hour;
    $("env").textContent = `${o.environment} · ${o.version}`;
    return [el("div", {className: "tiles"},
      tile("Open incidents", o.incidents_open, o.incidents_open ? "See Incidents" : "Nothing is wrong"), tile("Registered accounts", number(o.accounts.registered), `${o.accounts.confirmed} confirmed, ${o.accounts.second_factor} with two-factor`),
      tile("Active accounts", number(o.active_users.day), `today; ${o.active_users.month} in 30 days`), tile("Requests", number(r.total), `last hour; mean ${ms(r.mean_ms)}`), tile("Server errors", number(r.errors), "last hour")),
    el("h2", {}, "Services"), table([["Service", s => s.name], ["Application", s => s.app], ["State", s => state(s.ok, "answering", "down")], ["Checked", s => when(s.at)], ["Response", s => ms(s.latency_ms), "num"], ["Checks passed, 24 h", s => s.checks ? `${s.ok_checks} of ${s.checks}` : "–", "num"]], o.services),
    el("h2", {}, "Backups"), table([["Database", b => b.database], ["Kind", b => b.kind === "drill" ? "restore drill" : "backup"], ["Result", b => result(b)], ["Finished", b => when(b.finished_at)], ["Size", b => bytes(b.bytes), "num"], ["Detail", b => b.detail, "wide"]], o.backups),
    el("h2", {}, "Deployments"), table([["Application", d => d.app], ["Version", d => d.version], ["Result", d => state(d.status === "deployed", "deployed", d.status.replace("_", " "))], ["When", d => when(d.at)]], o.deployments, "No deployment has been recorded."),
    o.email_configured ? null : el("p", {className: "note warn"}, "Email isn't configured: alerts stay in the queue and new accounts can't be confirmed.")];
  },
  Servers: async () => {
    const all = (await get("sources")).filter(s => !s.id.startsWith("db-"));
    if (!all.length) return [el("p", {className: "muted"}, "No machine has reported yet.")];
    source = all.some(s => s.id === source) ? source : all[0].id;
    const named = {"cpu.percent": ["CPU", v => `${v.toFixed(0)}%`], "memory.percent": ["Memory in use", v => `${v.toFixed(0)}%`], "disk.percent": ["Disk in use", v => `${v.toFixed(0)}%`], "load.1m": ["Load, 1 minute", v => v.toFixed(2)], "swap.percent": ["Swap in use", v => `${v.toFixed(0)}%`], "cpu.steal_percent": ["CPU time withheld", v => `${v.toFixed(0)}%`], "db.query_ms": ["Database answer time", v => `${v.toFixed(1)} ms`], "db.connections": ["Connections", v => v.toFixed(0)], "db.size_bytes": ["Size", v => bytes(v)], "db.cache_hit_percent": ["Served from memory", v => `${v.toFixed(0)}%`], "net.received_bytes_per_s": ["Network in", v => `${bytes(v)}/s`], "net.sent_bytes_per_s": ["Network out", v => `${bytes(v)}/s`]};
    const have = Object.keys(all.find(s => s.id === source).latest ?? {}).filter(k => named[k]).sort((a, b) => Object.keys(named).indexOf(a) - Object.keys(named).indexOf(b));
    const data = await Promise.all(have.map(k => get(`metrics?${new URLSearchParams({source, name: k, hours})}`)));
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
    const d = await get("databases"), by = {};
    for (const m of d.latest) (by[m.source] ??= {name: m.source.slice(3), at: m.at})[m.name] = m.value;
    const request = kind => button(kind === "drill" ? "Test a restore now" : "Back up now", async e => { e.target.disabled = true; await api("POST", `/v1/admin/backups/${kind}`); $("fresh").textContent = "Requested; results appear below within a minute."; });
    return [el("h2", {}, "Databases"), table([["Database", b => b.name], ["Size", b => bytes(b["db.size_bytes"]), "num"], ["Connections", b => number(b["db.connections"]), "num"], ["Served from memory", b => b["db.cache_hit_percent"] == null ? "–" : `${b["db.cache_hit_percent"].toFixed(1)}%`, "num"], ["Answer time", b => b["db.query_ms"] == null ? "–" : `${b["db.query_ms"].toFixed(1)} ms`, "num"], ["Deadlocks", b => number(b["db.deadlocks_total"]), "num"], ["Read", b => when(b.at)]], Object.values(by)),
      el("h2", {}, "Backups and restore drills"), el("div", {className: "row"}, request("backup"), request("drill")), el("p", {className: "muted"}, "A drill restores the backup into a scratch database and compares every table with the original."),
      table([["Started", b => when(b.started_at)], ["Database", b => b.database], ["Kind", b => b.kind === "drill" ? "restore drill" : "backup"], ["Result", b => b.finished_at ? result(b) : "running"], ["Size", b => bytes(b.bytes), "num"], ["SHA-256", b => b.sha256 ? el("code", {}, b.sha256) : "–"], ["Detail", b => b.detail, "wide"]], d.backups),
      el("h2", {}, "Independent integrity reports"), table([["Received", r => when(r.received_at)], ["Scenario", r => r.scenario], ["Build", r => r.build], ["Verdict", r => state(r.verdict === "passed", "passed", r.verdict)], ["Record", r => el("code", {}, r.sha256)]], d.integrity, "IntegrityCore hasn't sent a report. The platform works without it.")];
  },
  Incidents: async () => [table([["Opened", i => when(i.opened_at)], ["Severity", i => el("span", {className: i.resolved_at ? "muted" : i.severity === "critical" ? "bad" : "warn"}, i.severity)], ["What", i => el("div", {}, el("strong", {}, i.title), el("div", {className: "muted"}, i.detail)), "wide"],
    ["State", i => i.resolved_at ? el("span", {}, "resolved ", when(i.resolved_at)) : i.acknowledged_at ? "acknowledged" : button("Acknowledge", async () => { await api("POST", `/v1/admin/incidents/${i.id}/acknowledge`); show(); })],
    ["Email", i => i.notified_at ? el("span", {}, "sent ", when(i.notified_at)) : i.notification_error ? `failing: ${i.notification_error}` : "queued"]], await get("incidents"), "No incident has been recorded.")],
  Security: async () => {
    const s = await get("security");
    return [el("h2", {}, "Security events"), table([["When", e => when(e.at)], ["Event", e => e.kind.replaceAll("_", " ")], ["Account", e => e.user_id ? el("code", {}, e.user_id.slice(0, 8)) : "–"], ["Client", e => e.client ? el("code", {}, e.client) : "–"], ["Detail", e => Object.keys(e.detail).length ? el("code", {}, JSON.stringify(e.detail)) : "–", "wide"]], s.events), el("p", {className: "muted"}, "Clients are keyed hashes: the same client has the same code, but the address isn't stored."),
      el("h2", {}, "Administrator actions"), table([["When", a => when(a.at)], ["By", a => a.actor === "console" ? "server console" : el("code", {}, a.actor.slice(0, 8))], ["Action", a => a.action], ["Target", a => a.target ? el("code", {}, a.target) : "–"], ["Detail", a => Object.keys(a.detail).length ? el("code", {}, JSON.stringify(a.detail)) : "–", "wide"]], s.audit)];
  },
  Logs: async () => {
    const l = await get("logs");
    return [el("h2", {}, "Errors"), table([["When", e => when(e.at)], ["Application", e => e.app], ["Level", e => e.level], ["Message", e => e.message, "wide"], ["Trace", e => e.trace_id ? el("code", {}, e.trace_id) : "–"]], l.errors, "No errors in the last 30 days."),
      el("h2", {}, "Requests, last 24 hours"), table([["Route", r => el("code", {}, r.route)], ["Count", r => number(r.count), "num"], ["Refused", r => number(r.refused ?? 0), "num"], ["Failed", r => number(r.failed ?? 0), "num"], ["Mean", r => ms(r.mean_ms), "num"], ["Slowest", r => ms(r.max_ms), "num"]], l.requests)];
  },
  Cloud: async () => {
    const c = await get("cloud"), now = c.costs[0];
    if (!c.status.startsWith("connected")) return [el("p", {className: "note"}, el("strong", {}, `Azure: ${c.status}. `), "Resources and costs appear only when they come from Azure itself; nothing is estimated here."), ...(c.resources.length ? [table([["Name", r => r.name], ["Last seen", r => when(r.seen_at)]], c.resources)] : [])];
    return [now ? null : el("p", {className: "note warn"}, "Azure doesn't give this subscription's costs to programs. See them at portal.azure.com, Education, Overview; the figures there can be a day late."), el("div", {className: "tiles"}, tile("Used this month", now ? `${Number(now.amount).toFixed(2)} ${now.currency}` : "–", now ? `as Azure reported it ${ago(now.at)}` : ""), tile("Own monthly limit", c.budget ? Number(c.budget).toFixed(2) : "not set", "alerts at 50% and 80%"), tile("Resources", c.resources.length)),
      ...(now ? [el("h2", {}, "By service"), table([["Service", r => r[0]], ["Cost", r => Number(r[1]).toFixed(2), "num"]], Object.entries(now.by_service).sort((a, b) => b[1] - a[1]))] : []),
      el("h2", {}, "Inventory"), table([["Name", r => r.name], ["Type", r => r.type], ["Region", r => r.location], ["Last seen", r => when(r.seen_at)]], c.resources)];
  },
  Applications: async () => {
    const a = await get("apps");
    const flag = f => ask(f.key ? `Flag ${f.key}` : "New flag", [...(f.key ? [] : [{name: "app", label: "Application"}, {name: "key", label: "Name (lower case, digits, _)"}]), {name: "enabled", label: "On", type: "checkbox", value: f.enabled}, {name: "rollout", label: "Percent of installs", type: "number", value: f.rollout ?? 100}, {name: "min_version", label: "From version", value: f.min_version ?? "0.0.0"}, {name: "description", label: "Purpose", value: f.description, optional: true}], "Save",
      v => api("PUT", `/v1/admin/apps/${encodeURIComponent(f.app ?? v.app)}/flags/${encodeURIComponent(f.key ?? v.key)}`, {enabled: v.enabled, rollout: +v.rollout, min_version: v.min_version, description: v.description}));
    return [table([["Application", x => x.name], ["Sync", x => ({none: "not used", encrypted: "end-to-end encrypted", plain: "on"})[x.sync_mode]], ["Oldest supported", x => x.min_version], ["Latest", x => x.latest_version], ["Configuration", x => el("code", {}, JSON.stringify(x.config)), "wide"],
      ["", x => button("Edit", () => ask(x.name, [{name: "min_version", label: "Oldest supported version", value: x.min_version}, {name: "latest_version", label: "Latest version", value: x.latest_version}, {name: "config", label: "Configuration (JSON; public)", type: "area", value: JSON.stringify(x.config, null, 1)}], "Save", v => { let config; try { config = JSON.parse(v.config); } catch { throw new Error("The configuration isn't valid JSON."); } return api("PUT", `/v1/admin/apps/${x.id}`, {...v, config}); }))]], a.apps),
      el("h2", {}, "Feature flags"), el("div", {className: "row"}, button("New flag", () => flag({}))), table([["Application", f => f.app], ["Flag", f => el("code", {}, f.key)], ["State", f => f.enabled ? el("span", {className: "good"}, `✓ on for ${f.rollout}%`) : el("span", {className: "muted"}, "off")], ["From version", f => f.min_version], ["Purpose", f => f.description, "wide"], ["", f => button("Edit", () => flag(f))]], a.flags),
      el("h2", {}, "Application credentials"), el("div", {className: "row"}, button("New credential", () => ask("New credential", [{name: "app", label: "Application"}, {name: "label", label: "Label"}, {name: "scopes", label: "Scopes, separated by commas: metrics, errors, integrity, deployments, verify"}], "Create", async v => {
        const r = await api("POST", "/v1/admin/credentials", {app: v.app, label: v.label, scopes: v.scopes.split(",").map(s => s.trim()).filter(Boolean)});
        return el("div", {}, el("h1", {}, "Copy it now"), el("p", {}, "It is shown once; only a hash is kept."), el("p", {}, el("code", {}, r.secret)), button("Done", () => { $("dialog").replaceChildren(); $("dialog").close(); show(); })); }))),
      table([["Application", c => c.app], ["Label", c => c.label], ["Scopes", c => c.scopes.join(", ")], ["Last used", c => when(c.last_used_at)], ["", c => c.revoked_at ? el("span", {className: "muted"}, "revoked") : button("Revoke", () => ask(`Revoke ${c.label}?`, [], "Revoke", () => api("DELETE", `/v1/admin/credentials/${c.id}`)))]], a.credentials)];
  },
  Accounts: async () => {
    const [list, s] = await Promise.all([get("accounts"), get("settings")]);
    const act = (u, action, text) => button(text, () => ask(`${text}: ${u.email}`, [{name: "reason", label: "Reason (kept in the audit log)"}], text, v => api("POST", `/v1/admin/accounts/${u.id}/${action}`, v)));
    return [el("div", {className: "row"}, el("span", {}, `New accounts: ${s.registration_open ? "open" : "closed"}.`), s.maintenance_notice ? el("span", {}, `Notice shown in applications: “${s.maintenance_notice}”`) : null,
      button("Change", () => ask("Registration and notice", [{name: "registration_open", label: "Accept new accounts", type: "checkbox", value: s.registration_open}, {name: "maintenance_notice", label: "Notice shown in applications", value: s.maintenance_notice, optional: true}], "Save", v => api("PUT", "/v1/admin/settings", v)))),
    el("h2", {}, "Accounts"), table([["Account", u => u.email], ["Role", u => u.role], ["Confirmed", u => u.confirmed ? "yes" : "no"], ["Two-factor", u => u.mfa_enabled ? "on" : "off"], ["Created", u => when(u.created_at)], ["Last seen", u => when(u.last_seen)], ["State", u => u.disabled_at ? el("span", {className: "bad"}, "✕ suspended") : "active"],
      ["", u => u.role === "admin" ? null : el("div", {className: "row"}, act(u, "sign-out", "Sign out"), u.disabled_at ? act(u, "reinstate", "Reinstate") : act(u, "suspend", "Suspend"))]], list)];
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
$("out").addEventListener("click", async () => { try { await api("POST", "/v1/auth/logout"); } catch { /* the session ends by itself */ } signOut(); });

function signOut(message = "") {
  access = refreshToken = null; generation++; clearTimeout(timer);
  $("bar").hidden = true; if ($("dialog").open) $("dialog").close(); delete $("main").dataset.section;
  signIn(message);
}
function field(label, props) { return el("label", {}, label, el("input", {required: true, ...props})); }
function signIn(message = "", good = false) {
  const error = el("p", {className: good ? "good" : "bad", role: "alert"}, message), second = field("Code from your authenticator, or a recovery code", {name: "second_factor", required: false, autocomplete: "one-time-code"});
  second.hidden = true;
  $("main").replaceChildren(el("form", {className: "sign panel", onsubmit: async e => {
    e.preventDefault(); error.textContent = ""; error.className = "bad";
    const body = {...Object.fromEntries(new FormData(e.target)), device_name: "Management portal"};
    try {
      const r = await raw("POST", "/v1/auth/login", body);
      if (r.second_factor_required) { second.hidden = false; second.querySelector("input").focus(); return; }
      access = r.access_token; refreshToken = r.refresh_token;
      const me = await api("GET", "/v1/me");
      if (me.role !== "admin") return signOut("This account isn't an administrator.");
      me.mfa_enabled ? enter() : enrol(body.password);
    } catch (x) { error.textContent = x.message; }
  }}, el("h1", {}, "Personal Cloud"), field("Email", {name: "email", type: "email", autocomplete: "username"}), field("Password", {name: "password", type: "password", autocomplete: "current-password"}), second, error, el("button", {className: "main"}, "Sign in"), el("button", {type: "button", className: "quiet", onclick: choosePassword}, "I have a setup or reset code")));
}
function choosePassword() {
  const error = el("p", {className: "bad", role: "alert"});
  $("main").replaceChildren(el("form", {className: "sign panel", onsubmit: async e => {
    e.preventDefault(); error.textContent = "";
    const f = Object.fromEntries(new FormData(e.target));
    if (f.password !== f.again) { error.textContent = "The passwords don't match."; return; }
    try { await raw("POST", "/v1/auth/reset", {email: f.email, code: f.code, password: f.password}); signIn("Password set. Sign in.", true); } catch (x) { error.textContent = x.message; }
  }}, el("h1", {}, "Choose a password"), field("Email", {name: "email", type: "email", autocomplete: "username"}), field("Eight-digit code", {name: "code", inputMode: "numeric", pattern: "\\d{8}", autocomplete: "one-time-code"}),
  field("New password, at least 12 characters", {name: "password", type: "password", minLength: 12, autocomplete: "new-password"}), field("Again", {name: "again", type: "password", autocomplete: "new-password"}), error,
  el("div", {className: "row"}, el("button", {className: "main"}, "Set password"), el("button", {type: "button", onclick: () => signIn()}, "Back"))));
}
async function enrol(password) {
  const s = await api("POST", "/v1/me/mfa/setup", {password}), error = el("p", {className: "bad", role: "alert"});
  $("main").replaceChildren(el("form", {className: "sign panel", onsubmit: async e => {
    e.preventDefault();
    try {
      const r = await api("POST", "/v1/me/mfa/confirm", {code: new FormData(e.target).get("code")});
      $("main").replaceChildren(el("div", {className: "sign panel"}, el("h1", {}, "Keep these recovery codes"), el("p", {}, "Each works once if you lose your authenticator. They won't be shown again."), el("ol", {className: "codes"}, r.recovery_codes.map(c => el("li", {}, c))), el("button", {className: "main", onclick: enter}, "I've saved them")));
    } catch (x) { error.textContent = x.message; }
  }}, el("h1", {}, "Set up two-factor"), el("p", {}, "Administration needs a second factor. Add this key to your authenticator app, then enter its code."), el("p", {}, el("code", {}, s.secret.match(/.{1,4}/g).join(" "))), field("Six-digit code", {name: "code", inputMode: "numeric", pattern: "\\d{6}", autocomplete: "one-time-code"}), error, el("button", {className: "main"}, "Turn on")));
}
function enter() {
  $("bar").hidden = false;
  $("nav").replaceChildren(...Object.keys(sections).map(n => el("a", {href: `#${n}`}, n)));
  show();
}
signIn();
