-- Explicit disposable PostgreSQL only. All tasks/release mutations rollback.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$' OR current_user<>session_user
        OR EXISTS(SELECT 1 FROM public.contracts) THEN RAISE EXCEPTION 'Fresh disposable fixture required'; END IF;
END $$;
CREATE FUNCTION pg_temp.b2_read(task jsonb,expected text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE result jsonb;
BEGIN
    SET LOCAL ROLE service_role;
    result:=public.read_trusted_registry_b2((task->>'job_id')::uuid,(task->>'lease_token')::uuid,(task->>'execution_id')::uuid);
    RESET ROLE;
    IF result->>'outcome' IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'Registry outcome %, expected %',result->>'outcome',expected; END IF;
    IF expected NOT IN ('loaded','not_configured') AND
        (result->'identity'<>'null'::jsonb OR result->'payload'<>'null'::jsonb) THEN
        RAISE EXCEPTION 'Failed read returned a usable snapshot'; END IF;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION pg_temp.b2_read(jsonb,text) FROM PUBLIC;
CREATE FUNCTION pg_temp.b2_expect(statement text,expected text) RETURNS void LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement; EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected SQLSTATE %, command succeeded',expected;
END $$;
REVOKE ALL ON FUNCTION pg_temp.b2_expect(text,text) FROM PUBLIC;
DO $$ DECLARE t jsonb; other jsonb; r jsonb; artifact jsonb; man uuid; pol uuid;
    field text; variant text; role_name text; table_name text; obj oid; col smallint;
BEGIN
    t:=safenest_private.registry_b2_fixture(); r:=pg_temp.b2_read(t,'loaded');
    IF r->'identity'->>'run_id' IS DISTINCT FROM t->>'run_id'
        OR r->'identity'->>'review_id' IS DISTINCT FROM t->>'review_id'
        OR r->'identity'->>'contract_id' IS DISTINCT FROM t->>'contract_id'
        OR r->'identity'->'context' IS DISTINCT FROM t->'citation_context'
        OR r->'payload'->>'expected_chunk_count'<>'2'
        OR jsonb_array_length(r->'payload'->'chunks')<>2
        OR r->>'payload_digest' IS DISTINCT FROM safenest_private.citation_digest(r->'payload') THEN
        RAISE EXCEPTION 'Incomplete same-snapshot identity/context/digest'; END IF;
    FOREACH field IN ARRAY ARRAY['job_id','lease_token','execution_id'] LOOP
        PERFORM pg_temp.b2_read(t||jsonb_build_object(field,gen_random_uuid()),'stale');
    END LOOP;
    other:=safenest_private.registry_b2_fixture();
    PERFORM pg_temp.b2_read(t||jsonb_build_object('lease_token',other->'lease_token','execution_id',other->'execution_id'),'stale');
    PERFORM pg_temp.b2_expect(format('SELECT public.read_trusted_registry_b2(p_job_id=>%L,p_lease_token=>%L,p_execution_id=>%L,p_run_id=>%L)',
        t->>'job_id',t->>'lease_token',t->>'execution_id',other->>'run_id'),'42883');
    PERFORM public.release_review_execution((t->>'execution_id')::uuid,(t->>'lease_token')::uuid,
        (t->>'host_id')::uuid,(t->>'job_id')::uuid,(t->>'contract_id')::uuid);
    PERFORM pg_temp.b2_read(t,'stale');
    t:=safenest_private.registry_b2_fixture();
    UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=(t->>'job_id')::uuid;
    PERFORM pg_temp.b2_read(t,'stale');
    t:=safenest_private.registry_b2_fixture();
    PERFORM public.request_contract_deletion('a2a00000-0000-4000-8000-000000000001',(t->>'contract_id')::uuid);
    PERFORM pg_temp.b2_read(t,'deleted');
    t:=safenest_private.registry_b2_fixture(false); PERFORM pg_temp.b2_read(t,'not_configured');
    t:=safenest_private.registry_b2_fixture(true,false); PERFORM pg_temp.b2_read(t,'invalid_context');
    -- Partially populated JSON context is not repaired from caller/cache data.
    INSERT INTO safenest_private.review_citation_contexts(run_id,review_id,contract_id,corpus_version,context)
        VALUES((t->>'run_id')::uuid,(t->>'review_id')::uuid,(t->>'contract_id')::uuid,'demo-corpus-v1',
            jsonb_build_object('protocol_version','citation-evidence-v1','corpus_version','demo-corpus-v1'));
    PERFORM pg_temp.b2_read(t,'invalid_context');
    t:=safenest_private.registry_b2_fixture();
    UPDATE safenest_private.legal_policy_releases SET approved=false WHERE id='b2b00000-0000-4000-8000-000000000005';
    PERFORM pg_temp.b2_read(t,'release_withdrawn');
    UPDATE safenest_private.legal_policy_releases SET approved=true WHERE id='b2b00000-0000-4000-8000-000000000005';
    PERFORM pg_temp.b2_read(t,'epoch_changed');
    t:=safenest_private.registry_b2_fixture();
    UPDATE safenest_private.legal_manifest_releases SET approved=false WHERE id='b2b00000-0000-4000-8000-000000000004';
    PERFORM pg_temp.b2_read(t,'release_withdrawn');
    UPDATE safenest_private.legal_manifest_releases SET approved=true WHERE id='b2b00000-0000-4000-8000-000000000004';
    PERFORM pg_temp.b2_read(t,'epoch_changed');
    t:=safenest_private.registry_b2_fixture();
    UPDATE public.legal_documents SET legal_status='unverified' WHERE id='b2b00000-0000-4000-8000-000000000001';
    PERFORM pg_temp.b2_read(t,'source_changed');
    UPDATE public.legal_documents SET legal_status='verified_active' WHERE id='b2b00000-0000-4000-8000-000000000001';
    PERFORM pg_temp.b2_read(t,'epoch_changed');

    -- New immutable releases for invalid metadata; never disable triggers or edit snapshots.
    FOR variant IN SELECT unnest(ARRAY['source_hash','hash','article','clause','anchor','host','missing','duplicate','context',
        'revision','preprocessing','segmenter','corpus']) LOOP
        SELECT m.artifact INTO artifact FROM safenest_private.legal_manifest_releases m
            WHERE id='b2b00000-0000-4000-8000-000000000004';
        -- Bind the NEW current epoch after the source ABA above.
        artifact:=jsonb_set(artifact,'{citations,0,approval_epoch}',(SELECT to_jsonb(approval_epoch)
            FROM safenest_private.legal_source_approvals WHERE legal_document_id='b2b00000-0000-4000-8000-000000000001'));
        CASE variant
        WHEN 'source_hash' THEN artifact:=jsonb_set(artifact,'{citations,0,source_sha256}',to_jsonb(repeat('f',64)));
        WHEN 'hash' THEN artifact:=jsonb_set(artifact,'{citations,0,chunks,0,content_sha256}',to_jsonb(repeat('f',64)));
        -- Keep the primary anchor intact when targeting EXCEPTION chunk metadata.
        WHEN 'article' THEN artifact:=jsonb_set(artifact,'{citations,0,chunks,1,article_number}','"wrong"');
        WHEN 'clause' THEN artifact:=jsonb_set(artifact,'{citations,0,chunks,1,clause_number}','"wrong"');
        WHEN 'anchor' THEN artifact:=jsonb_set(jsonb_set(artifact,'{citations,0,article_number}','"wrong"'),
            '{citations,0,reference,article_number}','"wrong"');
        WHEN 'host' THEN artifact:=jsonb_set(artifact,'{citations,0,reference,source_url}','"https://forged.invalid/law"');
        WHEN 'missing' THEN artifact:=jsonb_set(artifact,'{citations,0,chunks,1,legal_chunk_id}',to_jsonb(gen_random_uuid()));
        WHEN 'duplicate' THEN artifact:=jsonb_set(artifact,'{citations,0,chunks}',jsonb_build_array(artifact#>'{citations,0,chunks,0}',artifact#>'{citations,0,chunks,0}'));
        WHEN 'context' THEN artifact:=jsonb_set(artifact,'{citations,0,context_complete}','false');
        WHEN 'revision' THEN artifact:=jsonb_set(artifact,'{pipeline,model_revision}',to_jsonb(repeat('e',40)));
        WHEN 'preprocessing' THEN artifact:=jsonb_set(artifact,'{pipeline,preprocessing_version}','"wrong"');
        WHEN 'segmenter' THEN artifact:=jsonb_set(artifact,'{pipeline,segmenter_id}','"wrong"');
        WHEN 'corpus' THEN artifact:=jsonb_set(artifact,'{corpus_version}','"wrong"');
        END CASE;
        man:=gen_random_uuid(); pol:=gen_random_uuid();
        INSERT INTO safenest_private.legal_manifest_releases(id,corpus_version,artifact,approved)
            VALUES(man,'demo-corpus-v1',artifact,true);
        INSERT INTO safenest_private.legal_policy_releases(id,corpus_version,artifact,approved)
            SELECT pol,'demo-corpus-v1',jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',digest),true
            FROM safenest_private.legal_manifest_releases WHERE id=man;
        t:=safenest_private.registry_b2_fixture(true,true,man,pol);
        PERFORM pg_temp.b2_read(t,CASE WHEN variant IN ('missing','duplicate','context','anchor','revision','preprocessing','segmenter')
            THEN 'incomplete_snapshot' WHEN variant='corpus' THEN 'unsupported_policy' ELSE 'snapshot_mismatch' END);
    END LOOP;
    -- ACL is distinct from RLS row filtering: no base SELECT, including columns/inheritance.
    FOREACH table_name IN ARRAY ARRAY['safenest_private.legal_policy_releases','safenest_private.legal_manifest_releases',
        'safenest_private.review_citation_contexts','safenest_private.legal_source_approvals',
        'public.legal_documents','public.legal_chunks','public.legal_chunk_embeddings'] LOOP
        obj:=table_name::regclass;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=obj) THEN RAISE EXCEPTION 'RLS disabled'; END IF;
        IF EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(c.relacl) a WHERE c.oid=obj AND a.grantee=0)
            OR EXISTS(SELECT 1 FROM pg_attribute c,LATERAL aclexplode(c.attacl) a WHERE c.attrelid=obj AND a.grantee=0) THEN
            RAISE EXCEPTION 'PUBLIC data privilege leak'; END IF;
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
            IF has_table_privilege(role_name,obj,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN
                RAISE EXCEPTION 'Table/inherited privilege leak'; END IF;
            FOR col IN SELECT attnum FROM pg_attribute WHERE attrelid=obj AND attnum>0 AND NOT attisdropped LOOP
                IF has_column_privilege(role_name,obj,col,'SELECT,INSERT,UPDATE,REFERENCES') THEN
                    RAISE EXCEPTION 'Column/inherited privilege leak'; END IF;
            END LOOP;
        END LOOP;
    END LOOP;
    IF has_function_privilege('anon','public.read_trusted_registry_b2(uuid,uuid,uuid)','EXECUTE')
        OR has_function_privilege('authenticated','public.read_trusted_registry_b2(uuid,uuid,uuid)','EXECUTE')
        OR NOT has_function_privilege('service_role','public.read_trusted_registry_b2(uuid,uuid,uuid)','EXECUTE')
        OR has_function_privilege('service_role','safenest_private.registry_b2_result(text,jsonb,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION 'RPC ACL leak'; END IF;
    IF NOT (SELECT prosecdef FROM pg_proc WHERE oid='public.read_trusted_registry_b2(uuid,uuid,uuid)'::regprocedure)
        OR NOT (SELECT proconfig @> ARRAY['search_path=""','lock_timeout=5s'] FROM pg_proc
            WHERE oid='public.read_trusted_registry_b2(uuid,uuid,uuid)'::regprocedure) THEN
        RAISE EXCEPTION 'Unsafe RPC definition'; END IF;
END $$;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.review_runs)
        OR EXISTS(SELECT 1 FROM public.review_jobs)
        OR (SELECT count(*) FROM safenest_private.legal_manifest_releases)<>2
        OR (SELECT count(*) FROM safenest_private.legal_policy_releases)<>2 THEN
        RAISE EXCEPTION 'B2 smoke rollback leaked fixtures'; END IF;
END $$;
