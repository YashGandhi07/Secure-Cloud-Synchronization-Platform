// The notes application on this computer: node examples/notes/serve.mjs [port]   (npm and a build step aren't needed)
// Uses the local stack; with CLOUD_URL and CLOUD_KEY (the publishable key) another project.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { stripTypeScriptTypes } from "node:module";

const here = import.meta.dirname, port = Number(process.argv[2] ?? 8100);
let cloud = { url: process.env.CLOUD_URL, key: process.env.CLOUD_KEY };
if (!cloud.url) {
  const s = JSON.parse(execFileSync(`${here}/../../scripts/supabase.sh`, ["status", "-o", "json"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }));
  cloud = { url: s.API_URL, key: s.PUBLISHABLE_KEY ?? s.ANON_KEY };
}
const files = {
  "/": ["text/html", () => readFileSync(`${here}/index.html`)],
  "/notes.css": ["text/css", () => readFileSync(`${here}/notes.css`)],
  "/notes.js": ["text/javascript", () => readFileSync(`${here}/notes.js`)],
  "/personal-cloud.js": ["text/javascript", () => stripTypeScriptTypes(readFileSync(`${here}/../../clients/typescript/personal-cloud.ts`, "utf8"))],
  "/cloud.json": ["application/json", () => JSON.stringify(cloud)],
};
const policy = `default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' ${cloud.url} ${cloud.url.replace(/^http/, "ws")}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`;
createServer((q, r) => {
  const f = files[q.url.split("?")[0]];
  if (!f || q.headers.host !== `127.0.0.1:${port}`) return r.writeHead(404).end();
  r.writeHead(200, { "Content-Type": `${f[0]}; charset=utf-8`, "Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store" }).end(f[1]());
}).listen(port, "127.0.0.1", () => console.log(`http://127.0.0.1:${port}   and as a second device   http://127.0.0.1:${port}/?device=2`));
