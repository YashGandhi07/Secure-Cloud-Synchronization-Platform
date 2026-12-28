// Draws the diagrams and charts: npm install --no-save playwright mermaid && node docs/assets/make.mjs   (the numbers are those of docs/BENCHMARKS.md)
import { fileURLToPath } from "node:url";
import { bars, blue, card, gray, open } from "./style.mjs";

const here = fileURLToPath(new URL(".", import.meta.url)), browser = await open();
const diagram = (name, title, sub, source) => card(browser, `${here}diagrams/${name}.png`, { title, sub, source, mermaid: `${here}diagrams/${name}.mmd` });
await diagram("architecture", "Architecture", "There is no server of our own: the rules are database functions, because everything that reaches the data passes through them.");
await diagram("sync", "How a change reaches another device", "First the normal case, then two devices that changed the same item while apart.");
await diagram("backup", "Backup and recovery", "A backup counts only after it has been restored and compared.");
await diagram("database", "Database of synchronisation", "7 of the 33 tables of schema cloud, with their real columns. The others hold accounts, the beta, monitoring and operations.",
  "Generated from the database by docs/assets/schema.py. The links from blobs and sync_heads to apps are left out.");

const latency = [["Push", [["P50", 44], ["P95", 105], ["P99", 133]]], ["Pull", [["P50", 44], ["P95", 71], ["P99", 105]]]];
await card(browser, here + "charts/latency.png", { title: "Response time of the hosted project", sub: "Milliseconds, 100 devices of 10 made-up people at once for 40 seconds, 27 December 2026",
  body: latency.map(([n, v]) => `<div style="font-weight:600;margin:6px 0">${n}</div>` + bars(v.map(([label, value]) => ({ label, value, text: `${value} ms`, color: blue })), { max: 140, label: 90, row: 38 })).join(""),
  source: "1,568 requests, all answered; the slowest took 1,390 ms. No confirmed change was lost. Supabase Free plan, Canada measured with scripts/load.py" });
const accidents = [["Requests that never left the device", 22032], ["Answers lost on the way back", 19660], ["Crashes of a device", 11705], ["Requests delivered late", 9393], ["Edits during a push", 6024], ["Crashes while receiving", 5257], ["Requests delivered twice", 3928]];
await card(browser, here + "charts/accidents.png", { title: "Accidents that lost no change", sub: "Injected in 10,000 random histories of several devices with 155,882 edits. Histories that ended with a lost or mixed change: 0",
  body: bars(accidents.map(([label, value]) => ({ label, value, text: value.toLocaleString("en"), color: gray })), { row: 38 }),
  source: "tests/scenarios.py --count 10000 --first 60000; each history can be repeated by its number" });
await browser.close();
