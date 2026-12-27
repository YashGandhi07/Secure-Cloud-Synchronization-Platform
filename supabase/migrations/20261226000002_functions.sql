-- The API for applications: functions in "public", called at /rest/v1/rpc/<name> with a person's access token.
-- Errors: SQLSTATE PTnnn becomes HTTP status nnn.

-- --- Helpers -------------------------------------------------------------------------------------------------------

-- Who is calling. Looks the session up every time, so signing a device out works at once and not when its token expires.
-- Whoever has turned on a second factor must have used it. When Supabase sees an old refresh token again, somebody has a copy:
-- it cancels the session's tokens, and here the access token that is still valid for minutes stops as well.
create function cloud.person() returns uuid language plpgsql stable security definer set search_path = '' as $$
declare uid uuid := auth.uid(); claims jsonb := auth.jwt();
begin
  if uid is null or not exists (
      select 1 from auth.sessions s join auth.users u on u.id = s.user_id
      where s.id = (claims ->> 'session_id')::uuid and s.user_id = uid and (u.banned_until is null or u.banned_until < now())
        and (s.not_after is null or s.not_after > now())
        and coalesce((select bool_or(not r.revoked) from auth.refresh_tokens r where r.session_id = s.id), true)) then
    raise sqlstate 'PT401' using message = 'Sign in again.';
  end if;
  if coalesce(claims ->> 'aal', 'aal1') <> 'aal2' and exists (select 1 from auth.mfa_factors f where f.user_id = uid and f.status = 'verified') then
    raise sqlstate 'PT403' using message = 'This needs your second factor.';
  end if;
  return uid;
end $$;

create function cloud.event(kind text, person uuid default null, detail jsonb default '{}') returns void
  language sql security definer set search_path = '' as $$ insert into cloud.security_events (kind, user_id, detail) values (kind, person, detail) $$;

-- Fixed window. Returns false when the limit is reached; the caller decides what to say.
create function cloud.within_limit(name text, who text, most int, seconds int, weight int default 1) returns boolean
  language plpgsql security definer set search_path = '' as $$
declare n int;
begin
  insert into cloud.rate_limits as r (key, window_start, count) values (name || ':' || encode(sha256(convert_to(who, 'UTF8')), 'hex'), now(), weight)
    on conflict (key) do update set count = case when r.window_start < now() - make_interval(secs => seconds) then weight else r.count + weight end,
      window_start = case when r.window_start < now() - make_interval(secs => seconds) then now() else r.window_start end
    returning count into n;
  if n > most and n - weight <= most then perform cloud.event('rate_limited', null, jsonb_build_object('limit', name)); end if;
  return n <= most;
end $$;

create function cloud.count_call(kind text, what text, status int default 200, n int default 1, ms double precision default 0) returns void
  language sql security definer set search_path = '' as $$ insert into cloud.calls (kind, what, status, n, ms) select kind, what, status, n, ms where n > 0 $$;

-- Refuses without raising, so that what was recorded about the attempt is kept.
create function cloud.refuse(status int, message text) returns jsonb language plpgsql as $$
begin
  perform set_config('response.status', status::text, true);
  return jsonb_build_object('message', message);
end $$;

create function cloud.sync_app(app_id text) returns cloud.apps language plpgsql stable set search_path = '' as $$
declare a cloud.apps;
begin
  select * into a from cloud.apps where id = app_id;
  if a.id is null or a.sync_mode = 'none' then raise sqlstate 'PT404' using message = 'This application doesn''t synchronise.'; end if;
  return a;
end $$;

create function cloud.consented(uid uuid, app_id text) returns void language plpgsql stable set search_path = '' as $$
begin
  if not exists (select 1 from cloud.consents c where c.user_id = uid and c.app = app_id and c.revoked_at is null) then
    raise sqlstate 'PT403' using message = 'Synchronisation is off for this application. Turn it on first.';
  end if;
end $$;

create function cloud.b64(b bytea) returns text language sql immutable set search_path = '' as $$ select translate(encode(b, 'base64'), E'\n', '') $$;

create function cloud.item(i cloud.sync_items) returns jsonb language sql stable set search_path = '' as $$
  select jsonb_build_object('id', i.id, 'kind', i.kind, 'version', i.version, 'deleted', i.deleted, 'blobs', to_jsonb(i.blobs), 'updated_at', i.updated_at, 'body', cloud.b64(i.body)) $$;

create function cloud.parts(version text) returns int[] language plpgsql immutable set search_path = '' as $$
begin
  if version !~ '^\d{1,5}\.\d{1,5}\.\d{1,5}$' then raise sqlstate 'PT422' using message = 'Versions look like 1.2.3.'; end if;
  return string_to_array(version, '.')::int[];
end $$;

-- --- Account and devices -------------------------------------------------------------------------------------------

create function public.me() returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare uid uuid := cloud.person();
begin
  return (select jsonb_build_object('id', u.id, 'email', u.email, 'created_at', u.created_at,
    'role', case when exists (select 1 from cloud.admins a where a.user_id = uid) then 'admin' else 'user' end,
    'second_factor', exists (select 1 from auth.mfa_factors f where f.user_id = uid and f.status = 'verified'),
    'recovery_codes_left', (select count(*) from cloud.recovery_codes r where r.user_id = uid and r.used_at is null)) from auth.users u where u.id = uid);
end $$;

create function public.device_hello(name text, app text default null) returns void language plpgsql security definer set search_path = '' as $$
#variable_conflict use_column
declare uid uuid := cloud.person();
begin
  insert into cloud.devices as d (session_id, user_id, name, app) values ((auth.jwt() ->> 'session_id')::uuid, uid, left(coalesce(nullif(btrim(device_hello.name), ''), 'Unknown device'), 80), left(device_hello.app, 31))
    on conflict (session_id) do update set name = excluded.name, app = excluded.app, last_seen_at = now();
end $$;

create function public.devices() returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare uid uuid := cloud.person();
begin
  return coalesce((select jsonb_agg(jsonb_build_object('id', s.id, 'name', coalesce(d.name, 'Unknown device'), 'app', d.app, 'created_at', s.created_at,
      'last_seen_at', greatest(d.last_seen_at, s.refreshed_at at time zone 'utc', s.created_at), 'current', s.id::text = auth.jwt() ->> 'session_id') order by s.created_at desc)
    from auth.sessions s left join cloud.devices d on d.session_id = s.id where s.user_id = uid), '[]');
end $$;

create function public.device_end(id uuid) returns void language plpgsql security definer set search_path = '' as $$
declare uid uuid := cloud.person();
begin
  delete from auth.sessions s where s.id = device_end.id and s.user_id = uid;
  if found then perform cloud.event('device_signed_out', uid); end if;
end $$;

-- Ten codes, shown once. Making new ones cancels the old. Supabase has no recovery codes of its own.
create function public.recovery_codes_new() returns jsonb language plpgsql security definer set search_path = '' as $$
declare uid uuid := cloud.person(); codes text[];
begin
  if auth.jwt() ->> 'aal' is distinct from 'aal2' then raise sqlstate 'PT403' using message = 'Turn on your second factor first.'; end if;
  select array_agg(substr(h, 1, 5) || '-' || substr(h, 6, 5) || '-' || substr(h, 11, 5) || '-' || substr(h, 16, 5)) into codes
    from (select encode(extensions.gen_random_bytes(10), 'hex') as h from generate_series(1, 10)) x;
  delete from cloud.recovery_codes r where r.user_id = uid;
  insert into cloud.recovery_codes (user_id, code_hash) select uid, encode(sha256(convert_to(uid || ':' || c, 'UTF8')), 'hex') from unnest(codes) c;
  perform cloud.event('recovery_codes_created', uid);
  return to_jsonb(codes);
end $$;

-- Everything held about the caller. Encrypted items come back as the ciphertext the device sent.
create function public.export_me() returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare uid uuid := cloud.person();
begin
  return jsonb_build_object('account', public.me(), 'devices', public.devices(),
    'consents', coalesce((select jsonb_agg(to_jsonb(c) - 'user_id') from cloud.consents c where c.user_id = uid), '[]'),
    'items', coalesce((select jsonb_agg(cloud.item(i) || jsonb_build_object('app', i.app)) from cloud.sync_items i where i.user_id = uid and not i.deleted), '[]'),
    'files', coalesce((select jsonb_agg(jsonb_build_object('app', b.app, 'sha256', b.sha256, 'bytes', b.bytes, 'created_at', b.created_at)) from cloud.blobs b where b.user_id = uid and b.ready), '[]'),
    'security_events', coalesce((select jsonb_agg(jsonb_build_object('at', e.at, 'kind', e.kind) order by e.id) from cloud.security_events e where e.user_id = uid), '[]'));
end $$;

-- --- Consent -------------------------------------------------------------------------------------------------------

create function public.consent_give(app text, policy_version text) returns jsonb language plpgsql set search_path = '' as $$
#variable_conflict use_column
declare uid uuid := cloud.person(); given timestamptz;
begin
  perform cloud.sync_app(consent_give.app);
  if length(consent_give.policy_version) not between 1 and 40 then raise sqlstate 'PT422' using message = 'Name the policy version.'; end if;
  insert into cloud.consents as c (user_id, app, policy_version) values (uid, consent_give.app, consent_give.policy_version)
    on conflict (user_id, app) do update set policy_version = excluded.policy_version,
      granted_at = case when c.revoked_at is null then c.granted_at else now() end, revoked_at = null
    returning granted_at into given;
  perform cloud.event('sync_consent_given', uid, jsonb_build_object('app', consent_give.app));
  -- A different time than a device remembers means the server's copy was erased in between: it must send everything again.
  return jsonb_build_object('app', consent_give.app, 'granted_at', given);
end $$;

-- Stops synchronisation and erases the server's copy. Devices keep their own.
create function public.consent_withdraw(app text) returns void language plpgsql set search_path = '' as $$
declare uid uuid := cloud.person();
begin
  -- the same lock as a push, so nothing can be written behind the erasure
  perform 1 from cloud.sync_heads h where h.user_id = uid and h.app = consent_withdraw.app for update;
  update cloud.consents c set revoked_at = now() where c.user_id = uid and c.app = consent_withdraw.app and c.revoked_at is null;
  delete from cloud.sync_items i where i.user_id = uid and i.app = consent_withdraw.app;
  delete from cloud.blobs b where b.user_id = uid and b.app = consent_withdraw.app;
  perform cloud.event('sync_consent_withdrawn', uid, jsonb_build_object('app', consent_withdraw.app));
end $$;

-- --- Synchronisation -----------------------------------------------------------------------------------------------

create function cloud.decode_change(mode text, ch jsonb) returns bytea language plpgsql stable set search_path = '' as $$
declare b bytea;
begin
  if jsonb_typeof(ch) <> 'object' or coalesce(ch ->> 'kind', '') !~ '^[a-z][a-z0-9_]{1,31}$' or coalesce(ch ->> 'base_version', '') !~ '^\d{1,9}$'
     or coalesce(ch ->> 'id', '') !~* '^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$' or jsonb_typeof(coalesce(ch -> 'blobs', '[]')) <> 'array' or jsonb_array_length(coalesce(ch -> 'blobs', '[]')) > 64 then
    raise sqlstate 'PT422' using message = 'A change needs id, kind, base_version, body and blobs.';
  end if;
  if ch ->> 'kind' = any (array['pan', 'card_number', 'cvv', 'cvc', 'pin', 'password', 'bank_password']) then
    raise sqlstate 'PT422' using message = 'Payment credentials and passwords are never stored.';
  end if;
  if ch ->> 'body' is null then return null; end if;
  if length(ch ->> 'body') > 65540 then raise sqlstate 'PT422' using message = 'Item too large.'; end if;
  begin b := decode(ch ->> 'body', 'base64'); exception when others then raise sqlstate 'PT422' using message = 'body must be base64.'; end;
  if length(b) > 49152 then raise sqlstate 'PT422' using message = 'Item too large.'; end if;
  if mode = 'encrypted' then
    -- The server can't prove that bytes are ciphertext, but it can refuse what plainly isn't.
    if length(b) < 28 then raise sqlstate 'PT422' using message = 'Too short to be AES-GCM ciphertext.'; end if;
    begin perform convert_from(b, 'UTF8'); exception when others then return b; end;
    raise sqlstate 'PT422' using message = 'This application only accepts data encrypted on the device.';
  end if;
  begin perform convert_from(b, 'UTF8')::json; exception when others then raise sqlstate 'PT422' using message = 'body must be JSON.'; end;
  return b;
end $$;

-- Applies each change whose base_version is current. Others come back as conflicts with the server's copy, so the device
-- can merge and send again: nothing is ever overwritten silently. Sending the same change twice is harmless.
create function public.sync_push(app text, changes jsonb) returns jsonb language plpgsql set search_path = '' as $$
#variable_conflict use_variable
declare
  uid uuid := cloud.person(); a cloud.apps := cloud.sync_app(app); ch jsonb; body bytea; bodies bytea[] := '{}'::bytea[]; cur cloud.sync_items; saved cloud.sync_items;
  current_version int; head_now bigint; live int; wanted text[]; have int; n int := 0; applied jsonb := '[]'::jsonb; conflicts jsonb := '[]'::jsonb;
begin
  if not cloud.within_limit('sync', uid::text, 300, 60) then return cloud.refuse(429, 'Too many requests. Try again in a minute.'); end if;
  if jsonb_typeof(changes) <> 'array' or jsonb_array_length(changes) not between 1 and 50 then raise sqlstate 'PT422' using message = 'Send 1 to 50 changes.'; end if;
  for ch in select value from jsonb_array_elements(changes) loop bodies := bodies || array[cloud.decode_change(a.sync_mode, ch)]; end loop;
  -- Locking the head row orders this person's writers, so a cursor can never skip a change that commits late.
  insert into cloud.sync_heads (user_id, app) values (uid, a.id) on conflict do nothing;
  select h.head into head_now from cloud.sync_heads h where h.user_id = uid and h.app = a.id for update;
  perform cloud.consented(uid, a.id);          -- after the lock: a withdrawal that came first is seen
  select count(*) into live from cloud.sync_items i where i.user_id = uid and i.app = a.id and not i.deleted;
  for ch in select value from jsonb_array_elements(changes) loop
    n := n + 1; body := bodies[n];
    wanted := array(select jsonb_array_elements_text(coalesce(ch -> 'blobs', '[]')));
    select * into cur from cloud.sync_items i where i.user_id = uid and i.app = a.id and i.id = (ch ->> 'id')::uuid;
    current_version := coalesce(cur.version, 0);
    if current_version <> (ch ->> 'base_version')::int then
      if cur.id is null then conflicts := conflicts || jsonb_build_object('id', ch ->> 'id', 'version', 0, 'deleted', true, 'blobs', '[]'::jsonb, 'body', null);
      elsif cur.kind = ch ->> 'kind' and cur.blobs = wanted and cur.body is not distinct from body then applied := applied || cloud.item(cur);
      else conflicts := conflicts || cloud.item(cur); end if;
      continue;
    end if;
    if cardinality(wanted) > 0 then
      select count(*) into have from cloud.blobs b where b.user_id = uid and b.app = a.id and b.ready and b.sha256 = any (wanted);
      if body is null or have <> (select count(distinct w) from unnest(wanted) w) then raise sqlstate 'PT422' using message = 'Upload the file contents first.'; end if;
    end if;
    if body is not null and (cur.id is null or cur.deleted) then
      live := live + 1;
      if live > 2000 then raise sqlstate 'PT422' using message = 'Storage limit reached.'; end if;
    end if;
    head_now := head_now + 1;
    if cur.id is not null then
      insert into cloud.sync_history (user_id, app, id, version, kind, body, blobs, updated_at)
        select i.user_id, i.app, i.id, i.version, i.kind, i.body, i.blobs, i.updated_at from cloud.sync_items i where i.user_id = uid and i.app = a.id and i.id = cur.id and not i.deleted;
      delete from cloud.sync_history h where h.user_id = uid and h.app = a.id and h.id = cur.id and h.version <= current_version - 10;
    end if;
    insert into cloud.sync_items as i (user_id, app, id, kind, body, version, seq, deleted, blobs)
      values (uid, a.id, (ch ->> 'id')::uuid, ch ->> 'kind', body, current_version + 1, head_now, body is null, wanted)
      on conflict on constraint sync_items_pkey do update set kind = excluded.kind, body = excluded.body, version = excluded.version, seq = excluded.seq,
        deleted = excluded.deleted, blobs = excluded.blobs, updated_at = now() returning * into saved;
    applied := applied || cloud.item(saved);
  end loop;
  update cloud.sync_heads h set head = head_now, updated_at = now() where h.user_id = uid and h.app = a.id and h.head <> head_now;
  perform cloud.count_call('sync', a.id || '/applied', 200, jsonb_array_length(applied));
  perform cloud.count_call('sync', a.id || '/conflict', 200, jsonb_array_length(conflicts));
  perform cloud.count_call('route', 'sync_push', 200, 1, extract(epoch from clock_timestamp() - now()) * 1000);
  return jsonb_build_object('applied', applied, 'conflicts', conflicts, 'cursor', head_now);
end $$;

-- Changes after a cursor, at most 200. restored_at changes when the server came back from a backup: devices then compare everything again.
create function public.sync_pull(app text, since bigint default 0) returns jsonb language plpgsql set search_path = '' as $$
#variable_conflict use_variable
declare uid uuid := cloud.person(); found_items jsonb; last_seq bigint; n int;
begin
  if not cloud.within_limit('sync', uid::text, 300, 60) then return cloud.refuse(429, 'Too many requests. Try again in a minute.'); end if;
  perform cloud.consented(uid, app);
  select coalesce(jsonb_agg(cloud.item(i::cloud.sync_items) order by i.seq), '[]'), max(i.seq), count(*) into found_items, last_seq, n
    from (select * from cloud.sync_items s where s.user_id = uid and s.app = sync_pull.app and s.seq > since order by s.seq limit 200) i;
  perform cloud.count_call('route', 'sync_pull', 200, 1, extract(epoch from clock_timestamp() - now()) * 1000);
  return jsonb_build_object('changes', found_items, 'cursor', coalesce(last_seq, since), 'more', n = 200, 'restored_at', cloud.restored_at());
end $$;
create function cloud.restored_at() returns jsonb language sql stable security definer set search_path = '' as $$ select value from cloud.settings where key = 'restored_at' $$;

-- Earlier versions, newest first. To restore one, push its body again on top of the current version.
create function public.sync_versions(app text, id uuid) returns jsonb language plpgsql stable set search_path = '' as $$
#variable_conflict use_variable
declare uid uuid := cloud.person();
begin
  perform cloud.consented(uid, app);
  return coalesce((select jsonb_agg(jsonb_build_object('id', h.id, 'kind', h.kind, 'version', h.version, 'blobs', to_jsonb(h.blobs), 'updated_at', h.updated_at, 'body', cloud.b64(h.body)) order by h.version desc)
    from cloud.sync_history h where h.user_id = uid and h.app = sync_versions.app and h.id = sync_versions.id), '[]');
end $$;

-- A device saying that synchronisation failed there, by kind only: the portal shows it, without whose device it was.
create function public.sync_report(app text, failure text) returns void language plpgsql set search_path = '' as $$
declare uid uuid := cloud.person(); a cloud.apps := cloud.sync_app(app);
begin
  if failure !~ '^(offline|refused|storage|decrypt|other)$' then raise sqlstate 'PT422' using message = 'Unknown kind of failure.'; end if;
  if cloud.within_limit('sync-report', uid::text, 20, 600) then perform cloud.count_call('sync', a.id || '/device_' || failure); end if;
end $$;

-- --- File contents -------------------------------------------------------------------------------------------------

-- Called by the Edge Function "files" as the person: reserves a place, or says that the contents are there already.
create function public.file_begin(app text, sha256 text, bytes int) returns jsonb language plpgsql set search_path = '' as $$
#variable_conflict use_variable
declare uid uuid := cloud.person(); a cloud.apps := cloud.sync_app(app); b cloud.blobs; used bigint;
begin
  if not cloud.within_limit('files', uid::text, 300, 60) then return cloud.refuse(429, 'Too many requests. Try again in a minute.'); end if;
  perform cloud.consented(uid, a.id);
  if sha256 !~ '^[0-9a-f]{64}$' or bytes not between 1 and 4194304 then raise sqlstate 'PT422' using message = 'A piece has a SHA-256 name and at most 4 MB.'; end if;
  perform pg_advisory_xact_lock(hashtextextended('files:' || uid, 0));       -- one at a time per person, so the quota is exact
  select * into b from cloud.blobs x where x.user_id = uid and x.app = a.id and x.sha256 = sha256;
  if b.object is null then
    select coalesce(sum(x.bytes), 0) into used from cloud.blobs x where x.user_id = uid;
    if used + bytes > 200000000 or cloud.stored_bytes() + bytes > 900000000 then raise sqlstate 'PT413' using message = 'Your storage is full.'; end if;
    insert into cloud.blobs (user_id, app, sha256, bytes) values (uid, a.id, sha256, bytes) returning * into b;
  end if;
  return jsonb_build_object('stored', b.ready, 'path', uid || '/' || b.object, 'mode', a.sync_mode);
end $$;
create function cloud.stored_bytes() returns bigint language sql stable security definer set search_path = '' as $$ select coalesce(sum(bytes), 0) from cloud.blobs $$;

create function public.file_done(app text, sha256 text) returns void language plpgsql set search_path = '' as $$
#variable_conflict use_variable
declare uid uuid := cloud.person(); path text;
begin
  select b.user_id || '/' || b.object into path from cloud.blobs b where b.user_id = uid and b.app = app and b.sha256 = sha256;
  if path is null or not cloud.object_exists(path) then raise sqlstate 'PT422' using message = 'The contents haven''t arrived.'; end if;
  update cloud.blobs b set ready = true where b.user_id = uid and b.app = app and b.sha256 = sha256;
end $$;
create function cloud.object_exists(path text) returns boolean language sql stable security definer set search_path = '' as $$
  select exists (select 1 from storage.objects o where o.bucket_id = 'files' and o.name = path) $$;

-- Where a piece is in Storage. Downloading it there is subject to the policy on storage.objects.
create function public.file_path(app text, sha256 text) returns text language plpgsql stable set search_path = '' as $$
#variable_conflict use_variable
declare uid uuid := cloud.person(); path text;
begin
  perform cloud.consented(uid, app);
  select b.user_id || '/' || b.object into path from cloud.blobs b where b.user_id = uid and b.app = app and b.sha256 = sha256 and b.ready;
  if path is null then raise sqlstate 'PT404' using message = 'No such file.'; end if;
  return path;
end $$;

-- --- Configuration: public, no account needed, nothing personal returned -----------------------------------------------
-- "install" is a random id the application makes up; it only picks a rollout bucket and isn't stored.
create function public.app_config(app text, version text, install text default '') returns jsonb language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_variable
declare a cloud.apps; v int[] := cloud.parts(version);
begin
  select * into a from cloud.apps x where x.id = app;
  if a.id is null then raise sqlstate 'PT404' using message = 'No such application.'; end if;
  return jsonb_build_object('app', a.id, 'supported', v >= cloud.parts(a.min_version), 'min_version', a.min_version, 'latest_version', a.latest_version, 'config', a.config,
    'notice', (select value from cloud.settings where key = 'maintenance_notice'),
    'flags', coalesce((select jsonb_object_agg(f.key, f.enabled and v >= cloud.parts(f.min_version)
      and ('x' || left(encode(sha256(convert_to(a.id || ':' || f.key || ':' || left(install, 64), 'UTF8')), 'hex'), 8))::bit(32)::bigint % 100 < f.rollout) from cloud.flags f where f.app = a.id), '{}'));
end $$;
