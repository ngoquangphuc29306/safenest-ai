-- Test-only catalog/ACL smoke. No application data changes; no cloud target.
BEGIN;
DO $$ DECLARE name text; obj oid; role_name text; col smallint; BEGIN
    IF current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_user<>session_user THEN RAISE EXCEPTION 'Disposable B3 owner session required'; END IF;
    IF current_setting('server_version') NOT LIKE '17.11%'
        OR NOT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector' AND extnamespace='extensions'::regnamespace)
        OR to_regclass('auth.users') IS NULL OR to_regclass('storage.objects') IS NULL
        OR to_regclass('public.review_report_provenance') IS NULL THEN RAISE EXCEPTION 'B3 service/catalog mismatch'; END IF;
    FOREACH name IN ARRAY ARRAY['claim_review_job_v3(uuid,integer,uuid,uuid)',
        'read_trusted_registry_b2(uuid,uuid,uuid)','record_citation_validation(uuid,uuid,uuid,text,text)',
        'finish_review_job_v3(uuid,uuid,text,text,jsonb,jsonb)'] LOOP
        obj:=('public.'||name)::regprocedure;
        IF NOT has_function_privilege('service_role',obj,'EXECUTE')
            OR has_function_privilege('anon',obj,'EXECUTE')
            OR has_function_privilege('authenticated',obj,'EXECUTE') THEN RAISE EXCEPTION 'B3 RPC ACL mismatch'; END IF;
    END LOOP;
    IF (SELECT count(*) FROM pg_proc WHERE pronamespace='public'::regnamespace AND proname='read_trusted_registry_b2')<>1
        THEN RAISE EXCEPTION 'Unexpected registry overload'; END IF;
    FOREACH name IN ARRAY ARRAY['safenest_private.legal_policy_releases','safenest_private.legal_manifest_releases',
        'safenest_private.legal_source_approvals','safenest_private.review_citation_contexts',
        'safenest_private.review_citation_receipts','public.review_citation_attestations',
        'public.review_citation_evidence','public.review_citation_evidence_chunks',
        'public.legal_documents','public.legal_chunks','public.legal_chunk_embeddings'] LOOP
        obj:=name::regclass;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=obj) THEN RAISE EXCEPTION 'RLS disabled'; END IF;
        IF EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(c.relacl) a WHERE c.oid=obj AND a.grantee=0)
            OR EXISTS(SELECT 1 FROM pg_attribute c,LATERAL aclexplode(c.attacl) a WHERE c.attrelid=obj AND a.grantee=0)
            THEN RAISE EXCEPTION 'PUBLIC data ACL leak'; END IF;
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
            IF has_table_privilege(role_name,obj,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                THEN RAISE EXCEPTION 'Effective table privilege leak'; END IF;
            FOR col IN SELECT attnum FROM pg_attribute WHERE attrelid=obj AND attnum>0 AND NOT attisdropped LOOP
                IF has_column_privilege(role_name,obj,col,'SELECT,INSERT,UPDATE,REFERENCES')
                    THEN RAISE EXCEPTION 'Effective column privilege leak'; END IF;
            END LOOP;
        END LOOP;
    END LOOP;
END $$;
ROLLBACK;
