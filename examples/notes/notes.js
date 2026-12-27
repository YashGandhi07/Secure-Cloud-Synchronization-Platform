// A complete small application on top of the TypeScript client: notes that work offline and follow you to other devices.
import { BrowserStore, Cloud, CloudError, merge } from "./personal-cloud.js";

const $ = (id) => document.getElementById(id);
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
  $("signed").hidden = !cloud.signedIn;
  $("state").textContent = !cloud.signedIn ? "Saved on this device only"
    : problem ? `Saved on this device. ${problem}`
    : waiting ? `${waiting} of ${count} waiting to be sent`
    : `On your server${backedUp ? `; last tested backup ${backedUp.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}` : "; not in a backup yet"}`;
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
  const f = new FormData(e.target), fresh = e.submitter.value === "new";
  $("problem").textContent = "";
  try {
    const ok = fresh ? await cloud.createAccount(f.get("email"), f.get("password")) : await cloud.signIn(f.get("email"), f.get("password"), f.get("code"));
    if (!ok) {
      if (!fresh) $("code").hidden = false;
      $("problem").textContent = fresh ? "Open the link in the email we sent you, then sign in." : "Enter the code from your authenticator.";
      return;
    }
    ended = false;
    problem = "";
    await cloud.allowSync("notes-1");
    e.target.reset();
    start();
  } catch (x) { if (!(x instanceof CloudError)) throw x; $("problem").textContent = x.message; }
  state();
};
$("out").onclick = async () => { await cloud.signOut().catch((x) => { problem = x.message; }); state(); };
$("off").onclick = async () => { cloud.stop(); await cloud.stopSync(); await cloud.signOut(); state(); };

show();
if (cloud.signedIn) start();
