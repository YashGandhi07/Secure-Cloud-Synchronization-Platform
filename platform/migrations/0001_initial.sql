-- Run as the owner role. The API connects as platform_api: not an owner, so row-level security applies to it.
-- app.mode is 'auth' (sign-in flows), 'admin' (after role and second-factor checks) or unset (one user, app.user_id).

create function current_uid() returns uuid language sql stable
  as $$ select nullif(current_setting('app.user_id', true), '')::uuid $$;
create function current_mode() returns text language sql stable
  as $$ select coalesce(current_setting('app.mode', true), '') $$;

create table users (
  id uuid primary key default gen_random_uuid(),
  email text not null unique check (email = lower(email) and length(email) <= 254),
  email_verified_at timestamptz,
  password_hash text not null,
  display_name text not null default '' check (length(display_name) <= 60),
  role text not null default 'user' check (role in ('user', 'admin')),
  mfa_secret bytea, mfa_enabled boolean not null default false, mfa_last_step bigint,
  disabled_at timestamptz,
  created_at timestamptz not null default now()
);
create table sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references users on delete cascade,
  device_name text not null check (length(device_name) <= 80),
  refresh_hash text not null unique, previous_refresh_hash text,
  generation int not null default 0, received boolean not null default false,  -- has the client used what the last refresh gave it?
  mfa_at timestamptz,
  created_at timestamptz not null default now(), last_seen_at timestamptz not null default now(),
  expires_at timestamptz not null, revoked_at timestamptz
);
create index on sessions (user_id);
create index on sessions (previous_refresh_hash);
create table recovery_codes (
  user_id uuid not null references users on delete cascade, code_hash text not null, used_at timestamptz,
  primary key (user_id, code_hash)
);
create table email_codes (
  email text not null, purpose text not null check (purpose in ('verify', 'reset')),
  code_hash text not null, attempts int not null default 0, expires_at timestamptz not null,
  primary key (email, purpose)
);
create table security_events (
  id bigint generated always as identity primary key, at timestamptz not null default now(),
  kind text not null, user_id uuid references users on delete set null, client_hmac text, detail jsonb not null default '{}'
);
create index on security_events (at desc);
create table audit_log (
  id bigint generated always as identity primary key, at timestamptz not null default now(),
  actor text not null, action text not null, target text, detail jsonb not null default '{}'
);
create table rate_limits (key text primary key, window_start timestamptz not null, count int not null);
create table settings (key text primary key, value jsonb not null, updated_at timestamptz not null default now());

-- Applications, their configuration and their credentials
create table apps (
  id text primary key check (id ~ '^[a-z][a-z0-9-]{1,30}$'), name text not null,
  sync_mode text not null check (sync_mode in ('none', 'encrypted', 'plain')),
  min_version text not null default '0.0.0', latest_version text not null default '0.0.0',
  config jsonb not null default '{}', updated_at timestamptz not null default now()
);
create table flags (
  app text not null references apps, key text not null check (key ~ '^[a-z][a-z0-9_]{1,48}$'),
  enabled boolean not null default false, rollout int not null default 100 check (rollout between 0 and 100),
  min_version text not null default '0.0.0', description text not null default '',
  updated_at timestamptz not null default now(), primary key (app, key)
);
create table app_credentials (
  id uuid primary key default gen_random_uuid(), app text not null references apps, label text not null,
  secret_hash text not null unique, scopes text[] not null,
  created_at timestamptz not null default now(), last_used_at timestamptz, revoked_at timestamptz
);

-- Consent and synchronisation
create table consents (
  user_id uuid not null references users on delete cascade, app text not null references apps,
  policy_version text not null, granted_at timestamptz not null default now(), revoked_at timestamptz,
  primary key (user_id, app)
);
create table sync_heads (
  user_id uuid not null references users on delete cascade, app text not null references apps,
  head bigint not null default 0, updated_at timestamptz not null default now(), primary key (user_id, app)
);
create table sync_items (
  user_id uuid not null references users on delete cascade, app text not null references apps, id uuid not null,
  kind text not null, body bytea, version int not null, seq bigint not null, deleted boolean not null default false,
  blobs text[] not null default '{}', updated_at timestamptz not null default now(), primary key (user_id, app, id)
);
create index on sync_items (user_id, app, seq);
-- Replaced versions, so a bad edit or a wrong merge can be undone from any device.
create table sync_history (
  user_id uuid not null, app text not null, id uuid not null, version int not null, kind text not null, body bytea,
  blobs text[] not null default '{}', updated_at timestamptz not null, primary key (user_id, app, id, version),
  foreign key (user_id, app, id) references sync_items on delete cascade
);
-- File contents, in pieces of at most 4 MB. The bytes live in object storage under a random name.
create table blobs (
  user_id uuid not null references users on delete cascade, app text not null references apps, sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  object uuid not null unique default gen_random_uuid(), bytes int not null, created_at timestamptz not null default now(), primary key (user_id, app, sha256)
);
-- Objects outlive their row by the backup retention, so a restored database still finds its files.
create table object_deletions (object uuid primary key, after timestamptz not null);
create function queue_object_deletion() returns trigger language plpgsql security definer set search_path = pg_catalog, public as $$
  begin insert into public.object_deletions values (old.object, now() + interval '14 days'); return old; end $$;
create trigger blob_deleted after delete on blobs for each row execute function queue_object_deletion();
create table sync_stats (minute timestamptz not null, app text not null references apps, outcome text not null, count int not null, primary key (minute, app, outcome));

-- Operations
create table sources (
  id text primary key, app text not null references apps, description text not null default '',
  first_seen timestamptz not null default now(), last_seen timestamptz not null default now()
);
create table metrics (
  source text not null references sources on delete cascade, name text not null, at timestamptz not null,
  value double precision not null, primary key (source, name, at)
);
create table services (name text primary key, app text not null references apps, url text not null, enabled boolean not null default true);
create table checks (service text not null references services on delete cascade, at timestamptz not null default now(),
  ok boolean not null, latency_ms double precision, detail text not null default '', primary key (service, at));
create table incidents (
  id bigint generated always as identity primary key, subject text not null, severity text not null check (severity in ('warning', 'critical')),
  title text not null, detail text not null default '', opened_at timestamptz not null default now(),
  acknowledged_at timestamptz, acknowledged_by text, resolved_at timestamptz
);
create unique index one_open_incident on incidents (subject) where resolved_at is null;
create table notifications (
  id bigint generated always as identity primary key, incident_id bigint references incidents, subject text not null, body text not null,
  created_at timestamptz not null default now(), sent_at timestamptz, attempts int not null default 0, last_error text
);
create table error_logs (
  id bigint generated always as identity primary key, at timestamptz not null default now(), app text not null references apps,
  level text not null check (level in ('warning', 'error', 'critical')), message text not null, trace_id text
);
create index on error_logs (at desc);
create table request_stats (
  minute timestamptz not null, route text not null, status int not null, count int not null,
  total_ms double precision not null, max_ms double precision not null, primary key (minute, route, status)
);
create table backups (
  id bigint generated always as identity primary key, database text not null, kind text not null check (kind in ('backup', 'drill')),
  started_at timestamptz not null default now(), finished_at timestamptz, ok boolean, file text, bytes bigint, sha256 text, detail text not null default ''
);
create table deployments (
  id bigint generated always as identity primary key, at timestamptz not null default now(), app text not null references apps,
  version text not null, status text not null check (status in ('deployed', 'failed', 'rolled_back')), detail text not null default ''
);
create table integrity_reports (
  id bigint generated always as identity primary key, received_at timestamptz not null default now(),
  sha256 text not null unique, scenario text not null, build text not null, verdict text not null, record jsonb not null
);
create table cloud_resources (id text primary key, name text not null, type text not null, location text not null, seen_at timestamptz not null);
create table cost_snapshots (at timestamptz primary key default now(), month date not null, amount numeric not null, currency text not null, by_service jsonb not null);

-- Independent verification: a verifier outside this platform stores data it made up, and later reads it back from the
-- live database, from object storage and from a restored backup, comparing with its own copy.
create table canaries (
  id uuid primary key default gen_random_uuid(), app text not null references apps, created_at timestamptz not null default now(),
  body bytea not null check (length(body) <= 65536), object uuid not null default gen_random_uuid()
);
create table restored_canaries (
  backup_id bigint not null references backups on delete cascade, canary uuid not null references canaries on delete cascade, body bytea not null, primary key (backup_id, canary)
);

-- Row-level security on everything that belongs to a person
do $$ declare t text; begin
  foreach t in array array['users','sessions','recovery_codes','consents','sync_heads','sync_items','sync_history','blobs'] loop
    execute format('alter table %I enable row level security', t);
  end loop;
end $$;
create policy own on users using (id = current_uid()) with check (id = current_uid());
create policy auth on users using (current_mode() = 'auth') with check (current_mode() = 'auth');
create policy admin_read on users for select using (current_mode() = 'admin');
create policy admin_update on users for update using (current_mode() = 'admin');
create policy own on sessions using (user_id = current_uid()) with check (user_id = current_uid());
create policy auth on sessions using (current_mode() = 'auth') with check (current_mode() = 'auth');
create policy admin_read on sessions for select using (current_mode() = 'admin');
create policy admin_update on sessions for update using (current_mode() = 'admin');
create policy own on recovery_codes using (user_id = current_uid()) with check (user_id = current_uid());
create policy auth on recovery_codes using (current_mode() = 'auth') with check (current_mode() = 'auth');
create policy own on consents using (user_id = current_uid()) with check (user_id = current_uid());
create policy own on sync_heads using (user_id = current_uid()) with check (user_id = current_uid());
create policy own on sync_items using (user_id = current_uid()) with check (user_id = current_uid());
create policy own on sync_history using (user_id = current_uid()) with check (user_id = current_uid());
create policy own on blobs using (user_id = current_uid()) with check (user_id = current_uid());

-- The only thing an administrator can learn about synchronised data: totals per application, never whose or what.
create function sync_totals() returns table (app text, consenting_users bigint, items bigint, bytes bigint, file_bytes bigint, last_change timestamptz)
  language sql stable security definer set search_path = pg_catalog, public as $$
  select a.id, (select count(*) from public.consents c where c.app = a.id and c.revoked_at is null),
    (select count(*) from public.sync_items i where i.app = a.id and not i.deleted),
    (select coalesce(sum(length(i.body)), 0) from public.sync_items i where i.app = a.id),
    (select coalesce(sum(b.bytes), 0) from public.blobs b where b.app = a.id),
    (select max(h.updated_at) from public.sync_heads h where h.app = a.id)
  from public.apps a order by a.id $$;
revoke all on function sync_totals() from public;

grant usage on schema public to platform_api;
grant select, insert, update, delete on all tables in schema public to platform_api;
grant usage on all sequences in schema public to platform_api;
grant execute on function sync_totals() to platform_api;
revoke update, delete, truncate on audit_log, security_events from platform_api;  -- append-only for the API
revoke all on schema_migrations, object_deletions from platform_api;

insert into apps (id, name, sync_mode) values
  ('platform', 'Cloud platform', 'none'), ('northflint', 'NORTHFLINT', 'plain'),
  ('lyra', 'LYRA', 'encrypted'), ('integritycore', 'IntegrityCore', 'none');
insert into settings (key, value) values ('registration_open', 'false'), ('maintenance_notice', '""');
