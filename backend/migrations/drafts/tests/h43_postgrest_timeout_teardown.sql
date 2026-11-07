-- LOCAL disposable database ONLY. Removes everything h43_postgrest_timeout_setup.sql created and the pre-request setting.
\set ON_ERROR_STOP on
begin;
alter role authenticator reset pgrst.db_pre_request;
drop function if exists public.h43_sleep_plain(numeric), public.h43_sleep_fnset(numeric), public.h43_sleep_guarded_1s(numeric),
  public.h43_sleep_guarded_3s(numeric), public.h43_sleep_guarded_5s(numeric), public.h43_probe();
drop schema if exists h43 cascade;
commit;
notify pgrst, 'reload config';
notify pgrst, 'reload schema';
