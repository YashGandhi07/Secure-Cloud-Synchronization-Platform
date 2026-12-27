-- Administration, machines and programs, monitoring.

-- --- Limits of the Free plan, as published at supabase.com/pricing on 26 December 2026 -----------------------------------
insert into cloud.settings (key, value) values ('plan', '{"name": "Free", "checked": "2026-12-26", "database_bytes": 500000000, "storage_bytes": 1000000000, "monthly_users": 50000, "function_calls": 500000, "connections": 60}');

create function cloud.usage() returns jsonb language sql stable security definer set search_path = '' as $$
  select jsonb_build_object(
    'database_bytes', pg_database_size(current_database()),
    'storage_bytes', (select coalesce(sum((o.metadata ->> 'size')::bigint), 0) from storage.objects o),
    'monthly_users', (select count(*) from auth.users u where u.last_sign_in_at >= date_trunc('month', now())),
    'function_calls', (select coalesce(sum(r.count), 0) from cloud.request_stats r where r.route like 'function/%' and r.minute >= date_trunc('month', now())),
    'connections', (select count(*) from pg_stat_activity)) $$;

-- --- Monitoring ----------------------------------------------------------------------------------------------------

-- Opens an incident once per subject after so many bad observations in a row, and closes it when the condition ends.
create function cloud.report(subj text, bad boolean, title text, detail text default '', severity text default 'critical', after int default 1) returns void
  language plpgsql set search_path = '' as $$
declare n int;
begin
  insert into cloud.breaches as b (subject, count) values (subj, bad::int) on conflict (subject) do update set count = case when bad then b.count + 1 else 0 end returning b.count into n;
  if bad and n >= after then
    insert into cloud.incidents (subject, severity, title, detail) values (subj, severity, title, left(detail, 1000)) on conflict (subject) where resolved_at is null do nothing;
  elsif not bad then
    update cloud.incidents i set resolved_at = now() where i.subject = subj and i.resolved_at is null;
  end if;
end $$;

create function cloud.watch() returns void language plpgsql set search_path = '' as $$
declare u jsonb; plan jsonb; t timestamptz := clock_timestamp(); ms double precision; r record; n bigint; age double precision; most int := current_setting('max_connections')::int; longest double precision;
begin
  -- Add up the finished minutes.
  with done as (delete from cloud.calls c where c.at < date_trunc('minute', now()) returning *),
  routes as (insert into cloud.request_stats as s (minute, route, status, count, total_ms, max_ms)
    select date_trunc('minute', d.at), d.what, d.status, sum(d.n), sum(d.ms), max(d.ms) from done d where d.kind = 'route' group by 1, 2, 3
    on conflict (minute, route, status) do update set count = s.count + excluded.count, total_ms = s.total_ms + excluded.total_ms, max_ms = greatest(s.max_ms, excluded.max_ms))
  insert into cloud.sync_stats as s (minute, app, outcome, count)
    select date_trunc('minute', d.at), split_part(d.what, '/', 1), split_part(d.what, '/', 2), sum(d.n) from done d where d.kind = 'sync' group by 1, 2, 3
    on conflict (minute, app, outcome) do update set count = s.count + excluded.count;

  t := clock_timestamp(); select count(*) into n from cloud.sync_heads; ms := extract(epoch from clock_timestamp() - t) * 1000;
  u := cloud.usage(); select value into plan from cloud.settings where key = 'plan';
  select coalesce(max(extract(epoch from now() - a.xact_start)), 0) into longest from pg_stat_activity a where a.backend_type = 'client backend' and a.pid <> pg_backend_pid();
  insert into cloud.sources (id, app) values ('supabase', 'platform') on conflict (id) do update set last_seen = now();
  insert into cloud.metrics (source, name, at, value)
    select 'supabase', x.name, now(), x.value from (
      select 'db.query_ms' as name, ms as value union all select 'db.size_bytes', (u ->> 'database_bytes')::double precision union all select 'db.connections', (u ->> 'connections')::double precision
      union all select 'storage.size_bytes', (u ->> 'storage_bytes')::double precision union all select 'db.longest_transaction_seconds', longest
      union all select 'db.cache_hit_percent', 100.0 * d.blks_hit / nullif(d.blks_hit + d.blks_read, 0) from pg_stat_database d where d.datname = current_database()
      union all select 'db.deadlocks_total', d.deadlocks from pg_stat_database d where d.datname = current_database()) x where x.value is not null on conflict do nothing;

  perform cloud.report('database:slow', ms > 500, 'The database is answering slowly', round(ms) || ' ms', 'warning', 3);
  perform cloud.report('database:stuck', longest > 300, 'A database transaction has been open for over 5 minutes', round(longest) || ' s', 'warning');
  perform cloud.report('database:connections', (u ->> 'connections')::int > most * 0.8, 'The database is running out of connections', (u ->> 'connections') || ' of ' || most, 'warning', 2);
  for r in select * from (values ('database_bytes', 'database'), ('storage_bytes', 'file storage'), ('function_calls', 'function calls'), ('monthly_users', 'accounts')) v(key, name) loop
    perform cloud.report('plan:' || r.key, (u ->> r.key)::numeric > 0.8 * (plan ->> r.key)::numeric, 'Over 80% of the Free plan''s ' || r.name || ' is used',
      (u ->> r.key) || ' of ' || (plan ->> r.key));
  end loop;

  for r in select * from (values ('refresh_failed', 20, 'Many refused sessions'), ('credential_refused', 20, 'Many attempts with unknown credentials'),
      ('admin_refused', 5, 'Repeated attempts to use administration without permission'), ('recovery_code_refused', 5, 'Repeated wrong recovery codes')) v(kind, most, title) loop
    select count(*) into n from cloud.security_events e where e.kind = r.kind and e.at > now() - interval '15 minutes';
    perform cloud.report('security:' || r.kind, n >= r.most, r.title, n || ' in 15 minutes');
  end loop;
  select count(*) into n from cloud.error_logs e where e.level <> 'warning' and e.at > now() - interval '15 minutes';
  perform cloud.report('errors', n >= 10, 'Errors are being logged at an unusual rate', n || ' in 15 minutes', 'warning');
  for r in select a.id, coalesce(sum(s.count) filter (where s.outcome like 'device\_%' and s.outcome <> 'device_offline'), 0) as failed from cloud.apps a
      left join cloud.sync_stats s on s.app = a.id and s.minute > now() - interval '15 minutes' where a.sync_mode <> 'none' group by a.id loop
    perform cloud.report('sync:' || r.id, r.failed >= 5, 'Synchronisation is failing on ' || r.id || ' devices', r.failed || ' reports in 15 minutes', 'warning');
  end loop;
  perform cloud.report('sources:quiet', exists (select 1 from cloud.sources s where s.id <> 'supabase' and s.last_seen between now() - interval '1 day' and now() - interval '10 minutes'), 'A machine stopped reporting',
    (select string_agg(s.id, ', ') from cloud.sources s where s.id <> 'supabase' and s.last_seen between now() - interval '1 day' and now() - interval '10 minutes'), 'warning');

  select extract(epoch from now() - max(b.started_at)) / 3600 into age from cloud.backups b where b.ok and b.database = 'supabase';
  perform cloud.report('backup:age', coalesce(age, 0) > 14 or (age is null and exists (select 1 from cloud.settings s where s.key = 'live_since' and s.updated_at < now() - interval '14 hours')),
    'There is no recent backup', coalesce(round(age::numeric, 1) || ' hours old', 'none yet'));
  select extract(epoch from now() - max(b.started_at)) / 3600 into age from cloud.backups b where b.ok and b.kind = 'drill' and b.database = 'supabase';
  perform cloud.report('backup:drill', coalesce(age, 0) > 50, 'No backup has been restored successfully for two days', round(age::numeric, 1) || ' hours ago');
  insert into cloud.settings (key, value) values ('watched', 'true') on conflict (key) do update set updated_at = now();
end $$;

create function cloud.tidy() returns void language plpgsql set search_path = '' as $$
begin
  delete from cloud.metrics where at < now() - interval '14 days';
  delete from cloud.request_stats where minute < now() - interval '35 days';
  delete from cloud.sync_stats where minute < now() - interval '30 days';
  delete from cloud.error_logs where at < now() - interval '30 days';
  delete from cloud.security_events where at < now() - interval '180 days';
  delete from cloud.audit_log where at < now() - interval '400 days';
  delete from cloud.rate_limits where window_start < now() - interval '1 day';
  delete from cloud.sync_history where updated_at < now() - interval '90 days';
  delete from cloud.integrity_reports where received_at < now() - interval '400 days';
  delete from cron.job_run_details where end_time < now() - interval '2 days';
  -- Contents that no current or earlier version refers to; a day's grace for uploads whose item hasn't arrived yet.
  delete from cloud.blobs b where b.created_at < now() - interval '1 day'
    and not exists (select 1 from cloud.sync_items i where i.user_id = b.user_id and i.app = b.app and b.sha256 = any (i.blobs))
    and not exists (select 1 from cloud.sync_history h where h.user_id = b.user_id and h.app = b.app and b.sha256 = any (h.blobs));
end $$;

-- Objects can only be deleted through the Storage API, so the database asks the Edge Function "api" to do it. The address and
-- the credential are in Vault; until they are there, nothing happens and the queue waits.
create function cloud.collect() returns void language plpgsql set search_path = '' as $$
declare url text; key text;
begin
  if not exists (select 1 from cloud.object_deletions) then return; end if;
  select decrypted_secret into url from vault.decrypted_secrets where name = 'api_url';
  select decrypted_secret into key from vault.decrypted_secrets where name = 'collector_key';
  if url is null or key is null then return; end if;
  perform net.http_post(url := url || '/v1/collect', headers := jsonb_build_object('Authorization', 'Bearer ' || key, 'Content-Type', 'application/json'), body := '{}'::jsonb, timeout_milliseconds := 30000);
end $$;

select cron.schedule('watch', '* * * * *', 'select cloud.watch()');
select cron.schedule('collect', '* * * * *', 'select cloud.collect()');
select cron.schedule('tidy', '23 * * * *', 'select cloud.tidy()');

-- --- Machines and programs: called only by the Edge Functions, with the service role ---------------------------------------

create function public.machine(secret_hash text, scope text, client text default '') returns text language plpgsql security definer set search_path = '' as $$
#variable_conflict use_variable
declare app_id text;
begin
  update cloud.app_credentials c set last_used_at = now() where c.secret_hash = secret_hash and c.revoked_at is null and scope = any (c.scopes) returning c.app into app_id;
  if app_id is null and cloud.within_limit('credential', client, 30, 600) then perform cloud.event('credential_refused', null, jsonb_build_object('scope', scope)); end if;
  return app_id;
end $$;

create function public.note(route text, status int, ms double precision, error text default null, trace text default null) returns void language plpgsql security definer set search_path = '' as $$
begin
  perform cloud.count_call('route', 'function/' || left(route, 80), status, 1, ms);
  if error is not null then insert into cloud.error_logs (app, level, message, trace_id) values ('platform', 'error', left(error, 500), trace); end if;
end $$;

create function public.ingest(app text, what text, body jsonb) returns jsonb language plpgsql security definer set search_path = '' as $$
#variable_conflict use_variable
declare t timestamptz; k text; v jsonb; owner_app text; n int; hash text;
begin
  if what = 'metrics' then
    if coalesce(body ->> 'source', '') !~ '^[a-z0-9][a-z0-9._-]{0,62}$' or jsonb_typeof(body -> 'values') is distinct from 'object' or (select count(*) from jsonb_object_keys(body -> 'values')) not between 1 and 40 then
      raise sqlstate 'PT422' using message = 'Send source, at and 1 to 40 values.'; end if;
    if body ->> 'at' !~ '(Z|[+-]\d\d:?\d\d)$' then raise sqlstate 'PT422' using message = 'Readings must carry a time zone.'; end if;
    begin t := (body ->> 'at')::timestamptz; exception when others then raise sqlstate 'PT422' using message = 'Unreadable time.'; end;
    if t is null or t not between now() - interval '24 hours' and now() + interval '2 minutes' then raise sqlstate 'PT422' using message = 'Readings must be from the last 24 hours.'; end if;
    for k, v in select * from jsonb_each(body -> 'values') loop
      if jsonb_typeof(v) <> 'number' or abs(v::text::numeric) > 1e18 or length(k) > 64 then raise sqlstate 'PT422' using message = 'Implausible value.'; end if;
    end loop;
    insert into cloud.sources as s (id, app) values (body ->> 'source', app) on conflict (id) do update set last_seen = case when s.app = excluded.app then now() else s.last_seen end returning s.app into owner_app;
    if owner_app <> app then raise sqlstate 'PT403' using message = 'That source belongs to another application.'; end if;
    insert into cloud.metrics (source, name, at, value) select body ->> 'source', e.key, t, e.value::text::double precision from jsonb_each(body -> 'values') e on conflict do nothing;
    return jsonb_build_object('stored', (select count(*) from jsonb_object_keys(body -> 'values')));
  elsif what = 'errors' then
    if coalesce(body ->> 'level', '') !~ '^(warning|error|critical)$' or length(coalesce(body ->> 'message', '')) not between 1 and 2000 or coalesce(body ->> 'trace_id', repeat('0', 32)) !~ '^[0-9a-f]{32}$' then
      raise sqlstate 'PT422' using message = 'Send level, message and perhaps trace_id.'; end if;
    if not cloud.within_limit('errors', app, 300, 60) then return cloud.refuse(429, 'Too many. Try again in a minute.'); end if;
    insert into cloud.error_logs (app, level, message, trace_id) values (app, body ->> 'level', body ->> 'message', body ->> 'trace_id');
  elsif what = 'integrity' then
    if jsonb_typeof(body -> 'record') is distinct from 'object' or body ->> 'scenario' is null or body ->> 'build' is null or body ->> 'verdict' is null or length((body - 'record')::text) > 400 then
      raise sqlstate 'PT422' using message = 'Send scenario, build, verdict and record.'; end if;
    hash := encode(sha256(convert_to((body -> 'record')::text, 'UTF8')), 'hex');
    insert into cloud.integrity_reports (sha256, scenario, build, verdict, record) values (hash, body ->> 'scenario', body ->> 'build', body ->> 'verdict', body -> 'record') on conflict on constraint integrity_reports_sha256_key do nothing;
    get diagnostics n = row_count; return jsonb_build_object('stored', n);
  elsif what = 'deployments' then
    if coalesce(body ->> 'status', '') !~ '^(deployed|failed|rolled_back)$' or length(coalesce(body ->> 'version', '')) not between 1 and 80 then raise sqlstate 'PT422' using message = 'Send version and status.'; end if;
    insert into cloud.deployments (app, version, status, detail) values (app, body ->> 'version', body ->> 'status', left(coalesce(body ->> 'detail', ''), 500));
  else raise sqlstate 'PT404' using message = 'Nothing here.'; end if;
  return jsonb_build_object('stored', 1);
end $$;

create function public.canary_new(app text, body text) returns jsonb language plpgsql security definer set search_path = '' as $$
#variable_conflict use_variable
declare gone jsonb; c cloud.canaries;
begin
  with d as (delete from cloud.canaries x where x.app = app and x.id not in (select y.id from cloud.canaries y where y.app = app order by y.created_at desc limit 49) returning x.id)
    select coalesce(jsonb_agg(d.id), '[]') into gone from d;
  insert into cloud.canaries (app, body) values (app, decode(body, 'base64')) returning * into c;
  return jsonb_build_object('id', c.id, 'created_at', c.created_at, 'path', 'canaries/' || c.object, 'expired', gone);
end $$;

create function public.canary_read(app text, canary uuid, place text) returns jsonb language plpgsql stable security definer set search_path = '' as $$
#variable_conflict use_variable
declare c cloud.canaries; r record;
begin
  select * into c from cloud.canaries x where x.id = canary and x.app = app;
  if c.id is null then return null; end if;
  if place = 'database' then return jsonb_build_object('body', cloud.b64(c.body)); end if;
  if place = 'objects' then return jsonb_build_object('path', 'canaries/' || c.object); end if;
  select rc.body, b.id, b.started_at into r from cloud.restored_canaries rc join cloud.backups b on b.id = rc.backup_id where rc.canary = c.id order by b.id desc limit 1;
  return case when place = 'restored' and r.id is not null then jsonb_build_object('body', cloud.b64(r.body), 'drill', r.id, 'at', r.started_at) end;
end $$;

create function public.drill_ask(app text) returns jsonb language plpgsql security definer set search_path = '' as $$
begin
  if not cloud.within_limit('drill', app, 6, 3600) then return cloud.refuse(429, 'At most six an hour.'); end if;
  insert into cloud.settings (key, value) values ('request_drill', 'true') on conflict (key) do update set updated_at = now();
  return jsonb_build_object('requested', true);
end $$;

-- What the backup program reports, and what it needs to know: which objects exist and whether somebody asked for a run.
create function public.backup_state() returns jsonb language sql stable security definer set search_path = '' as $$
  select jsonb_build_object('hours_since_last', (select extract(epoch from now() - max(b.started_at)) / 3600 from cloud.backups b where b.ok and b.kind = 'drill' and b.database = 'supabase'),
    'asked', coalesce((select jsonb_agg(s.key) from cloud.settings s where s.key in ('request_backup', 'request_drill')), '[]'),
    'objects', coalesce((select jsonb_agg(jsonb_build_object('path', o.name, 'bytes', (o.metadata ->> 'size')::bigint)) from storage.objects o where o.bucket_id = 'files'), '[]')) $$;

create function public.backup_done(body jsonb) returns jsonb language plpgsql security definer set search_path = '' as $$
declare b bigint;
begin
  insert into cloud.backups (database, kind, started_at, finished_at, ok, file, bytes, sha256, detail)
    values ('supabase', body ->> 'kind', (body ->> 'started_at')::timestamptz, now(), (body ->> 'ok')::boolean, body ->> 'file', (body ->> 'bytes')::bigint, body ->> 'sha256', left(coalesce(body ->> 'detail', ''), 300)) returning id into b;
  insert into cloud.restored_canaries (backup_id, canary, body)
    select b, c.id, decode(x ->> 'body', 'base64') from jsonb_array_elements(coalesce(body -> 'canaries', '[]')) x join cloud.canaries c on c.id = (x ->> 'id')::uuid;
  perform cloud.report('backup:failed', not (body ->> 'ok')::boolean, 'A backup or restore drill failed', coalesce(body ->> 'detail', ''));
  delete from cloud.settings where key = 'request_backup' or (key = 'request_drill' and body ->> 'kind' = 'drill');
  return jsonb_build_object('id', b);
end $$;

create function public.deletions(done text[] default '{}') returns jsonb language plpgsql security definer set search_path = '' as $$
begin
  delete from cloud.object_deletions d where d.path = any (done);
  return coalesce((select jsonb_agg(d.path) from (select path from cloud.object_deletions order by asked_at limit 200) d), '[]');
end $$;

-- For a watcher outside, which needs no account: yes or no only. The watcher inside raises every alert, so its own silence
-- has to be noticed here. Security incidents don't count: a stranger could cause those on purpose and read the effect.
create function public.uptime() returns jsonb language sql stable security definer set search_path = '' as $$
  select jsonb_build_object('database', true, 'monitoring', coalesce((select updated_at > now() - interval '5 minutes' from cloud.settings where key = 'watched'), false),
    'healthy', not exists (select 1 from cloud.incidents where resolved_at is null and severity = 'critical' and subject not like 'security:%')) $$;

-- A lost second factor: checks one recovery code and uses it up. The Edge Function "account" then removes the factor.
create function public.recovery_code_use(person uuid, code text) returns boolean language plpgsql security definer set search_path = '' as $$
declare good boolean;
begin
  if not cloud.within_limit('recovery', person::text, 10, 900) then return false; end if;
  update cloud.recovery_codes r set used_at = now() where r.user_id = person and r.used_at is null
    and r.code_hash = encode(sha256(convert_to(person || ':' || lower(btrim(code)), 'UTF8')), 'hex');
  good := found;
  perform cloud.event(case when good then 'recovery_code_used' else 'recovery_code_refused' end, person);
  return good;
end $$;
create function public.may_try(person uuid) returns boolean language sql security definer set search_path = '' as $$ select cloud.within_limit('reauth', person::text, 10, 900) $$;
create function public.event_note(kind text, person uuid default null) returns void language sql security definer set search_path = '' as $$ select cloud.event(kind, person) $$;

-- --- Administration ------------------------------------------------------------------------------------------------

create function cloud.audit(action text, target text default null, detail jsonb default '{}') returns void language sql set search_path = '' as $$
  insert into cloud.audit_log (actor, action, target, detail) values (auth.uid()::text, action, target, detail) $$;

create function cloud.sync_totals() returns jsonb language sql stable security definer set search_path = '' as $$
  select coalesce(jsonb_agg(jsonb_build_object('app', a.id, 'consenting_users', (select count(*) from cloud.consents c where c.app = a.id and c.revoked_at is null),
    'items', (select count(*) from cloud.sync_items i where i.app = a.id and not i.deleted), 'bytes', (select coalesce(sum(length(i.body)), 0) from cloud.sync_items i where i.app = a.id),
    'file_bytes', (select coalesce(sum(b.bytes), 0) from cloud.blobs b where b.app = a.id), 'last_change', (select max(h.updated_at) from cloud.sync_heads h where h.app = a.id)) order by a.id), '[]')
  from cloud.apps a where a.sync_mode <> 'none' $$;

-- The one door for the portal. It needs an administrator whose second factor was used in the last 12 hours, shows accounts
-- by metadata and synchronised data by totals only, and writes down every change.
create function public.admin(what text, args jsonb default '{}') returns jsonb language plpgsql security definer set search_path = '' as $$
declare uid uuid := auth.uid(); out jsonb; about text := args ->> 'id'; old jsonb; seconds int; hours int; target uuid; new_scopes text[];
begin
  if uid is null then raise sqlstate 'PT401' using message = 'Sign in first.'; end if;
  if not exists (select 1 from cloud.admins a where a.user_id = uid) then
    perform cloud.event('admin_refused', uid); return cloud.refuse(403, 'Administrators only.');
  end if;
  if auth.jwt() ->> 'aal' is distinct from 'aal2' or not exists (select 1 from jsonb_array_elements(auth.jwt() -> 'amr') m
      where m ->> 'method' = 'totp' and to_timestamp((m ->> 'timestamp')::bigint) > now() - interval '12 hours') then
    return cloud.refuse(403, 'This needs a sign-in with your second factor.');
  end if;
  perform cloud.person();
  perform cloud.count_call('route', 'admin/' || left(what, 40));

  case what
  when 'overview' then return jsonb_build_object(
    'accounts', (select jsonb_build_object('registered', count(*), 'confirmed', count(*) filter (where u.email_confirmed_at is not null), 'suspended', count(*) filter (where u.banned_until > now()),
      'second_factor', count(*) filter (where exists (select 1 from auth.mfa_factors f where f.user_id = u.id and f.status = 'verified'))) from auth.users u),
    'active_users', (select jsonb_build_object('day', count(distinct s.user_id) filter (where x.seen > now() - interval '1 day'), 'month', count(distinct s.user_id) filter (where x.seen > now() - interval '30 days'), 'devices', count(*))
      from auth.sessions s left join cloud.devices d on d.session_id = s.id cross join lateral (select greatest(d.last_seen_at, s.refreshed_at at time zone 'utc', s.created_at) as seen) x),
    'sync', cloud.sync_totals(), 'usage', cloud.usage(), 'plan', (select value from cloud.settings where key = 'plan'),
    'watched_at', (select updated_at from cloud.settings where key = 'watched'),
    'incidents_open', (select count(*) from cloud.incidents where resolved_at is null),
    'backups', coalesce((select jsonb_agg(to_jsonb(b)) from (select distinct on (database, kind) database, kind, finished_at, ok, bytes, detail from cloud.backups where finished_at is not null order by database, kind, started_at desc) b), '[]'),
    'requests_last_hour', (select jsonb_build_object('total', coalesce(sum(count), 0), 'errors', coalesce(sum(count) filter (where status >= 500), 0), 'mean_ms', sum(total_ms) / nullif(sum(count), 0), 'max_ms', max(max_ms)) from cloud.request_stats where minute > now() - interval '1 hour'),
    'deployments', coalesce((select jsonb_agg(to_jsonb(d)) from (select distinct on (app) app, version, status, at from cloud.deployments order by app, at desc) d), '[]'));
  when 'sync' then return jsonb_build_object('totals', cloud.sync_totals(), 'outcomes', coalesce((select jsonb_agg(to_jsonb(x)) from (
    select app, outcome, sum(count) filter (where minute > now() - interval '1 hour') as hour, sum(count) as day from cloud.sync_stats where minute > now() - interval '24 hours' group by 1, 2 order by 1, 2) x), '[]'));
  when 'sources' then return coalesce((select jsonb_agg(to_jsonb(x) order by x.id) from (select s.id, s.app, s.last_seen, s.last_seen > now() - interval '3 minutes' as online,
    (select jsonb_object_agg(m.name, m.value) from cloud.metrics m where m.source = s.id and m.at = (select max(m2.at) from cloud.metrics m2 where m2.source = s.id)) as latest from cloud.sources s) x), '[]');
  when 'metrics' then
    -- Averages of the readings actually received; empty buckets are absent, so gaps stay visible.
    hours := least(greatest(coalesce((args ->> 'hours')::int, 1), 1), 168); seconds := greatest(60, hours * 30);
    return jsonb_build_object('bucket_seconds', seconds, 'points', coalesce((select jsonb_agg(to_jsonb(x) order by x.at) from (select date_bin(make_interval(secs => seconds), m.at, 'epoch') as at, avg(m.value) as value, max(m.value) as max, count(*) as readings
      from cloud.metrics m where m.source = args ->> 'source' and m.name = args ->> 'name' and m.at > now() - make_interval(hours => hours) group by 1) x), '[]'));
  when 'incidents' then return coalesce((select jsonb_agg(to_jsonb(i)) from (select * from cloud.incidents order by (resolved_at is null) desc, opened_at desc limit 100) i), '[]');
  when 'incident.acknowledge' then
    update cloud.incidents i set acknowledged_at = now(), acknowledged_by = uid where i.id = (args ->> 'id')::bigint and i.acknowledged_at is null;
    if not found then raise sqlstate 'PT404' using message = 'No such open incident.'; end if;
  when 'security' then return jsonb_build_object('events', coalesce((select jsonb_agg(to_jsonb(e)) from (select e.id, e.at, e.kind, e.user_id, e.detail from cloud.security_events e order by e.id desc limit 200) e), '[]'),
    'audit', coalesce((select jsonb_agg(to_jsonb(a)) from (select * from cloud.audit_log order by id desc limit 200) a), '[]'));
  when 'logs' then return jsonb_build_object('errors', coalesce((select jsonb_agg(to_jsonb(e)) from (select * from cloud.error_logs order by id desc limit 200) e), '[]'),
    'requests', coalesce((select jsonb_agg(to_jsonb(r)) from (select route, sum(count) as count, sum(count) filter (where status >= 400 and status < 500) as refused, sum(count) filter (where status >= 500) as failed,
      sum(total_ms) / sum(count) as mean_ms, max(max_ms) as max_ms from cloud.request_stats where minute > now() - interval '24 hours' group by route order by 2 desc limit 50) r), '[]'));
  when 'data' then return jsonb_build_object('usage', cloud.usage(), 'plan', (select value from cloud.settings where key = 'plan'),
    'tables', (select jsonb_agg(to_jsonb(t)) from (select c.relname as name, pg_total_relation_size(c.oid) as bytes, greatest(c.reltuples, 0)::bigint as rows from pg_class c where c.relnamespace = 'cloud'::regnamespace and c.relkind = 'r' order by 2 desc limit 12) t),
    'backups', coalesce((select jsonb_agg(to_jsonb(b)) from (select id, database, kind, started_at, finished_at, ok, bytes, left(sha256, 12) as sha256, detail from cloud.backups order by started_at desc limit 60) b), '[]'),
    'integrity', coalesce((select jsonb_agg(to_jsonb(r)) from (select id, received_at, scenario, build, verdict, left(sha256, 12) as sha256 from cloud.integrity_reports order by id desc limit 100) r), '[]'));
  when 'backup.request' then
    if args ->> 'kind' is null or args ->> 'kind' not in ('backup', 'drill') then raise sqlstate 'PT422' using message = 'backup or drill.'; end if;
    insert into cloud.settings (key, value) values ('request_' || (args ->> 'kind'), 'true') on conflict (key) do update set updated_at = now();
  when 'apps' then return jsonb_build_object('apps', (select jsonb_agg(to_jsonb(a) order by a.id) from cloud.apps a), 'flags', coalesce((select jsonb_agg(to_jsonb(f) order by f.app, f.key) from cloud.flags f), '[]'),
    'credentials', coalesce((select jsonb_agg(to_jsonb(c) - 'secret_hash' order by c.created_at desc) from cloud.app_credentials c), '[]'));
  when 'app.configure' then
    perform cloud.parts(args ->> 'min_version'), cloud.parts(args ->> 'latest_version');
    if jsonb_typeof(args -> 'config') is distinct from 'object' then raise sqlstate 'PT422' using message = 'The configuration must be a JSON object.'; end if;
    select jsonb_build_object('min_version', a.min_version, 'latest_version', a.latest_version, 'config', a.config) into old from cloud.apps a where a.id = args ->> 'id' for update;
    if old is null then raise sqlstate 'PT404' using message = 'No such application.'; end if;
    update cloud.apps a set min_version = args ->> 'min_version', latest_version = args ->> 'latest_version', config = args -> 'config', updated_at = now() where a.id = args ->> 'id';
    args := jsonb_build_object('before', old, 'after', args);
  when 'flag.set' then
    perform cloud.parts(args ->> 'min_version');
    if coalesce(args ->> 'key', '') !~ '^[a-z][a-z0-9_]{1,48}$' or not exists (select 1 from cloud.apps a where a.id = args ->> 'app') or (args ->> 'rollout')::int not between 0 and 100 then
      raise sqlstate 'PT422' using message = 'Unknown application, or unusable name or percentage.'; end if;
    insert into cloud.flags (app, key, enabled, rollout, min_version, description) values (args ->> 'app', args ->> 'key', (args ->> 'enabled')::boolean, (args ->> 'rollout')::int, args ->> 'min_version', left(coalesce(args ->> 'description', ''), 200))
      on conflict (app, key) do update set enabled = excluded.enabled, rollout = excluded.rollout, min_version = excluded.min_version, description = excluded.description, updated_at = now();
    about := (args ->> 'app') || '/' || (args ->> 'key');
  when 'credential.create' then
    select array_agg(s order by s) into new_scopes from jsonb_array_elements_text(args -> 'scopes') s;
    if new_scopes is null or not new_scopes <@ array['metrics', 'errors', 'integrity', 'deployments', 'verify', 'backup', 'collect'] or length(btrim(coalesce(args ->> 'label', ''))) not between 1 and 60
       or not exists (select 1 from cloud.apps a where a.id = args ->> 'app') then raise sqlstate 'PT422' using message = 'Unknown application or scope, or no label.'; end if;
    out := cloud.new_credential(args ->> 'app', args ->> 'label', new_scopes); about := out ->> 'id';     -- shown once; only its hash is kept
  when 'credential.revoke' then
    update cloud.app_credentials c set revoked_at = now() where c.id = (args ->> 'id')::uuid and c.revoked_at is null;
  when 'accounts' then return coalesce((select jsonb_agg(to_jsonb(x)) from (
    -- The email is masked: the portal needs to tell accounts apart, not to read a mailing list.
    select u.id, left(u.email, 2) || '***@' || split_part(u.email, '@', 2) as email, case when a.user_id is null then 'user' else 'admin' end as role, u.email_confirmed_at is not null as confirmed, u.created_at,
      exists (select 1 from auth.mfa_factors f where f.user_id = u.id and f.status = 'verified') as second_factor, u.banned_until > now() as suspended, coalesce(s.devices, 0) as devices, greatest(s.last_seen, u.last_sign_in_at) as last_seen
    from auth.users u left join cloud.admins a on a.user_id = u.id
    left join lateral (select count(*) as devices, max(greatest(d.last_seen_at, s.refreshed_at at time zone 'utc')) as last_seen from auth.sessions s left join cloud.devices d on d.session_id = s.id where s.user_id = u.id) s on true
    order by u.created_at desc limit 200) x), '[]');
  when 'devices' then return coalesce((select jsonb_agg(to_jsonb(x)) from (select left(s.user_id::text, 8) as account, coalesce(d.name, 'Unknown device') as name, d.app, s.created_at, greatest(d.last_seen_at, s.refreshed_at at time zone 'utc', s.created_at) as last_seen
    from auth.sessions s left join cloud.devices d on d.session_id = s.id order by 5 desc limit 200) x), '[]');
  when 'account.suspend', 'account.reinstate', 'account.sign-out' then
    target := (args ->> 'id')::uuid;
    if target = uid then raise sqlstate 'PT409' using message = 'Not on your own account.'; end if;
    if length(btrim(coalesce(args ->> 'reason', ''))) not between 3 and 200 then raise sqlstate 'PT422' using message = 'Give a reason.'; end if;
    if not exists (select 1 from auth.users u where u.id = target) then raise sqlstate 'PT404' using message = 'No such account.'; end if;
    if what <> 'account.sign-out' then update auth.users u set banned_until = case when what = 'account.suspend' then now() + interval '100 years' end where u.id = target; end if;
    if what <> 'account.reinstate' then delete from auth.sessions s where s.user_id = target; end if;
  when 'settings' then return jsonb_build_object('maintenance_notice', (select value from cloud.settings where key = 'maintenance_notice'));
  when 'settings.change' then
    if length(coalesce(args ->> 'maintenance_notice', '')) > 300 then raise sqlstate 'PT422' using message = 'At most 300 characters.'; end if;
    update cloud.settings s set value = to_jsonb(coalesce(args ->> 'maintenance_notice', '')), updated_at = now() where s.key = 'maintenance_notice';
  else raise sqlstate 'PT404' using message = 'Nothing here.';
  end case;
  perform cloud.audit(what, about, args - 'id');
  return coalesce(out, '{"done": true}');
end $$;

create function cloud.new_credential(app_id text, label text, scopes text[]) returns jsonb language plpgsql set search_path = '' as $$
declare secret text := 'pca_' || translate(encode(extensions.gen_random_bytes(32), 'base64'), '+/=', '-_'); new_id uuid;
begin
  insert into cloud.app_credentials (app, label, secret_hash, scopes) values (app_id, btrim(label), encode(sha256(convert_to(secret, 'UTF8')), 'hex'), scopes) returning id into new_id;
  return jsonb_build_object('id', new_id, 'secret', secret);
end $$;

-- --- Who may call what: nobody, except as listed here --------------------------------------------------------------------
revoke all on all functions in schema public, cloud from public, anon, authenticated;
grant execute on function public.me(), public.device_hello(text, text), public.devices(), public.device_end(uuid), public.recovery_codes_new(), public.export_me(),
  public.consent_give(text, text), public.consent_withdraw(text), public.sync_push(text, jsonb), public.sync_pull(text, bigint), public.sync_versions(text, uuid), public.sync_report(text, text),
  public.file_begin(text, text, int), public.file_done(text, text), public.file_path(text, text), public.admin(text, jsonb) to authenticated;
grant execute on function public.app_config(text, text, text) to anon, authenticated;
grant execute on function public.machine(text, text, text), public.may_try(uuid), public.note(text, int, double precision, text, text), public.ingest(text, text, jsonb), public.canary_new(text, text), public.canary_read(text, uuid, text),
  public.drill_ask(text), public.backup_state(), public.backup_done(jsonb), public.deletions(text[]), public.uptime(), public.recovery_code_use(uuid, text), public.event_note(text, uuid) to service_role;
-- What the functions above that run with the caller's own rights need inside "cloud", which the web API doesn't reach.
grant execute on function cloud.person(), cloud.within_limit(text, text, int, int, int), cloud.count_call(text, text, int, int, double precision), cloud.refuse(int, text), cloud.sync_app(text), cloud.consented(uuid, text),
  cloud.b64(bytea), cloud.item(cloud.sync_items), cloud.decode_change(text, jsonb), cloud.restored_at(), cloud.stored_bytes(), cloud.object_exists(text), cloud.event(text, uuid, jsonb) to authenticated;
alter default privileges in schema public revoke execute on functions from public, anon, authenticated;
