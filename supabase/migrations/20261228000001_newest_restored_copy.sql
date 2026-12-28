-- A restored copy of a canary is only ever read from the newest backup. Without this, every backup added another copy of each one.
create or replace function public.backup_done(body jsonb) returns jsonb language plpgsql security definer set search_path = '' as $$
declare b bigint;
begin
  insert into cloud.backups (database, kind, started_at, finished_at, ok, file, bytes, sha256, detail)
    values ('supabase', body ->> 'kind', (body ->> 'started_at')::timestamptz, now(), (body ->> 'ok')::boolean, body ->> 'file', (body ->> 'bytes')::bigint, body ->> 'sha256', left(coalesce(body ->> 'detail', ''), 300)) returning id into b;
  insert into cloud.restored_canaries (backup_id, canary, body)
    select b, c.id, decode(x ->> 'body', 'base64') from jsonb_array_elements(coalesce(body -> 'canaries', '[]')) x join cloud.canaries c on c.id = (x ->> 'id')::uuid;
  delete from cloud.restored_canaries r using cloud.restored_canaries n where n.backup_id = b and n.canary = r.canary and r.backup_id < b;
  perform cloud.report('backup:failed', not (body ->> 'ok')::boolean, 'A backup or restore drill failed', coalesce(body ->> 'detail', ''));
  delete from cloud.settings where key = 'request_backup' or (key = 'request_drill' and body ->> 'kind' = 'drill');
  return jsonb_build_object('id', b);
end $$;
