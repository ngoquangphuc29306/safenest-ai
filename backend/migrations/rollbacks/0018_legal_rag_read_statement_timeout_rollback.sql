-- Rollback of 0018: removes ONLY the statement_timeout entry from the three Legal RAG read RPCs. It never drops or replaces a
-- function, never touches data, roles, grants or the other function settings (search_path stays). Safe to run when 0018 is not
-- applied (RESET of an absent setting is a no-op). Forward again by re-running 0018 (idempotent).
BEGIN;
SET LOCAL lock_timeout='5s';
ALTER FUNCTION public.legal_rag_search(text,jsonb,double precision[],integer,text,text,boolean)
    RESET statement_timeout;
ALTER FUNCTION public.legal_rag_lexical_search(text,jsonb,text,integer,text,text)
    RESET statement_timeout;
ALTER FUNCTION public.legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)
    RESET statement_timeout;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public' AND p.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup')
          AND (p.proconfig IS NULL OR p.proconfig::text LIKE '%statement_timeout%' OR NOT (p.proconfig @> ARRAY['search_path=""']))
    ) THEN
        RAISE EXCEPTION '0018 rollback left an unexpected function setting';
    END IF;
END $$;
COMMIT;
