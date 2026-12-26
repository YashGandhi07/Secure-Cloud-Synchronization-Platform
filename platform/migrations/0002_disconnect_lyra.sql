-- LYRA keeps everything on the device. It isn't part of this platform until its owner decides otherwise, so the server
-- refuses to synchronise it. Nobody had used it: this fails, and changes nothing, if data were there.
do $$ begin
  if exists (select 1 from consents where app = 'lyra') or exists (select 1 from sync_items where app = 'lyra') then
    raise exception 'LYRA data exists; decide what happens to it first';
  end if;
end $$;
update apps set sync_mode = 'none', name = 'LYRA (not connected)', updated_at = now() where id = 'lyra';
-- Its database was always empty. It is no longer made on new servers, backed up or watched; an existing one is left alone.
delete from backups where database = 'lyra';
delete from sources where id = 'db-lyra';
