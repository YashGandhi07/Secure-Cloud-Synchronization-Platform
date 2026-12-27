-- Who makes the backups: may read everything, change nothing. No password here; scripts/credentials.py gives it one.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'backup_reader') then create role backup_reader; end if;
end $$;
alter role backup_reader with login bypassrls connection limit 4;
grant pg_read_all_data to backup_reader;
alter role backup_reader set default_transaction_read_only = on;
alter role backup_reader set statement_timeout = '10min';
