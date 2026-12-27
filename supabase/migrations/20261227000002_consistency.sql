-- Once a day: do the tables, their counters and the stored files still agree? Nothing is repaired automatically. A finding opens an
-- incident, and the runbook in docs/OPERATIONS.md says how to look at it.
create function cloud.inconsistencies() returns table (what text, n bigint) language sql stable security definer set search_path = '' as $$
  select 'items ahead of their counter', count(*) from cloud.sync_items i left join cloud.sync_heads h using (user_id, app) where i.seq > coalesce(h.head, 0)
  union all select 'items sharing a position', count(*) from (select 1 from cloud.sync_items i group by i.user_id, i.app, i.seq having count(*) > 1) d
  union all select 'earlier versions not older than the item', count(*) from cloud.sync_history h join cloud.sync_items i using (user_id, app, id) where h.version >= i.version
  union all select 'items whose contents are missing', count(*) from cloud.sync_items i, unnest(i.blobs) c
    where not exists (select 1 from cloud.blobs b where b.user_id = i.user_id and b.app = i.app and b.sha256 = c and b.ready)
  union all select 'contents without their stored object', count(*) from cloud.blobs b where b.ready
    and not exists (select 1 from storage.objects o where o.bucket_id = 'files' and o.name = b.user_id || '/' || b.object and (o.metadata ->> 'size')::bigint = b.bytes)
  union all select 'stored objects nobody refers to', count(*) from storage.objects o where o.bucket_id = 'files' and o.created_at < now() - interval '1 day'
    and not exists (select 1 from cloud.blobs b where o.name = b.user_id || '/' || b.object)
    and not exists (select 1 from cloud.canaries c where o.name = 'canaries/' || c.object)
    and not exists (select 1 from cloud.object_deletions d where d.path = o.name)
$$;
revoke all on function cloud.inconsistencies() from public;

create function cloud.check_consistency() returns void language plpgsql set search_path = '' as $$
declare total bigint; found text;
begin
  select sum(i.n), string_agg(i.n || ' ' || i.what, ', ') filter (where i.n > 0) into total, found from cloud.inconsistencies() i;
  insert into cloud.sources (id, app) values ('supabase', 'platform') on conflict (id) do update set last_seen = now();
  insert into cloud.metrics (source, name, at, value) values ('supabase', 'db.inconsistencies', now(), total) on conflict do nothing;
  perform cloud.report('database:consistency', total > 0, 'The records and the stored files don''t agree', coalesce(found, ''));
end $$;
revoke all on function cloud.check_consistency() from public;

select cron.schedule('consistency', '41 4 * * *', 'select cloud.check_consistency()');
