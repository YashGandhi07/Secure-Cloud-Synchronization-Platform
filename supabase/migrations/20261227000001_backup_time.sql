-- Up to which moment a tested backup exists, so an application can tell "on the server" from "also in a backup". Nothing personal.
create function public.backup_time() returns timestamptz language sql stable security definer set search_path = '' as $$
  select max(b.started_at) from cloud.backups b where b.kind = 'backup' and b.ok and b.database = 'supabase' and cloud.person() is not null
    and exists (select 1 from cloud.backups d where d.kind = 'drill' and d.ok and d.file = b.file) $$;
revoke all on function public.backup_time() from public, anon, authenticated;
grant execute on function public.backup_time() to authenticated;

-- The reference application in examples/notes.
insert into cloud.apps (id, name, sync_mode) values ('notes', 'Notes (example)', 'plain');
