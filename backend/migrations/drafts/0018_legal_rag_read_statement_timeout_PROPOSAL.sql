-- SUPERSEDED (Phase III-H4.4) by migrations/0018_legal_rag_read_statement_timeout.sql, verified on a disposable LOCAL database.
-- Kept only as history of the rejected-then-corrected design. Do not run this file.
-- PROPOSAL ONLY (Phase III-H4.1). NOT part of the migration chain, NOT applied anywhere, NOT approved.
-- It lives in drafts/ on purpose: a numbered file in this directory could be picked up by a deploy runner.
--
-- Goal: bound PostgreSQL execution of the three Legal RAG read RPCs, per function, never globally on service_role
-- (ingestion and the review worker also use that role). 8s is a TRIAL value chosen for experiments, not a production
-- default; see docs/backend/AI_INTEGRATION_PHASE3H4_1_DATABASE_HNSW_PREPARATION.md for the arithmetic against the
-- httpx read timeout (5s) and the retrieval timeout (10s), which must be changed together with it.
--
-- !! H4.2 LOCAL RESULT (PostgreSQL 17.11, pgvector 0.8.2): the probe printed NOT EFFECTIVE on 3 of 3 runs. A function-level
-- SET statement_timeout (plpgsql or sql function, called inside DO or as a top-level SELECT) and set_config() inside the
-- function do NOT cancel the running RPC; only a setting made by an EARLIER statement takes effect (SQLSTATE 57014).
-- DO NOT APPLY THIS FILE. It is kept as the record of the rejected mechanism. See the H4.2 report for alternatives.
-- !! H4.3 CORRECTION (local PostgREST 16.5 over real HTTP): the direct-SQL result above is TRUE, but a request served by
-- PostgREST IS limited by a function-level SET statement_timeout (synthetic function: cancelled at 1.02 s, SQLSTATE 57014),
-- because PostgREST puts the function's own settings into its per-request prelude statement. The real Legal RAG functions
-- were NOT altered or tested with this file. Still not approved, not applied: see AI_INTEGRATION_PHASE3H4_3_POSTGREST_TIMEOUT.md.
--
-- !! GATE (superseded by the result above): a function-level SET may NOT re-arm the timer of the statement that is already running (the RPC call
-- itself). Do not rely on this file until drafts/tests/0018_statement_timeout_probe.sql shows "EFFECTIVE" on the exact
-- target server version AND the same probe has been repeated through the real PostgREST RPC path.
--
-- Evidence loading is not covered: it is a PostgREST table read (primary-key lookups, <=120 ids), not one of these RPCs.
BEGIN;
SET LOCAL lock_timeout='5s';
ALTER FUNCTION public.legal_rag_search(text,jsonb,double precision[],integer,text,text,boolean)
    SET statement_timeout='8s';
ALTER FUNCTION public.legal_rag_lexical_search(text,jsonb,text,integer,text,text)
    SET statement_timeout='8s';
ALTER FUNCTION public.legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)
    SET statement_timeout='8s';
COMMIT;
-- Rollback (separately approved forward change):
--   ALTER FUNCTION <same three signatures> RESET statement_timeout;
