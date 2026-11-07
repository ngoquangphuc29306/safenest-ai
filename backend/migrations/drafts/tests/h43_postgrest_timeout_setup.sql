-- LOCAL disposable database ONLY (Phase III-H4.3). Synthetic objects for the PostgREST statement_timeout experiments.
-- Creates schema h43 (NOT exposed through the API) and h43_* RPCs in public, plus a path-scoped pre-request function.
-- It does NOT touch any real Legal RAG object, role grant or migration. Undo with h43_postgrest_timeout_teardown.sql.
\set ON_ERROR_STOP on
begin;
create schema h43;
grant usage on schema h43 to anon, authenticated, service_role;
create table h43.cfg(k text primary key, v text not null);
insert into h43.cfg values ('legal', '0');
grant select on h43.cfg to anon, authenticated, service_role;

create function public.h43_sleep_plain(p_seconds numeric default 3) returns text
language plpgsql as $$ begin perform pg_sleep(p_seconds); return 'completed'; end $$;
-- negative control: function-level SET (already shown ineffective with psql in H4.2)
create function public.h43_sleep_fnset(p_seconds numeric default 3) returns text
language plpgsql set statement_timeout='1s' as $$ begin perform pg_sleep(p_seconds); return 'completed'; end $$;
-- routes the pre-request hook keys on
create function public.h43_sleep_guarded_1s(p_seconds numeric default 3) returns text
language plpgsql as $$ begin perform pg_sleep(p_seconds); return 'completed'; end $$;
create function public.h43_sleep_guarded_3s(p_seconds numeric default 10) returns text
language plpgsql as $$ begin perform pg_sleep(p_seconds); return 'completed'; end $$;
create function public.h43_sleep_guarded_5s(p_seconds numeric default 10) returns text
language plpgsql as $$ begin perform pg_sleep(p_seconds); return 'completed'; end $$;
-- leak probes: what timeout does THIS request see, and which backend served it
create function public.h43_probe() returns jsonb language sql stable as $$
  select jsonb_build_object('statement_timeout', current_setting('statement_timeout'), 'pid', pg_backend_pid(),
                            'role', current_user, 'path', current_setting('request.path', true)) $$;

-- The hook: runs for EVERY PostgREST request, sets a transaction-local timeout only for the listed RPC paths.
create function h43.pre_request() returns void language plpgsql as $$
declare path text := current_setting('request.path', true);
begin
  perform set_config('statement_timeout', case path
      when '/rpc/h43_sleep_guarded_1s' then '1s'
      when '/rpc/h43_sleep_guarded_3s' then '3s'
      when '/rpc/h43_sleep_guarded_5s' then '5s'
      when '/rpc/legal_rag_search' then (select v from h43.cfg where k = 'legal')
      when '/rpc/legal_rag_lexical_search' then (select v from h43.cfg where k = 'legal')
      when '/rpc/legal_rag_exact_lookup' then (select v from h43.cfg where k = 'legal')
      else current_setting('statement_timeout') end, true);
end $$;
grant execute on function h43.pre_request() to anon, authenticated, service_role;
grant execute on function public.h43_sleep_plain, public.h43_sleep_fnset, public.h43_sleep_guarded_1s,
  public.h43_sleep_guarded_3s, public.h43_sleep_guarded_5s, public.h43_probe to service_role;
commit;
