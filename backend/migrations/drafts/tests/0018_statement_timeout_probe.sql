-- Probe: does a function-level SET statement_timeout cancel the function's own long statement on THIS server?
-- Run on a disposable LOCAL PostgreSQL first, then on the approved test project, as the database owner.
-- Creates and drops one throw-away function inside a transaction that is rolled back. Touches no Legal RAG object.
BEGIN;
CREATE FUNCTION public.h41_timeout_probe() RETURNS void
LANGUAGE plpgsql SET statement_timeout='1s' AS $$ BEGIN PERFORM pg_sleep(3); END $$;
DO $$
DECLARE started timestamptz:=clock_timestamp(); cancelled boolean:=false; took interval;
BEGIN
    BEGIN PERFORM public.h41_timeout_probe();
    EXCEPTION WHEN query_canceled THEN cancelled:=true; END;
    took:=clock_timestamp()-started;
    RAISE NOTICE 'statement_timeout probe: %, elapsed %',
        CASE WHEN cancelled THEN 'EFFECTIVE (cancelled by the function-level SET)'
             ELSE 'NOT EFFECTIVE (the 3s sleep ran to completion)' END, took;
END $$;
ROLLBACK;
-- Interpretation: EFFECTIVE only proves the SET works inside a plain SQL session. Repeat through PostgREST
-- (expose a throw-away probe function, call it with the service-role client, then drop it) before trusting 0018.
