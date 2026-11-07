-- Phase III-H4.2: which statement_timeout mechanisms actually cancel a running statement? SYNTHETIC, LOCAL disposable
-- database only; every block rolls back. Run EACH block as its own psql session (an error aborts the transaction), e.g.
--   psql -v ON_ERROR_STOP=1 -v VERBOSITY=verbose -f <(single block)  and read the exit code (3 = cancelled, SQLSTATE 57014).
-- Result observed on PostgreSQL 17.11 / pgvector 0.8.2 (3 s sleep, 1 s limit):
--   V1 plpgsql function SET statement_timeout, called inside DO ........ NOT cancelled (3.1 s)
--   V2 plpgsql function SET statement_timeout, top-level SELECT ........ NOT cancelled (3.1 s)
--   V3 function calls set_config('statement_timeout',..,true) itself ... NOT cancelled (3.1 s)
--   V6 language sql function SET statement_timeout, top-level SELECT .. NOT cancelled (3.1 s)
--   V4 SET LOCAL in an earlier statement, then pg_sleep(3) ............. cancelled, 57014 (1.1 s)
--   V5 set_config() in one statement, pg_sleep(3) in the next .......... cancelled, 57014 (1.1 s)
-- V1
begin; create function public.h42_t() returns void language plpgsql set statement_timeout='1s' as $$ begin perform pg_sleep(3); end $$;
do $$ begin perform public.h42_t(); end $$; rollback;
-- V2
begin; create function public.h42_t() returns void language plpgsql set statement_timeout='1s' as $$ begin perform pg_sleep(3); end $$;
select public.h42_t(); rollback;
-- V3
begin; create function public.h42_t() returns void language plpgsql as $$ begin perform set_config('statement_timeout','1s',true); perform pg_sleep(3); end $$;
select public.h42_t(); rollback;
-- V6
begin; create function public.h42_t() returns void language sql set statement_timeout='1s' as $$ select pg_sleep(3) $$;
select public.h42_t(); rollback;
-- V4
begin; set local statement_timeout='1s'; select pg_sleep(3); rollback;
-- V5
begin; select set_config('statement_timeout','1s',true); select pg_sleep(3); rollback;
