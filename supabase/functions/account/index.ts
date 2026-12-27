// What a person may do to their own account, but only the server can carry out.
import { call, json, person, Refused, serve, server, token } from "../_shared/server.ts";

serve("account", async (req, path) => {
  // POST /account/join {"code", "email", "password", "notice", "adult"} and /account/reset {"code", "password"}: with a code from the administrator, not signed in.
  if (req.method === "POST" && (path[0] === "join" || path[0] === "reset")) {
    const { code, email, password, notice, adult } = await json(req, 2000), join = path[0] === "join";
    const size = typeof password === "string" ? new TextEncoder().encode(password).length : 0;
    if (typeof password !== "string" || password.length < 12 || size > 72) throw new Refused(422, "The password needs 12 to 72 characters.");
    if (join && (typeof email !== "string" || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))) throw new Refused(422, "That isn't an email address.");
    if (join && (adult !== true || typeof notice !== "string" || !/^[a-z0-9-]{1,40}$/.test(notice))) throw new Refused(422, "Please confirm your age and the privacy notice.");
    const good = await call("code_check", { code: String(code ?? ""), kind: path[0], client: req.headers.get("x-forwarded-for")?.split(",")[0].trim() ?? "" });
    if (join) {
      // The database uses the code up while the account is made (cloud.joined), so nothing has to be undone when this fails.
      await server("/auth/v1/admin/users", "POST", { email, password, email_confirm: true, user_metadata: { beta_code: good.id, beta_notice: notice } });
      return { route: "join", answer: { joined: true }, status: 201 };
    }
    await server(`/auth/v1/admin/users/${good.user_id}`, "PUT", { password });
    await call("reset_done", { code_id: good.id });
    return { route: "reset", answer: { reset: true } };
  }

  const who = token(req);
  const user = await (await person(who, "/auth/v1/user")).json();                 // refuses expired and signed-out tokens

  // POST /account/recover {"code"}: signed in with the password, but the authenticator is lost.
  if (req.method === "POST" && path[0] === "recover") {
    const { code } = await json(req, 1000);
    if (typeof code !== "string" || !await call("recovery_code_use", { person: user.id, code })) throw new Refused(400, "That code is wrong or was already used.");
    for (const f of user.factors ?? []) await server(`/auth/v1/admin/users/${user.id}/factors/${f.id}`, "DELETE");
    await person(who, "/auth/v1/logout?scope=others", "POST").catch(() => {});
    return { route: "recover", answer: { second_factor: false } };
  }

  // DELETE /account {"password"}: the account and everything in it, now. Encrypted backups age out by themselves.
  if (req.method === "DELETE" && !path.length) {
    const { password } = await json(req, 1000);
    await person(who, "/rest/v1/rpc/me", "POST", {});                             // a second factor, if there is one, was used
    if (!await call("may_try", { person: user.id })) throw new Refused(429, "Too many attempts. Try again later.");
    const again = await server("/auth/v1/token?grant_type=password", "POST", { email: user.email, password: String(password ?? "") }).catch((e) => { if (e instanceof Refused && e.status < 500) return null; throw e; });
    if (!again) throw new Refused(401, "Wrong password.");
    await server(`/auth/v1/admin/users/${user.id}`, "DELETE");
    await call("event_note", { kind: "account_deleted" });
    return { route: "delete", answer: { deleted: true } };
  }
  throw new Refused(404, "Nothing here.");
});
