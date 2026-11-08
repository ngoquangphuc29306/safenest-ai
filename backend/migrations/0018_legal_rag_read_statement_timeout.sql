-- 0018: server-side time limit for the three Legal RAG read RPCs (trial value 3s). Additive; no data, body or signature change.
-- Depends on 0015 (legal_rag_search) and 0016 (legal_rag_lexical_search, legal_rag_exact_lookup).
--
-- Mechanism (verified in Phase III-H4.3/H4.4 on PostgREST 16.5 over real HTTP, NOT in plain SQL sessions): PostgREST puts a
-- function's own settings into its per-request prelude statement, so a function-level statement_timeout cancels the RPC with
-- SQLSTATE 57014. A direct SQL session (psql, a pooled connection without PostgREST) is NOT limited by this setting.
-- Scope: exactly these three functions. No ALTER ROLE/DATABASE/SYSTEM, no change to service_role, ingestion RPCs or Auth/Storage.
-- Fails closed: a cancelled read is an error (57014), never an empty result; the repository maps it to a retryable timeout.
-- 3s sits below the 5s client read timeout (no orphaned query) and two attempts (6s) stay below the 10s retrieval timeout.
-- A later CREATE OR REPLACE of any of these functions drops the setting unless it repeats the SET clause.
-- Rollback: rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql (RESET only). Not applied to any hosted project.
BEGIN;
SET LOCAL lock_timeout='5s';

CREATE TEMP TABLE h0018_before ON COMMIT DROP AS
SELECT p.oid, p.proname, md5(p.prosrc) AS body_md5, p.proacl::text AS acl, p.prosecdef
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup');
DO $$
BEGIN
    IF (SELECT count(*) FROM h0018_before)<>3 THEN
        RAISE EXCEPTION '0018 requires exactly one legal_rag_search, legal_rag_lexical_search and legal_rag_exact_lookup (apply 0015 and 0016 first)';
    END IF;
END $$;

ALTER FUNCTION public.legal_rag_search(text,jsonb,double precision[],integer,text,text,boolean)
    SET statement_timeout='3s';
ALTER FUNCTION public.legal_rag_lexical_search(text,jsonb,text,integer,text,text)
    SET statement_timeout='3s';
ALTER FUNCTION public.legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)
    SET statement_timeout='3s';

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM h0018_before b JOIN pg_proc p ON p.oid=b.oid
        WHERE NOT (p.proconfig @> ARRAY['statement_timeout=3s'] AND p.proconfig @> ARRAY['search_path=""'])
           OR md5(p.prosrc)<>b.body_md5 OR p.proacl::text IS DISTINCT FROM b.acl OR p.prosecdef<>b.prosecdef
    ) THEN
        RAISE EXCEPTION '0018 changed more than the statement_timeout setting';
    END IF;
END $$;
COMMIT;
