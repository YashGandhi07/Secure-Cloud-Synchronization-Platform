// PUT /files/<app>/<sha256>: one piece of a file, named by the hash of the bytes sent (where devices encrypt: of the ciphertext).
// The server checks the hash itself. Sending it twice is harmless, so an interrupted upload simply starts again.
import { body, person, Refused, serve, sha256, store, token } from "../_shared/server.ts";

const MOST = 4 * 1024 * 1024;

serve("files", async (req, [app, name]) => {
  if (req.method !== "PUT" || !app || !name) throw new Refused(404, "Nothing here.");
  const who = token(req), size = Number(req.headers.get("content-length"));
  if (!Number.isInteger(size) || size < 1) throw new Refused(411, "Say how long the contents are.");
  if (size > MOST) throw new Refused(413, "A piece has at most 4 MB.");
  const rpc = async (f: string, args: unknown) => { const r = await person(who, `/rest/v1/rpc/${f}`, "POST", args); return r.status === 204 ? null : r.json(); };
  const place = await rpc("file_begin", { app, sha256: name, bytes: size });      // checks the person, consent and space first
  if (place.stored) return { route: "put", answer: { stored: false } };
  const data = await body(req, MOST);
  if (data.length !== size || await sha256(data) !== name) throw new Refused(422, "The contents don't match their hash.");
  if (place.mode === "encrypted") {
    let readable = true;
    try { new TextDecoder("utf-8", { fatal: true }).decode(data); } catch { readable = false; }
    if (readable) throw new Refused(422, "This application only accepts data encrypted on the device.");
  }
  await store(place.path, data);
  await rpc("file_done", { app, sha256: name });
  return { route: "put", answer: { stored: true }, status: 201 };
});
