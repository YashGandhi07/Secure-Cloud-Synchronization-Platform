-- A private beta: people join with a code from the administrator, registration itself stays closed. docs/BETA.md

create table cloud.beta_members (user_id uuid primary key references auth.users on delete cascade, joined_at timestamptz not null default now(), notice text not null);
-- "join" makes an account, "reset" sets a new password for one: no email can be sent, so the administrator hands codes over. Withdrawing deletes the row.
create table cloud.codes (
  id uuid primary key default gen_random_uuid(), kind text not null check (kind in ('join', 'reset')), code_hash text not null unique,
  user_id uuid references auth.users on delete cascade, created_at timestamptz not null default now(), expires_at timestamptz not null, used_at timestamptz,
  check ((kind = 'reset') = (user_id is not null))
);
create index on cloud.codes (user_id);
create table cloud.feedback (
  id bigint generated always as identity primary key, at timestamptz not null default now(), user_id uuid not null references auth.users on delete cascade,
  app text not null references cloud.apps, kind text not null check (kind in ('problem', 'idea', 'other')), message text not null check (length(message) between 1 and 2000), done_at timestamptz
);
create index on cloud.feedback (user_id);
create index on cloud.feedback (app);
-- Totals of one day over everybody who joined with a code. Null: fewer than three people were behind the number, so it isn't kept.
create table cloud.usage_days (day date not null, name text not null, value bigint, primary key (day, name));
alter table cloud.beta_members enable row level security;
alter table cloud.codes enable row level security;
alter table cloud.feedback enable row level security;
alter table cloud.usage_days enable row level security;

create function cloud.beta_places() returns int language sql immutable set search_path = '' as $$ select 10 $$;

-- --- Joining -------------------------------------------------------------------------------------------------------

create function cloud.new_code(what text, person uuid, valid interval) returns jsonb language plpgsql set search_path = '' as $$
declare h text := encode(extensions.gen_random_bytes(10), 'hex'); c text; r cloud.codes;
begin
  c := substr(h, 1, 5) || '-' || substr(h, 6, 5) || '-' || substr(h, 11, 5) || '-' || substr(h, 16, 5);
  insert into cloud.codes (kind, code_hash, user_id, expires_at) values (what, encode(sha256(convert_to(c, 'UTF8')), 'hex'), person, now() + valid) returning * into r;
  return jsonb_build_object('id', r.id, 'code', c, 'expires_at', r.expires_at);
end $$;

-- For the Edge Function "account", before it does anything: is this code good? The attempt is counted per address, of which only a hash is kept, for a day.
create function public.code_check(code text, kind text, client text) returns jsonb language plpgsql security definer set search_path = '' as $$
#variable_conflict use_variable
declare c cloud.codes;
begin
  if not cloud.within_limit('code', client, 20, 3600) then return cloud.refuse(429, 'Too many attempts. Try again in an hour.'); end if;
  select * into c from cloud.codes x where x.code_hash = encode(sha256(convert_to(lower(btrim(code)), 'UTF8')), 'hex') and x.kind = kind and x.used_at is null and x.expires_at > now();
  if c.id is null then return cloud.refuse(400, 'That code is wrong, expired or already used.'); end if;
  if kind = 'join' and (select count(*) from cloud.beta_members) >= cloud.beta_places() then return cloud.refuse(409, 'All places in the beta are taken.'); end if;
  return jsonb_build_object('id', c.id, 'user_id', c.user_id);
end $$;

-- Uses the code up in the same transaction that makes the account: never an account without its code, never two with one, never too many.
create function cloud.joined() returns trigger language plpgsql security definer set search_path = '' as $$
begin
  perform pg_advisory_xact_lock(hashtextextended('beta', 0));
  if (select count(*) from cloud.beta_members) >= cloud.beta_places() then raise exception 'The beta is full.'; end if;
  update cloud.codes c set used_at = now() where c.id = (new.raw_user_meta_data ->> 'beta_code')::uuid and c.kind = 'join' and c.used_at is null and c.expires_at > now();
  if not found then raise exception 'No such code.'; end if;
  insert into cloud.beta_members (user_id, notice) values (new.id, new.raw_user_meta_data ->> 'beta_notice');
  perform cloud.event('beta_joined', new.id);
  return null;
end $$;
create trigger beta_joined after insert on auth.users for each row when (new.raw_user_meta_data ? 'beta_code') execute function cloud.joined();

-- After the password was changed: the code is used up and every device is signed out.
create function public.reset_done(code_id uuid) returns void language plpgsql security definer set search_path = '' as $$
declare person uuid;
begin
  update cloud.codes c set used_at = now() where c.id = code_id and c.kind = 'reset' returning c.user_id into person;
  delete from auth.sessions s where s.user_id = person;
  perform cloud.event('password_reset', person);
end $$;

-- --- Feedback ------------------------------------------------------------------------------------------------------

create function public.feedback_send(app text, kind text, message text) returns void language plpgsql security definer set search_path = '' as $$
#variable_conflict use_variable
declare uid uuid := cloud.person(); a cloud.apps := cloud.sync_app(app);
begin
  if kind is null or kind not in ('problem', 'idea', 'other') or length(btrim(coalesce(message, ''))) not between 1 and 2000 then raise sqlstate 'PT422' using message = 'Write between 1 and 2,000 characters.'; end if;
  if not cloud.within_limit('feedback', uid::text, 10, 86400) then perform cloud.refuse(429, 'That is enough for today. Thank you!'); return; end if;
  insert into cloud.feedback (user_id, app, kind, message) values (uid, a.id, kind, btrim(message));
end $$;

-- As before, and now also what somebody wrote as feedback and when they joined.
create or replace function public.export_me() returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare uid uuid := cloud.person();
begin
  return jsonb_build_object('account', public.me(), 'devices', public.devices(),
    'consents', coalesce((select jsonb_agg(to_jsonb(c) - 'user_id') from cloud.consents c where c.user_id = uid), '[]'),
    'items', coalesce((select jsonb_agg(cloud.item(i) || jsonb_build_object('app', i.app)) from cloud.sync_items i where i.user_id = uid and not i.deleted), '[]'),
    'files', coalesce((select jsonb_agg(jsonb_build_object('app', b.app, 'sha256', b.sha256, 'bytes', b.bytes, 'created_at', b.created_at)) from cloud.blobs b where b.user_id = uid and b.ready), '[]'),
    'beta', (select to_jsonb(m) - 'user_id' from cloud.beta_members m where m.user_id = uid),
    'feedback', coalesce((select jsonb_agg(to_jsonb(f) - 'user_id' order by f.id) from cloud.feedback f where f.user_id = uid), '[]'),
    'security_events', coalesce((select jsonb_agg(jsonb_build_object('at', e.at, 'kind', e.kind) order by e.id) from cloud.security_events e where e.user_id = uid), '[]'));
end $$;

-- --- Limits --------------------------------------------------------------------------------------------------------
-- 500 MB for everybody: ten people with 10 MB of records and 10 MB of earlier versions each stay under half. Every record counts 200 bytes
-- more than its content, deleted ones too, so many small ones can't fill the database either. This runs once per push, under its lock.
create function cloud.stay_within_limits() returns trigger language plpgsql security definer set search_path = '' as $$
declare most constant bigint := 10000000;
begin
  -- shortcut: two applications of one person pushing at the same moment can pass the limit by one push (2.4 MB); lock per person when there are more applications
  if (select sum(coalesce(length(i.body), 0) + 200) from cloud.sync_items i where i.user_id = new.user_id) > most then
    raise sqlstate 'PT413' using message = 'Your storage is full. Delete something to go on syncing.';
  end if;
  -- Earlier versions never stand in the way: the oldest go first.
  if (select sum(coalesce(length(h.body), 0) + 200) from cloud.sync_history h where h.user_id = new.user_id) > most then
    delete from cloud.sync_history h using (
      select app, id, version, sum(coalesce(length(body), 0) + 200) over (order by updated_at desc, app, id, version desc) as total from cloud.sync_history where user_id = new.user_id) o
      where h.user_id = new.user_id and h.app = o.app and h.id = o.id and h.version = o.version and o.total > most;
  end if;
  return null;
end $$;
create trigger stay_within_limits after update on cloud.sync_heads for each row when (new.head > old.head) execute function cloud.stay_within_limits();

-- As before, with 50 MB of files per person instead of 200: ten people fit into what everybody shares.
create or replace function public.file_begin(app text, sha256 text, bytes int) returns jsonb language plpgsql set search_path = '' as $$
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
    if used + bytes > 50000000 or cloud.stored_bytes() + bytes > 900000000 then raise sqlstate 'PT413' using message = 'Your storage is full.'; end if;
    insert into cloud.blobs (user_id, app, sha256, bytes) values (uid, a.id, sha256, bytes) returning * into b;
  end if;
  return jsonb_build_object('stored', b.ready, 'path', uid || '/' || b.object, 'mode', a.sync_mode);
end $$;

-- --- Usage ---------------------------------------------------------------------------------------------------------
-- Once a day, for the day that just ended. Accounts made without a code (the administrator's, tests) never count.
create function cloud.count_usage() returns void language plpgsql set search_path = '' as $$
begin
  insert into cloud.usage_days (day, name, value)
    select (now() at time zone 'utc' - interval '1 hour')::date, x.name, case when x.people >= 3 then x.n end from (
      select 'testers' as name, count(*) as people, count(*) as n from cloud.beta_members
      union all select 'testers_who_saved', count(distinct i.user_id), count(distinct i.user_id) from cloud.sync_items i join cloud.beta_members m using (user_id) where i.updated_at > now() - interval '1 day'
      union all select 'records', count(distinct i.user_id), count(*) from cloud.sync_items i join cloud.beta_members m using (user_id) where not i.deleted
      union all select 'records_changed', count(distinct i.user_id), count(*) from cloud.sync_items i join cloud.beta_members m using (user_id) where i.updated_at > now() - interval '1 day') x
    on conflict do nothing;
  delete from cloud.usage_days where day < now() - interval '180 days';
  delete from cloud.codes where coalesce(used_at, expires_at) < now() - interval '30 days';
  delete from cloud.feedback where at < now() - interval '400 days';
end $$;
select cron.schedule('usage', '0 0 * * *', 'select cloud.count_usage()');

-- Supabase's own log of sign-ins keeps the address of people whose account is gone. Not here: theirs leaves within the hour, everybody's after 30 days.
create function cloud.forget() returns void language sql set search_path = '' as $$
  delete from auth.audit_log_entries e where e.created_at < now() - interval '30 days'
    or not exists (select 1 from auth.users u where u.id::text = coalesce(e.payload -> 'traits' ->> 'user_id', e.payload ->> 'actor_id')) $$;
select cron.schedule('forget', '53 * * * *', 'select cloud.forget()');

-- --- Readiness and administration ----------------------------------------------------------------------------------

-- What has to be true before anybody is invited. The database sees the first part itself; the administrator confirms the rest.
create function cloud.beta_checks() returns table (id text, what text, ok boolean, by_hand boolean) language sql stable set search_path = '' as $$
  select 'monitoring', 'Monitoring has run in the last 5 minutes', coalesce((select s.updated_at > now() - interval '5 minutes' from cloud.settings s where s.key = 'watched'), false), false
  union all select 'incidents', 'No critical incident is open', not exists (select 1 from cloud.incidents i where i.resolved_at is null and i.severity = 'critical'), false
  union all select 'backup', 'A backup was restored and compared in the last 26 hours', exists (select 1 from cloud.backups b where b.ok and b.kind = 'drill' and b.database = 'supabase' and b.started_at > now() - interval '26 hours'), false
  union all select 'consistency', 'The last daily consistency check found nothing', coalesce((select m.value = 0 and m.at > now() - interval '2 days' from cloud.metrics m where m.source = 'supabase' and m.name = 'db.inconsistencies' order by m.at desc limit 1), false), false
  union all select 'space', 'Database and files use less than half of the free plan', (u.v ->> 'database_bytes')::numeric < 0.5 * (p.value ->> 'database_bytes')::numeric and (u.v ->> 'storage_bytes')::numeric < 0.5 * (p.value ->> 'storage_bytes')::numeric, false
    from (select cloud.usage() as v) u, cloud.settings p where p.key = 'plan'
  union all select 'administrators', 'Every administrator has a second factor', not exists (select 1 from cloud.admins a where not exists (select 1 from auth.mfa_factors f where f.user_id = a.user_id and f.status = 'verified')), false
  union all select h.id, h.what, coalesce((select s.value ? h.id from cloud.settings s where s.key = 'beta_confirmed'), false), true from (values
    ('outside', 'scripts/beta-check.py passed against the live project and the web page'),
    ('accounts', 'Supabase, GitHub and Vercel all ask me for a second factor'),
    ('copy', 'The backups are on a disk away from this Mac, and their key is in my password manager'),
    ('notice', 'I have read the privacy notice, it is true, and I will keep to it')) h(id, what) $$;

-- The portal's page for the beta. public.admin() is the gate: whoever it refuses gets its refusal.
create function public.beta(what text, args jsonb default '{}') returns jsonb language plpgsql security definer set search_path = '' as $$
declare out jsonb := public.admin('settings'); about text := args ->> 'id'; missing text;
begin
  if not out ? 'maintenance_notice' then return out; end if;
  out := null;
  case what
  when 'state' then return jsonb_build_object('places', cloud.beta_places(), 'members', (select count(*) from cloud.beta_members),
    'checks', (select jsonb_agg(to_jsonb(c)) from cloud.beta_checks() c),
    'codes', coalesce((select jsonb_agg(to_jsonb(c) - 'code_hash' - 'user_id' order by c.created_at desc) from cloud.codes c), '[]'),
    'usage', coalesce((select jsonb_agg(to_jsonb(d)) from (select day, jsonb_object_agg(name, value) as totals from cloud.usage_days group by day order by day desc limit 60) d), '[]'),
    'feedback', coalesce((select jsonb_agg(to_jsonb(f)) from (select id, at, left(user_id::text, 8) as account, app, kind, message, done_at from cloud.feedback order by (done_at is null) desc, id desc limit 200) f), '[]'));
  when 'confirm' then
    if not exists (select 1 from cloud.beta_checks() c where c.by_hand and c.id = about) then raise sqlstate 'PT404' using message = 'Nothing to confirm.'; end if;
    insert into cloud.settings as s (key, value) values ('beta_confirmed', jsonb_build_object(about, now())) on conflict (key) do update set value = s.value || excluded.value, updated_at = now();
  when 'invite.create' then
    select string_agg(c.what, '; ') into missing from cloud.beta_checks() c where not c.ok;
    if missing is not null then raise sqlstate 'PT409' using message = 'Not ready: ' || missing; end if;
    perform pg_advisory_xact_lock(hashtextextended('beta', 0));
    if (select count(*) from cloud.beta_members) + (select count(*) from cloud.codes c where c.kind = 'join' and c.used_at is null and c.expires_at > now()) >= cloud.beta_places() then
      raise sqlstate 'PT409' using message = 'All places are taken or promised.'; end if;
    out := cloud.new_code('join', null, interval '7 days'); about := out ->> 'id';
  when 'reset.create' then
    if not exists (select 1 from auth.users u where u.id = (args ->> 'id')::uuid) or exists (select 1 from cloud.admins a where a.user_id = (args ->> 'id')::uuid) then raise sqlstate 'PT404' using message = 'No such account, or an administrator''s.'; end if;
    delete from cloud.codes c where c.user_id = (args ->> 'id')::uuid and c.used_at is null;
    out := cloud.new_code('reset', (args ->> 'id')::uuid, interval '1 day');
  when 'code.withdraw' then
    delete from cloud.codes c where c.id = (args ->> 'id')::uuid and c.used_at is null;
    if not found then raise sqlstate 'PT404' using message = 'No such open code.'; end if;
  when 'feedback.done' then
    update cloud.feedback f set done_at = now() where f.id = (args ->> 'id')::bigint and f.done_at is null;
    if not found then raise sqlstate 'PT404' using message = 'No such open feedback.'; end if;
  else raise sqlstate 'PT404' using message = 'Nothing here.';
  end case;
  perform cloud.audit('beta.' || what, about);
  return coalesce(out, '{"done": true}');
end $$;

revoke all on all functions in schema cloud from public;
revoke all on function public.code_check(text, text, text), public.reset_done(uuid), public.feedback_send(text, text, text), public.beta(text, jsonb) from public, anon, authenticated;
grant execute on function public.feedback_send(text, text, text), public.beta(text, jsonb) to authenticated;
grant execute on function public.code_check(text, text, text), public.reset_done(uuid) to service_role;
