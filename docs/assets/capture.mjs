// Screenshots of the portal and the recording of two devices, from the local stack with made-up accounts only.
// scripts/dev.sh up; scripts/dev.sh portal; node examples/notes/serve.mjs; then: npm install --no-save playwright && node docs/assets/capture.mjs
import { execFileSync, spawn } from "node:child_process";
import { createHmac, randomBytes } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { open } from "./style.mjs";

const here = fileURLToPath(new URL(".", import.meta.url)), root = here + "../../", python = root + ".venv/bin/python", sleep = ms => new Promise(r => setTimeout(r, ms));
const account = (...args) => execFileSync(python, [root + "scripts/local-account.py", ...args], { encoding: "utf8" }).trim().split(" ");   // refuses any project but the local one
function totp(secret) {
  const bits = [...secret.replace(/\s/g, "")].map(c => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join(""), time = Buffer.alloc(8);
  time.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const h = createHmac("sha1", Buffer.from(bits.match(/.{8}/g).map(b => parseInt(b, 2)))).update(time).digest(), at = h[19] & 15;
  return String((h.readUInt32BE(at) & 0x7fffffff) % 1e6).padStart(6, "0");
}
const browser = await open(), tag = randomBytes(3).toString("hex"), seconds = Number(process.argv[2] ?? 200);   // of load behind the portal; 0: only the recording

// --- Two devices of one person ---
const [email, password] = account(`ana${tag}`), size = { width: 620, height: 530 };
const devices = await Promise.all(["1", "2"].map(async d => {
  const context = await browser.newContext({ viewport: size, deviceScaleFactor: 1.5, colorScheme: "light" }), page = await context.newPage();
  await page.goto(`http://127.0.0.1:8100/?device=${d}`);
  await page.fill("#account [name=email]", email); await page.fill("#account [name=password]", password); await page.check("#account [name=agree]");
  await page.click("#account button"); await page.waitForSelector("#signed:not([hidden])");
  await page.addStyleTag({ content: "#signed,footer,#device{display:none!important}" }).catch(() => {});
  await page.evaluate(() => { for (const s of ["#signed", "#device", "footer"]) document.querySelector(s).style.setProperty("display", "none", "important"); });
  return { context, page };
}));
const [laptop, phone] = devices.map(d => d.page), frames = mkdtempSync(`${tmpdir()}/frames-`), list = [];
let recording = true, caption = "";
const stage = await (await browser.newContext({ viewport: { width: 1280, height: 640 } })).newPage();
await stage.setContent(`<style>body{margin:0;background:#f1f1f1;font:15px -apple-system,sans-serif;color:#191919}div{display:grid;grid-template-columns:620px 620px;gap:0 14px;padding:12px 13px}b{padding:4px 2px 8px}b span{float:right;font-weight:600}img{width:620px;height:530px;border:1px solid #c2c2c2;border-radius:8px;background:#fff}p{grid-column:1/3;text-align:center;margin:14px 0 0;font-size:19px;font-weight:600}</style>
  <div><b>Device 1 <span id="n0"></span></b><b>Device 2 <span id="n1"></span></b><img id="i0"><img id="i1"><p id="c"></p></div>`);
let offline = false;
const film = (async () => {                                                            // real time: each frame keeps the moment it was taken
  while (recording) {
    const at = Date.now(), shots = (await Promise.all([laptop, phone].map(p => p.screenshot({ type: "jpeg", quality: 90, caret: "initial" })))).map(b => `data:image/jpeg;base64,${b.toString("base64")}`);
    await stage.evaluate(async ([shots, caption, offline]) => { shots.forEach((s, i) => { document.getElementById(`i${i}`).src = s; }); c.textContent = caption; n1.textContent = offline ? "✕ offline" : "✓ online"; n0.textContent = "✓ online"; n1.style.color = offline ? "#c22b2c" : "#006c10"; n0.style.color = "#006c10"; await Promise.all([i0.decode(), i1.decode()]); }, [shots, caption, offline]);
    const file = `${frames}/${String(list.length).padStart(4, "0")}.png`;
    await stage.screenshot({ path: file }); list.push([file, at]);
  }
})();
const type = async (page, name, text) => { const box = page.locator(`[data-name="${name}"]`); await box.click(); await box.press("End"); await box.pressSequentially(text, { delay: 45 }); await box.blur(); };
await sleep(600);
caption = "A note is written on device 1 …";
await laptop.fill("#title", ""); await laptop.locator("#title").pressSequentially("Trip to Tobermory", { delay: 45 }); await laptop.click("#add button");
await phone.waitForSelector('[data-name="Trip to Tobermory"]'); await type(laptop, "Trip to Tobermory", "Ferry at 13:30, book the tent site");
caption = "… and appears on device 2"; await sleep(2200);
await devices[1].context.setOffline(true); offline = true; caption = "Device 2 loses its connection. Both keep writing";
await phone.locator("#title").pressSequentially("Packing list", { delay: 45 }); await phone.click("#add button"); await type(phone, "Packing list", "Stove, headlamp, map");
await type(laptop, "Trip to Tobermory", ", bring cash"); await type(phone, "Trip to Tobermory", " for two nights"); await sleep(1500);
await devices[1].context.setOffline(false); offline = false; caption = "Back online: nothing is lost, and the double edit is kept from both";
await laptop.waitForSelector('[data-name="Packing list"]', { timeout: 40000 }); await sleep(3800);
recording = false; await film;
writeFileSync(`${frames}/list.txt`, list.map(([f, at], i) => `file '${f}'\nduration ${((list[i + 1]?.[1] ?? at + 1500) - at) / 1000}`).join("\n"));
const ff = (...a) => execFileSync("ffmpeg", ["-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", `${frames}/list.txt`, ...a]);
ff("-vf", "fps=8,scale=1000:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=none", here + "demo/two-devices.gif");
ff("-vf", "fps=25,format=yuv420p", "-c:v", "libx264", "-crf", "24", here + "demo/two-devices.mp4");
rmSync(frames, { recursive: true });

if (!seconds) { await browser.close(); process.exit(); }

// --- The portal, while thirty devices of ten made-up people work ---
const [boss, secret] = account(`operator${tag}`, "admin"), load = spawn(python, [root + "scripts/load.py", "--local", "--devices", "30", "--people", "10", "--seconds", String(seconds)], { stdio: "inherit" });
const portal = await (await browser.newContext({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 2, colorScheme: "light" })).newPage();
await portal.goto("http://127.0.0.1:8099/");
await portal.fill("[name=email]", boss); await portal.fill("[name=password]", secret); await portal.click("button.main");
await portal.waitForSelector("text=Set up two-factor"); await portal.fill("[name=code]", totp(await portal.locator("main code").first().innerText())); await portal.click("button.main");
await portal.click("text=I've saved them"); await portal.waitForSelector("nav a");
const { secret: token } = await portal.evaluate(() => change("credential.create", { app: "platform", label: "local backup", scopes: ["backup"] }));   // a real backup, so the page has one to show
const stack = JSON.parse(execFileSync(root + "scripts/supabase.sh", ["status", "-o", "json"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] })), copies = mkdtempSync(`${tmpdir()}/copies-`);
execFileSync(python, [root + "backup/cloud_backup.py", "backup", copies], { stdio: "inherit", env: { ...process.env, SOURCE_DB_URL: stack.DB_URL, API_URL: stack.API_URL + "/functions/v1/api", BACKUP_TOKEN: token, BACKUP_KEY: randomBytes(32).toString("base64") } });
rmSync(copies, { recursive: true });
await sleep(1000 * (seconds - 40));
for (const name of ["Overview", "Servers", "Sync", "Beta", "Security"]) {
  await portal.click(`nav a:text-is("${name}")`); await sleep(1800);
  await portal.screenshot({ path: `${here}screenshots/portal-${name.toLowerCase()}.png` });
}
load.kill("SIGINT");

// --- The published page, with notes that stay in this browser ---
const live = await (await browser.newContext({ viewport: { width: 760, height: 860 }, deviceScaleFactor: 2, colorScheme: "light" })).newPage();
await live.goto("https://yash-notes-beta.vercel.app/");
for (const [title, text] of [["Trip to Tobermory", "Ferry at 13:30, book the tent site"], ["Packing list", "Stove, headlamp, map"]]) {
  await live.fill("#title", title); await live.click("#add button"); await live.fill(`[data-name="${title}"]`, text); await live.locator(`[data-name="${title}"]`).blur();
}
await sleep(500);
await live.screenshot({ path: here + "screenshots/notes-live.png" });
await live.goto("https://yash-notes-beta.vercel.app/privacy"); await live.screenshot({ path: here + "screenshots/notes-privacy.png" });
await browser.close();
