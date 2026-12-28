// A complete small application on top of the TypeScript client: notes that work offline and follow you to other devices.
import { BrowserStore, Cloud, CloudError, merge } from "./personal-cloud.js";

const $ = (id) => document.getElementById(id);
const NOTICE = "beta-1";                                                             // the version of privacy.html people agree to
const device = new URLSearchParams(location.search).get("device") ?? "1";          // ?device=2 plays a second device in the same browser
const { url, key } = await (await fetch("cloud.json")).json();

// One tab at a time may use this device's data; a second one waits here until the first is closed.
$("state").textContent = "Open in another tab";
await new Promise((ready) => navigator.locks.request(`notes-${device}`, () => { ready(); return new Promise(() => {}); }));

// Two devices rewrote the same text while apart: keep both, one above the other. Everything else merges as usual.
function mergeNotes(base, mine, theirs) {
  const both = merge(base, mine, theirs), before = base?.text ?? "";
  if (mine.text !== theirs.text && mine.text !== before && theirs.text !== before) both.text = `${mine.text}\n\n--- written on another device ---\n${theirs.text}`;
  return both;
}
const cloud = await Cloud.open(url, key, "notes", new BrowserStore(`notes-${device}`), { merge: mergeNotes });
let backedUp = null, problem = "", ended = false, looking = 0;

async function state() {
  const waiting = cloud.pending(), count = cloud.names().length;
  $("account").hidden = cloud.signedIn && !ended;
  $("others").hidden = $("account").hidden;
  $("signed").hidden = !cloud.signedIn;
  $("state").textContent = !cloud.signedIn ? "Saved on this device only"
    : problem ? `Saved on this device. ${problem}`
    : waiting ? `${waiting} of ${count} waiting to be sent`
    : `On the server${backedUp ? `; last tested backup ${backedUp.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}` : "; not in a backup yet"}`;
}

function show() {
  const focused = document.activeElement?.dataset.name;
  $("notes").replaceChildren(...cloud.names().map((name) => {
    const li = document.createElement("li"), title = document.createElement("h2"), remove = document.createElement("button"), text = document.createElement("textarea");
    title.textContent = name;                                                      // textContent, never innerHTML: notes are other devices' input
    remove.textContent = "Delete";
    remove.className = "quiet";
    remove.setAttribute("aria-label", `Delete ${name}`);
    remove.onclick = async () => { await cloud.delete(name); show(); };
    text.dataset.name = name;
    text.setAttribute("aria-label", name);
    text.value = cloud.get(name).text ?? "";
    text.onchange = async () => { await cloud.put(name, { ...cloud.get(name), text: text.value }); state(); };
    li.append(title, remove, text);
    return li;
  }));
  if (focused) document.querySelector(`[data-name="${CSS.escape(focused)}"]`)?.focus();
  state();
}

function start() {
  cloud.start(() => { problem = ""; show(); }, (e) => { ended = e.status === 401; problem = ended ? "Sign in again to sync." : e.message; state(); });
  const look = async () => { try { backedUp = await cloud.backedUpUntil(); problem = ""; } catch { /* the sync loop reports it */ } state(); };
  look();
  looking ||= setInterval(look, 60000);
}

$("add").onsubmit = async (e) => {
  e.preventDefault();
  if (cloud.get($("title").value) === undefined) await cloud.put($("title").value, { text: "" });
  $("title").value = "";
  show();
};
$("account").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  $("problem").textContent = "";
  try {
    if (!await cloud.signIn(f.get("email"), f.get("password"), f.get("code"))) {
      $("code").hidden = false;
      $("problem").textContent = "Enter the code from your authenticator.";
      return;
    }
    await begin(e.target);
  } catch (x) { if (!(x instanceof CloudError)) throw x; $("problem").textContent = x.message; }
  state();
};
async function begin(form) {
  ended = false;
  problem = "";
  await cloud.allowSync(NOTICE);
  form.reset();
  start();
}
// The other forms: each says below its button what went wrong, or what it did.
function handle(id, run) {
  $(id).onsubmit = async (e) => {
    e.preventDefault();
    const button = e.target.querySelector("button"), say = e.target.querySelector(".problem");
    button.disabled = true;
    say.textContent = "";
    try { const done = await run(Object.fromEntries(new FormData(e.target)), e.target); say.textContent = done ?? ""; say.classList.toggle("done", !!done); } catch (x) { if (!(x instanceof CloudError)) throw x; say.textContent = x.message; say.classList.remove("done"); } finally { button.disabled = false; }
    state();
  };
}
async function withCode(what, body) {
  let r;
  try { r = await fetch(`${url}/functions/v1/account/${what}`, { method: "POST", headers: { apikey: key, "Content-Type": "application/json" }, body: JSON.stringify(body) }); } catch { throw new CloudError(0, "No connection."); }
  if (!r.ok) throw new CloudError(r.status, (await r.json().catch(() => ({}))).message ?? "That didn't work.");
}
handle("join", async (f, form) => {
  await withCode("join", { code: f.code, email: f.email, password: f.password, adult: f.adult === "on", notice: NOTICE });
  await cloud.signIn(f.email, f.password);
  await begin(form);
});
handle("reset", async (f, form) => {
  await withCode("reset", { code: f.code, password: f.password });
  form.reset();
  return "Your password is changed. Sign in with it.";
});
handle("feedback", async (f, form) => {
  await cloud.rpc("feedback_send", { app: "notes", kind: f.kind, message: f.message });
  form.reset();
  return "Thank you. It has arrived.";
});
handle("delete", async (f, form) => {
  await cloud.deleteAccount(f.password);
  form.reset();
});
handle("erase", async (f, form) => {
  if (cloud.signedIn) await cloud.signOut();
  await cloud.eraseDevice();
  form.reset();
  show();
});
$("export").onclick = async () => {
  try {
    const all = await cloud.rpc("export_me"), text = (b64) => JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))));
    for (const i of all.items) if (i.app === "notes") i.body = text(i.body);           // readable, not as it travels
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(all, null, 1)], { type: "application/json" }));
    a.download = "my-notes-data.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  } catch (x) { if (!(x instanceof CloudError)) throw x; problem = x.message; state(); }
};
$("out").onclick = async () => { await cloud.signOut().catch((x) => { problem = x.message; }); state(); };
$("off").onclick = async () => { cloud.stop(); await cloud.stopSync(); await cloud.signOut(); state(); };

show();
if (cloud.signedIn) start();
