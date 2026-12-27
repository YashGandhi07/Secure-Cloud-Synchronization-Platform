-- Everything lives in the schema "cloud", which the web API doesn't expose. Applications can only call the functions in
-- "public" that 20261226000002_functions.sql grants to them; row-level security applies underneath as a second barrier.
create schema cloud;
revoke all on schema cloud from public;
create extension if not exists pg_cron;
create extension if not exists pg_net;

create table cloud.admins (user_id uuid primary key references auth.users on delete cascade, created_at timestamptz not null default now());
create table cloud.devices (
  session_id uuid primary key references auth.sessions on delete cascade, user_id uuid not null references auth.users on delete cascade,
  name text not null check (length(name) between 1 and 80), app text, last_seen_at timestamptz not null default now()
);
create index on cloud.devices (user_id);
create table cloud.recovery_codes (
  user_id uuid not null references auth.users on delete cascade, code_hash text not null, used_at timestamptz, primary key (user_id, code_hash)
);
create table cloud.security_events (
  id bigint generated always as identity primary key, at timestamptz not null default now(),
  kind text not null, user_id uuid references auth.users on delete set null, client_hmac text, detail jsonb not null default '{}'
);
create index on cloud.security_events (at desc);
create index on cloud.security_events (user_id);
create table cloud.audit_log (
  id bigint generated always as identity primary key, at timestamptz not null default now(),
  actor text not null, action text not null, target text, detail jsonb not null default '{}'
);
create table cloud.rate_limits (key text primary key, window_start timestamptz not null, count int not null);
create table cloud.settings (key text primary key, value jsonb not null, updated_at timestamptz not null default now());

-- Applications, their configuration and their credentials
create table cloud.apps (
  id text primary key check (id ~ '^[a-z][a-z0-9-]{1,30}$'), name text not null,
  sync_mode text not null check (sync_mode in ('none', 'encrypted', 'plain')),
  min_version text not null default '0.0.0', latest_version text not null default '0.0.0',
  config jsonb not null default '{}', updated_at timestamptz not null default now()
);
create table cloud.flags (
  app text not null references cloud.apps, key text not null check (key ~ '^[a-z][a-z0-9_]{1,48}$'),
  enabled boolean not null default false, rollout int not null default 100 check (rollout between 0 and 100),
  min_version text not null default '0.0.0', description text not null default '',
  updated_at timestamptz not null default now(), primary key (app, key)
);
create table cloud.app_credentials (
  id uuid primary key default gen_random_uuid(), app text not null references cloud.apps, label text not null,
  secret_hash text not null unique, scopes text[] not null,
  created_at timestamptz not null default now(), last_used_at timestamptz, revoked_at timestamptz
);
create index on cloud.app_credentials (app);

-- Consent and synchronisation
create table cloud.consents (
  user_id uuid not null references auth.users on delete cascade, app text not null references cloud.apps,
  policy_version text not null, granted_at timestamptz not null default now(), revoked_at timestamptz,
  primary key (user_id, app)
);
create table cloud.sync_heads (
  user_id uuid not null references auth.users on delete cascade, app text not null references cloud.apps,
  head bigint not null default 0, updated_at timestamptz not null default now(), primary key (user_id, app)
);
create table cloud.sync_items (
  user_id uuid not null references auth.users on delete cascade, app text not null references cloud.apps, id uuid not null,
  kind text not null, body bytea, version int not null, seq bigint not null, deleted boolean not null default false,
  blobs text[] not null default '{}', updated_at timestamptz not null default now(), primary key (user_id, app, id)
);
create index on cloud.sync_items (user_id, app, seq);
-- Replaced versions, so a bad edit or a wrong merge can be undone from any device.
create table cloud.sync_history (
  user_id uuid not null, app text not null, id uuid not null, version int not null, kind text not null, body bytea,
  blobs text[] not null default '{}', updated_at timestamptz not null, primary key (user_id, app, id, version),
  foreign key (user_id, app, id) references cloud.sync_items on delete cascade
);
-- File contents, in pieces of at most 4 MB. The bytes are in Storage at files/<user>/<object>; object names are never used twice.
create table cloud.blobs (
  user_id uuid not null references auth.users on delete cascade, app text not null references cloud.apps, sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  object uuid not null unique default gen_random_uuid(), bytes int not null check (bytes between 1 and 4194304), ready boolean not null default false,
  created_at timestamptz not null default now(), primary key (user_id, app, sha256)
);
create table cloud.object_deletions (path text primary key, asked_at timestamptz not null default now());
create function cloud.queue_object_deletion() returns trigger language plpgsql security definer set search_path = '' as $$
  begin insert into cloud.object_deletions (path) values (old.user_id || '/' || old.object) on conflict do nothing; return old; end $$;
create trigger blob_deleted after delete on cloud.blobs for each row execute function cloud.queue_object_deletion();
create table cloud.sync_stats (minute timestamptz not null, app text not null references cloud.apps, outcome text not null, count int not null, primary key (minute, app, outcome));

-- Operations
create table cloud.sources (
  id text primary key, app text not null references cloud.apps, description text not null default '',
  first_seen timestamptz not null default now(), last_seen timestamptz not null default now()
);
create table cloud.metrics (
  source text not null references cloud.sources on delete cascade, name text not null, at timestamptz not null,
  value double precision not null, primary key (source, name, at)
);
create table cloud.incidents (
  id bigint generated always as identity primary key, subject text not null, severity text not null check (severity in ('warning', 'critical')),
  title text not null, detail text not null default '', opened_at timestamptz not null default now(),
  acknowledged_at timestamptz, acknowledged_by text, resolved_at timestamptz
);
create unique index one_open_incident on cloud.incidents (subject) where resolved_at is null;
create table cloud.breaches (subject text primary key, count int not null);   -- consecutive bad observations
create table cloud.error_logs (
  id bigint generated always as identity primary key, at timestamptz not null default now(), app text not null references cloud.apps,
  level text not null check (level in ('warning', 'error', 'critical')), message text not null, trace_id text
);
create index on cloud.error_logs (at desc);
-- One row per request, summed up every minute: a shared counter would make all requests of a minute wait for each other.
create table cloud.calls (at timestamptz not null default now(), kind text not null, what text not null, status int not null, n int not null default 1, ms double precision not null default 0);
create table cloud.request_stats (
  minute timestamptz not null, route text not null, status int not null, count int not null,
  total_ms double precision not null, max_ms double precision not null, primary key (minute, route, status)
);
create table cloud.backups (
  id bigint generated always as identity primary key, database text not null, kind text not null check (kind in ('backup', 'drill')),
  started_at timestamptz not null default now(), finished_at timestamptz, ok boolean, file text, bytes bigint, sha256 text, detail text not null default ''
);
create table cloud.deployments (
  id bigint generated always as identity primary key, at timestamptz not null default now(), app text not null references cloud.apps,
  version text not null, status text not null check (status in ('deployed', 'failed', 'rolled_back')), detail text not null default ''
);
create table cloud.integrity_reports (
  id bigint generated always as identity primary key, received_at timestamptz not null default now(),
  sha256 text not null unique, scenario text not null, build text not null, verdict text not null, record jsonb not null
);
-- Independent verification: a verifier outside this platform stores data it made up, and later reads it back from the
-- live database, from object storage and from a restored backup, comparing with its own copy.
create table cloud.canaries (
  id uuid primary key default gen_random_uuid(), app text not null references cloud.apps, created_at timestamptz not null default now(),
  body bytea not null check (length(body) <= 65536), object uuid not null default gen_random_uuid()
);
create function cloud.queue_canary_deletion() returns trigger language plpgsql security definer set search_path = '' as $$
  begin insert into cloud.object_deletions (path) values ('canaries/' || old.object) on conflict do nothing; return old; end $$;
create trigger canary_deleted after delete on cloud.canaries for each row execute function cloud.queue_canary_deletion();
create table cloud.restored_canaries (
  backup_id bigint not null references cloud.backups on delete cascade, canary uuid not null references cloud.canaries on delete cascade, body bytea not null, primary key (backup_id, canary)
);

-- Row-level security on every table. A table without a policy can't be read or written by any signed-in person at all.
do $$ declare t text; begin
  for t in select tablename from pg_tables where schemaname = 'cloud' loop execute format('alter table cloud.%I enable row level security', t); end loop;
  foreach t in array array['consents', 'sync_heads', 'sync_items', 'sync_history', 'blobs'] loop
    execute format('create policy own on cloud.%I to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()))', t);
    execute format('grant select, insert, update, delete on cloud.%I to authenticated', t);
  end loop;
end $$;
create policy readable on cloud.apps for select to authenticated using (true);
grant select on cloud.apps to authenticated;
grant usage on schema cloud to authenticated;

insert into cloud.apps (id, name, sync_mode) values
  ('platform', 'Cloud platform', 'none'), ('northflint', 'NORTHFLINT', 'plain'), ('integritycore', 'IntegrityCore', 'none');
insert into cloud.settings (key, value) values ('maintenance_notice', '""');

-- Files: a private bucket. People may read their own objects while sync is on; only the server writes or deletes.
insert into storage.buckets (id, name, public, file_size_limit) values ('files', 'files', false, 4194304);
create policy "own files, while sync is on" on storage.objects for select to authenticated using (
  bucket_id = 'files' and (storage.foldername(name))[1] = (select auth.uid())::text and exists (
    select 1 from cloud.blobs b join cloud.consents c on c.user_id = b.user_id and c.app = b.app and c.revoked_at is null
    where b.user_id = (select auth.uid()) and b.ready and b.object::text = storage.filename(name)));

-- Live updates: a private channel per person and application. It carries only "something changed", never content.
create policy "own changes" on realtime.messages for select to authenticated using (
  extension = 'broadcast' and (select realtime.topic()) like 'sync:' || (select auth.uid())::text || ':%');
create function cloud.announce() returns trigger language plpgsql security definer set search_path = '' as $$
  begin
    if new.head > old.head then
      perform realtime.send(jsonb_build_object('head', new.head), 'changed', 'sync:' || new.user_id || ':' || new.app, true);
    end if;
    return null;
  exception when others then return null;   -- a device that hears nothing still asks from time to time; saving must not fail
  end $$;
create trigger announce after update on cloud.sync_heads for each row execute function cloud.announce();
