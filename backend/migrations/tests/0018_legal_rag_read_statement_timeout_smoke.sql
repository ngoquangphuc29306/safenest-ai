-- Read-only state check for 0018 (run AFTER applying 0018 to a disposable LOCAL database). Writes nothing.
-- Proves what catalog inspection can prove; the effect of the setting is proven over HTTP by
-- scripts/h44_real_rpc_timeout_verification.py (the setting does not limit plain SQL sessions).
DO $$
DECLARE f record; n integer:=0;
BEGIN
    FOR f IN SELECT p.oid, p.proname, p.proconfig, p.prosecdef FROM pg_proc p JOIN pg_namespace ns ON ns.oid=p.pronamespace
             WHERE ns.nspname='public' AND p.proname LIKE 'legal_rag\_%' LOOP
        IF f.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup') THEN
            n:=n+1;
            IF NOT (f.proconfig @> ARRAY['statement_timeout=3s'] AND f.proconfig @> ARRAY['search_path=""']) OR f.prosecdef THEN
                RAISE EXCEPTION '% must carry statement_timeout=3s and search_path, and stay SECURITY INVOKER',f.proname;
            END IF;
        ELSIF f.proconfig::text LIKE '%statement_timeout%' THEN
            RAISE EXCEPTION 'other Legal RAG function % must not carry a statement_timeout',f.proname;
        END IF;
        IF has_function_privilege('anon',f.oid,'EXECUTE') OR has_function_privilege('authenticated',f.oid,'EXECUTE')
           OR has_function_privilege('public',f.oid,'EXECUTE') OR NOT has_function_privilege('service_role',f.oid,'EXECUTE') THEN
            RAISE EXCEPTION 'ACL mismatch for %',f.proname;
        END IF;
    END LOOP;
    IF n<>3 THEN RAISE EXCEPTION 'expected exactly three Legal RAG read RPCs, found %',n; END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('authenticator','service_role','anon','authenticated','postgres')
               AND rolconfig::text LIKE '%pgrst.db_pre_request%') THEN
        RAISE EXCEPTION 'a pre-request hook is configured; 0018 must not depend on one';
    END IF;
END $$;
