// The notes application on this computer: node examples/notes/serve.mjs [port]   (npm and a build step aren't needed)
// or as files for a web host: node examples/notes/serve.mjs build FOLDER
// Uses the local stack; with CLOUD_URL and CLOUD_KEY (the publishable key) another project.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { stripTypeScriptTypes } from "node:module";

const here = import.meta.dirname, folder = process.argv[2] === "build" && process.argv[3], port = Number(process.argv[2] ?? 8100);
let cloud = { url: process.env.CLOUD_URL, key: process.env.CLOUD_KEY };
if (!cloud.url) {
  const s = JSON.parse(execFileSync(`${here}/../../scripts/supabase.sh`, ["status", "-o", "json"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }));
  cloud = { url: s.API_URL, key: s.PUBLISHABLE_KEY ?? s.ANON_KEY };
}
const files = {
  "/": ["text/html", () => readFileSync(`${here}/index.html`)],
  "/privacy": ["text/html", () => readFileSync(`${here}/privacy.html`)],
  "/notes.css": ["text/css", () => readFileSync(`${here}/notes.css`)],
  "/notes.js": ["text/javascript", () => readFileSync(`${here}/notes.js`)],
  "/personal-cloud.js": ["text/javascript", () => stripTypeScriptTypes(readFileSync(`${here}/../../clients/typescript/personal-cloud.ts`, "utf8"))],
  "/cloud.json": ["application/json", () => JSON.stringify(cloud)],
};
const policy = `default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' ${cloud.url} ${cloud.url.replace(/^http/, "ws")}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`;
const headers = { "Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex", "Cache-Control": "no-store" };
if (folder) {
  if (!cloud.url.startsWith("https://")) throw new Error("set CLOUD_URL and CLOUD_KEY to the live project's address and publishable key");
  if (!/^sb_publishable_/.test(cloud.key ?? "")) throw new Error("CLOUD_KEY must be the publishable key: everybody can read it");
  mkdirSync(folder, { recursive: true });
  for (const [path, [, read]] of Object.entries(files)) writeFileSync(`${folder}/${{ "/": "index.html", "/privacy": "privacy.html" }[path] ?? path.slice(1)}`, read());
  writeFileSync(`${folder}/vercel.json`, JSON.stringify({ framework: null, buildCommand: null, installCommand: null, outputDirectory: ".", cleanUrls: true, headers: [{ source: "/(.*)", headers: Object.entries({ ...headers, "Strict-Transport-Security": "max-age=63072000" }).map(([key, value]) => ({ key, value })) }] }, null, 1));
  console.log(`written to ${folder}`);
} else createServer((q, r) => {
  const f = files[q.url.split("?")[0]];
  if (!f || q.headers.host !== `127.0.0.1:${port}`) return r.writeHead(404).end();
  r.writeHead(200, { "Content-Type": `${f[0]}; charset=utf-8`, ...headers }).end(f[1]());
}).listen(port, "127.0.0.1", () => console.log(`http://127.0.0.1:${port}   and as a second device   http://127.0.0.1:${port}/?device=2`));
