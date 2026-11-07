-- Fresh disposable LOCAL only (apply 0001-0014, then 0017, as owner). NOT executed by this repository's
-- offline test run. Fixtures, helper functions and temporary privileges roll back. Never run on Supabase.
-- The ACK-before-provider-I/O property is enforced in Python (provenance.operation) and cannot be exercised here;
-- see app/tests/test_gemini_provenance.py and app/tests/test_review_provenance.py.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR EXISTS(SELECT 1 FROM auth.users)
        OR EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.review_runs) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
    IF pg_get_functiondef('public.record_review_component_event(uuid,uuid,jsonb)'::regprocedure) NOT LIKE '%embedding_namespace_id%' THEN
        RAISE EXCEPTION '0017 is not applied'; END IF;
END $$;
CREATE FUNCTION pg_temp.expect_error(statement text, expected text) RETURNS void
LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected SQLSTATE %, command succeeded',expected;
END $$;
-- Fresh ids per start event; metadata supplied by the caller. generation_index 0 matches the 0014 smoke.
CREATE FUNCTION pg_temp.start_event(metadata jsonb, attempt integer DEFAULT 1) RETURNS jsonb
LANGUAGE sql AS $$
    SELECT jsonb_build_object('kind','start','call_id',c,'operation_id',c,'provider_attempt',attempt,'generation_index',0,'metadata',metadata)
    FROM (SELECT gen_random_uuid() AS c) x $$;
CREATE FUNCTION pg_temp.record(job uuid, token uuid, event jsonb) RETURNS text
LANGUAGE sql AS $$ SELECT format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',job,token,event) $$;
REVOKE ALL ON FUNCTION pg_temp.expect_error(text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION pg_temp.start_event(jsonb,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION pg_temp.record(uuid,uuid,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pg_temp.expect_error(text,text) TO service_role;
GRANT EXECUTE ON FUNCTION pg_temp.start_event(jsonb,integer) TO service_role;
GRANT EXECUTE ON FUNCTION pg_temp.record(uuid,uuid,jsonb) TO service_role;

INSERT INTO auth.users(id) VALUES('a1700000-0000-4000-8000-000000000001');
INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
VALUES('a1700000-0000-4000-8000-000000000002','a1700000-0000-4000-8000-000000000001',
    'a1700000-0000-4000-8000-000000000001/a1700000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
UPDATE public.contracts SET upload_status='ready';

DO $$ DECLARE actor uuid:='a1700000-0000-4000-8000-000000000001';
    contract uuid:='a1700000-0000-4000-8000-000000000002';
    task jsonb; created jsonb; job uuid; token uuid; run uuid; execution uuid:=gen_random_uuid(); host uuid:=gen_random_uuid();
    ns text:=repeat('ab',32);  -- synthetic 64-hex namespace id; never an environment namespace
    gemini_embedding jsonb; gemini_retrieval jsonb; legacy_bkai jsonb; e jsonb; e2 jsonb; fin jsonb; k text;
BEGIN
    SET LOCAL ROLE service_role;
    created:=public.create_contract_review(actor,contract,repeat('1',64),repeat('2',64),'demo',3);
    task:=public.claim_review_job_v2(gen_random_uuid(),180);
    job:=(task->>'job_id')::uuid; token:=(task->>'lease_token')::uuid; run:=(task->>'run_id')::uuid;
    IF run IS NULL OR NOT public.activate_review_execution(execution,job,token,host) THEN RAISE EXCEPTION 'Missing atomic run/activation'; END IF;

    gemini_embedding:=jsonb_build_object('stage','embedding','provider','gemini','pipeline_version','legal-rag-storage-v1',
        'requested_model','gemini-embedding-2','dimension',768,'corpus_version','demo',
        'input_policy_version','gemini-embedding-2-retrieval-v1','embedding_namespace_id',ns);
    gemini_retrieval:=jsonb_build_object('stage','retrieval','provider','gemini','pipeline_version','legal-rag-storage-v1',
        'embedding_model','gemini-embedding-2','dimension',768,'corpus_version','demo',
        'input_policy_version','gemini-embedding-2-retrieval-v1','embedding_namespace_id',ns);
    legacy_bkai:=jsonb_build_object('stage','embedding','provider','local','pipeline_version','legacy-v1',
        'requested_model','bkai-foundation-models/vietnamese-bi-encoder','requested_revision',repeat('c',40),
        'dimension',768,'corpus_version','demo','preprocessing_version','pre-v1','segmenter_id','seg','segmenter_version','1');

    -- 1. valid Gemini embedding: start, idempotent start, finish with no reported revision.
    e:=pg_temp.start_event(gemini_embedding);
    IF NOT public.record_review_component_event(job,token,e) OR NOT public.record_review_component_event(job,token,e) THEN
        RAISE EXCEPTION 'Valid Gemini embedding start rejected or not idempotent'; END IF;
    fin:=(e-'metadata')||jsonb_build_object('kind','finish','outcome','succeeded','reported_model','gemini-embedding-2',
        'reported_revision',NULL,'revision_status','not_reported');
    IF NOT public.record_review_component_event(job,token,fin) OR NOT public.record_review_component_event(job,token,fin) THEN
        RAISE EXCEPTION 'Gemini finish without revision rejected or not idempotent'; END IF;
    -- A finished call answers a different payload with 23514 'Conflicting finish receipt' BEFORE any payload check (receipt first).
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,fin||'{"revision_status":"reported"}'),'23514');
    -- Revision/status coherence (reported status without a reported revision) is checked on a call that is still open.
    e2:=pg_temp.start_event(gemini_embedding);
    IF NOT public.record_review_component_event(job,token,e2) THEN RAISE EXCEPTION 'Second Gemini embedding start rejected'; END IF;
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,(fin||jsonb_build_object('call_id',e2->'call_id','operation_id',e2->'operation_id'))
        ||'{"revision_status":"reported"}'),'22023');
    -- provider attempt accounting: the same operation+attempt under a new call id is a distinct violation.
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,jsonb_set(e,'{call_id}',to_jsonb(gen_random_uuid()))),'23505');
    -- a second attempt of the same operation is admitted.
    IF NOT public.record_review_component_event(job,token,jsonb_set(jsonb_set(e,'{call_id}',to_jsonb(gen_random_uuid())),'{provider_attempt}','2')) THEN
        RAISE EXCEPTION 'Second provider attempt rejected'; END IF;

    -- 2. each required Gemini field, malformed namespace/dimension, and invented revision/segmenter/preprocessing.
    FOREACH k IN ARRAY ARRAY['requested_model','dimension','corpus_version','input_policy_version','embedding_namespace_id'] LOOP
        PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding-k)),'22023');
    END LOOP;
    FOREACH k IN ARRAY ARRAY[upper(ns),repeat('a',63),repeat('a',65),repeat('g',64),'ns-'||repeat('a',61)] LOOP
        PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('embedding_namespace_id',k))),'22023');
    END LOOP;
    FOREACH k IN ARRAY ARRAY['512','1536','3072'] LOOP
        PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('dimension',k::integer))),'22023');
    END LOOP;
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('requested_revision',repeat('c',40)))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('embedding_revision',repeat('c',40)))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('segmenter_id','seg'))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('segmenter_version','1'))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('preprocessing_version','pre-v1'))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('embedding_model','gemini-embedding-2'))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('unknown_field','x'))),'22023');

    -- 3. Gemini retrieval index identity.
    IF NOT public.record_review_component_event(job,token,pg_temp.start_event(gemini_retrieval)) THEN RAISE EXCEPTION 'Valid Gemini retrieval identity rejected'; END IF;
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_retrieval-'embedding_namespace_id')),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_retrieval||jsonb_build_object('embedding_revision',repeat('c',40)))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_retrieval||jsonb_build_object('stage','ocr'))),'22023');

    -- 4. identity fields are for the gemini provider on embedding/retrieval only.
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(legacy_bkai||jsonb_build_object('embedding_namespace_id',ns))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(legacy_bkai||jsonb_build_object('input_policy_version','p-v1'))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(
        jsonb_build_object('stage','ocr','provider','gemini','pipeline_version','p','requested_model','m','prompt_version','v','input_policy_version','p-v1'))),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('provider','unknown'))),'22023');

    -- 5. legacy BKAI rules are unchanged for non-Gemini providers.
    IF NOT public.record_review_component_event(job,token,pg_temp.start_event(legacy_bkai)) THEN RAISE EXCEPTION 'Legacy embedding identity rejected'; END IF;
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(legacy_bkai-'segmenter_id')),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(legacy_bkai-'requested_revision')),'22023');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(legacy_bkai||jsonb_build_object('requested_model','other-model'))),'22023');

    -- 6. backend retrieval without any embedding identity, and Gemini OCR, remain valid.
    IF NOT public.record_review_component_event(job,token,pg_temp.start_event(jsonb_build_object(
        'stage','retrieval','provider','backend','pipeline_version','resolver-dispatch-v1','corpus_version','demo'))) THEN
        RAISE EXCEPTION 'Backend retrieval metadata rejected'; END IF;
    IF NOT public.record_review_component_event(job,token,pg_temp.start_event(jsonb_build_object(
        'stage','ocr','provider','gemini','pipeline_version','gemini-ocr-transport-v1','requested_model','m','prompt_version','v'))) THEN
        RAISE EXCEPTION 'Gemini OCR metadata rejected'; END IF;

    -- 7. credential-shaped identifiers, corpus identity and event size.
    FOREACH k IN ARRAY ARRAY['eyJfake','sk-fake','sb_secret_fake','sb_publishable_fake'] LOOP
        PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('input_policy_version',k))),'22023');
        PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('requested_model',k))),'22023');
    END LOOP;
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding||jsonb_build_object('corpus_version','other'))),'23514');
    PERFORM pg_temp.expect_error(pg_temp.record(job,token,pg_temp.start_event(gemini_embedding)||jsonb_build_object('padding',repeat('x',9000))),'22023');

    -- 8. fencing: wrong lease token is refused; an expired lease is refused. Both leave nothing recorded.
    e:=pg_temp.start_event(gemini_embedding);
    IF public.record_review_component_event(job,gen_random_uuid(),e) THEN RAISE EXCEPTION 'Wrong lease token recorded'; END IF;
    RESET ROLE;
    IF EXISTS(SELECT 1 FROM public.review_component_calls WHERE id=(e->>'call_id')::uuid) THEN RAISE EXCEPTION 'Fenced event persisted'; END IF;
    UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=job;
    SET LOCAL ROLE service_role;
    IF public.record_review_component_event(job,token,e) THEN RAISE EXCEPTION 'Expired lease recorded'; END IF;
    RESET ROLE;
    IF EXISTS(SELECT 1 FROM public.review_component_calls WHERE id=(e->>'call_id')::uuid) THEN RAISE EXCEPTION 'Expired-lease event persisted'; END IF;
    -- stored metadata carries the new identity exactly and nothing invented.
    IF NOT EXISTS(SELECT 1 FROM public.review_component_calls WHERE stage='embedding' AND metadata->>'embedding_namespace_id'=ns
        AND metadata->>'input_policy_version'='gemini-embedding-2-retrieval-v1' AND metadata->>'requested_revision' IS NULL
        AND metadata->>'segmenter_id' IS NULL AND finish_payload->>'revision_status'='not_reported'
        AND finish_payload->>'reported_revision' IS NULL) THEN RAISE EXCEPTION 'Stored Gemini identity differs'; END IF;
END $$;

-- 9. function ACL after CREATE OR REPLACE: unchanged shape, no client or PUBLIC execute, same as sibling RPCs.
DO $$ DECLARE role_name text; f record; sibling text[]; own text[]; BEGIN
    SELECT p.prosecdef, p.proconfig, p.proowner, p.proacl INTO f FROM pg_proc p
        WHERE p.oid='public.record_review_component_event(uuid,uuid,jsonb)'::regprocedure;
    IF NOT f.prosecdef OR f.proconfig IS DISTINCT FROM ARRAY['search_path=""'] THEN RAISE EXCEPTION 'Function attributes changed'; END IF;
    IF f.proowner IS DISTINCT FROM (SELECT proowner FROM pg_proc WHERE oid='public.finish_review_job(uuid,uuid,text,text,jsonb)'::regprocedure) THEN
        RAISE EXCEPTION 'Function owner differs from sibling RPC'; END IF;
    IF EXISTS(SELECT 1 FROM aclexplode(f.proacl) a WHERE a.grantee=0) THEN RAISE EXCEPTION 'PUBLIC execute granted'; END IF;
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF has_function_privilege(role_name,'public.record_review_component_event(uuid,uuid,jsonb)','EXECUTE') THEN RAISE EXCEPTION 'Client metadata RPC exposed'; END IF;
    END LOOP;
    IF NOT has_function_privilege('service_role','public.record_review_component_event(uuid,uuid,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION 'service_role lost execute'; END IF;
    SELECT array_agg(x ORDER BY x) INTO own FROM (SELECT a.grantee::regrole::text||':'||a.privilege_type AS x FROM aclexplode(f.proacl) a) q;
    SELECT array_agg(x ORDER BY x) INTO sibling FROM (SELECT a.grantee::regrole::text||':'||a.privilege_type AS x FROM pg_proc p
        CROSS JOIN LATERAL aclexplode(p.proacl) a WHERE p.oid='public.finish_review_job(uuid,uuid,text,text,jsonb)'::regprocedure) q;
    IF own IS DISTINCT FROM sibling THEN RAISE EXCEPTION 'ACL differs from sibling RPC: % vs %',own,sibling; END IF;
END $$;
ROLLBACK;
BEGIN READ ONLY;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.review_runs)
        OR EXISTS(SELECT 1 FROM public.review_component_calls)
        OR to_regprocedure('pg_temp.expect_error(text,text)') IS NOT NULL THEN
        RAISE EXCEPTION '0017 fixture/helper rollback failed'; END IF;
    RAISE NOTICE '0017 Gemini identity, legacy rules, fencing, credential filtering and ACL passed';
END $$;
COMMIT;
