-- Fresh disposable LOCAL only. Fixtures, helper functions and temporary privileges rollback.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR EXISTS(SELECT 1 FROM auth.users)
        OR EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.review_runs) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
END $$;
CREATE FUNCTION pg_temp.expect_provenance_error(statement text, expected text) RETURNS void
LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected SQLSTATE %, command succeeded',expected;
END $$;
REVOKE ALL ON FUNCTION pg_temp.expect_provenance_error(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pg_temp.expect_provenance_error(text,text) TO service_role,anon,authenticated;
INSERT INTO auth.users(id) VALUES('a1400000-0000-4000-8000-000000000001');
INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
VALUES('a1400000-0000-4000-8000-000000000002','a1400000-0000-4000-8000-000000000001',
    'a1400000-0000-4000-8000-000000000001/a1400000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
UPDATE public.contracts SET upload_status='ready';
DO $$ DECLARE actor uuid:='a1400000-0000-4000-8000-000000000001';
    contract uuid:='a1400000-0000-4000-8000-000000000002';
    task jsonb; second_task jsonb; created jsonb; job uuid; token uuid; run uuid; execution uuid:=gen_random_uuid(); host uuid:=gen_random_uuid();
    candidate uuid:=gen_random_uuid(); validation uuid:=gen_random_uuid(); unknown_call uuid:=gen_random_uuid();
    event jsonb; finish_event jsonb; report jsonb; digest text; deletion uuid; d jsonb;
BEGIN
    report:='{"schema_version":"1.0","corpus_version":"demo","input_quality":"acceptable",
        "document_summary":"[DEMO] Synthetic report only","findings":[],
        "overall_assessment":{"summary":"[DEMO] No actual legal analysis performed","overall_risk_level":"undetermined","limitations":[]},
        "disclaimer":"[DEMO] Not legal advice"}';
    digest:=encode(sha256(convert_to(safenest_private.canonical_review_json(report),'UTF8')),'hex');
    SET LOCAL ROLE service_role;
    created:=public.create_contract_review(actor,contract,repeat('1',64),repeat('2',64),'demo',3);
    task:=public.claim_review_job_v2(gen_random_uuid(),180);
    job:=(task->>'job_id')::uuid; token:=(task->>'lease_token')::uuid; run:=(task->>'run_id')::uuid;
    IF run IS NULL OR NOT public.activate_review_execution(execution,job,token,host) THEN RAISE EXCEPTION 'Missing atomic run/activation'; END IF;
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.finish_review_job(%L,%L,''completed'',NULL,%L::jsonb)',job,token,report),'23514');
    RESET ROLE;
    IF EXISTS(SELECT 1 FROM public.review_report_provenance) OR EXISTS(SELECT 1 FROM public.contract_reviews WHERE result_json IS NOT NULL) THEN
        RAISE EXCEPTION 'Provenance-free finish published a report'; END IF;
    SET LOCAL ROLE service_role;
    event:=jsonb_build_object('kind','start','call_id',candidate,'operation_id',candidate,'provider_attempt',1,'generation_index',0,
        'metadata',jsonb_build_object('stage','llm_generation','provider','fake','requested_model','fake-model-a',
            'prompt_version','synthetic-v1','pipeline_version','synthetic-v1','corpus_version','demo'));
    IF public.record_review_component_event(job,gen_random_uuid(),event) THEN RAISE EXCEPTION 'Wrong token recorded'; END IF;
    IF NOT public.record_review_component_event(job,token,event) OR NOT public.record_review_component_event(job,token,event) THEN
        RAISE EXCEPTION 'Start receipt not idempotent'; END IF;
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,jsonb_set(event,'{call_id}',to_jsonb(gen_random_uuid()))),'23505');
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,event||'{"raw_prompt":"forbidden"}'),'22023');
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,jsonb_set(event,'{metadata,requested_model}','"fake-model-b"')),'23514');
    finish_event:=event-'metadata'||jsonb_build_object('kind','finish','outcome','succeeded','reported_model','fake-model-a-resolved',
        'reported_revision',NULL,'revision_status','not_reported');
    IF NOT public.record_review_component_event(job,token,finish_event) OR NOT public.record_review_component_event(job,token,finish_event) THEN
        RAISE EXCEPTION 'Finish receipt not idempotent'; END IF;
    event:=jsonb_build_object('kind','start','call_id',validation,'operation_id',validation,'provider_attempt',1,'generation_index',0,
        'candidate_call_id',candidate,'metadata',jsonb_build_object('stage','backend_validation','provider','backend',
            'pipeline_version','synthetic-v1','corpus_version','demo'));
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,jsonb_set(event,'{candidate_call_id}',to_jsonb(gen_random_uuid()))),'23503');
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,jsonb_set(event,'{metadata,corpus_version}','"wrong-corpus"')),'23514');
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,jsonb_set(event,'{metadata,dimension}','{"private":"forbidden"}')),'22023');
    PERFORM public.record_review_component_event(job,token,event);
    PERFORM public.record_review_component_event(job,token,event-'metadata'||jsonb_build_object('kind','finish','outcome','succeeded',
        'revision_status','not_reported','artifact_digest',digest));
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.finish_review_job(%L,%L,''completed'',NULL,%L::jsonb)',
        job,token,jsonb_set(report,'{document_summary}','"Different unvalidated report"')),'23514');
    IF NOT public.finish_review_job(job,token,'completed',NULL,report) OR NOT public.finish_review_job(job,token,'completed',NULL,report) THEN
        RAISE EXCEPTION 'Atomic finish or exact ACK replay failed'; END IF;
    IF public.finish_review_job(job,token,'completed',NULL,jsonb_set(report,'{document_summary}','"Different report"')) THEN
        RAISE EXCEPTION 'Conflicting terminal replay accepted'; END IF;
    PERFORM public.release_review_execution(execution,token,host,job,contract);
    RESET ROLE;
    IF (SELECT count(*) FROM public.review_report_provenance)<>1 OR NOT EXISTS(
        SELECT 1 FROM public.review_report_provenance p JOIN public.review_runs r ON r.id=p.run_id
        WHERE p.run_id=run AND r.outcome='succeeded' AND p.candidate_call_id=candidate) THEN RAISE EXCEPTION 'Accepted provenance missing'; END IF;
    PERFORM pg_temp.expect_provenance_error(format('UPDATE public.review_component_calls SET metadata=''{}'' WHERE id=%L',candidate),'23514');
    -- Separate RLS row-filtering probe from ACL denial. This temporary SELECT grant
    -- is revoked immediately and all test privileges also roll back at the end.
    GRANT SELECT ON public.review_runs TO authenticated;
    SET LOCAL ROLE authenticated;
    IF EXISTS(SELECT 1 FROM public.review_runs) THEN RAISE EXCEPTION 'RLS default deny exposed rows'; END IF;
    PERFORM pg_temp.expect_provenance_error('SELECT public.record_review_component_event(NULL,NULL,''{}'')','42501');
    RESET ROLE;
    REVOKE SELECT ON public.review_runs FROM authenticated;
    SET LOCAL ROLE anon;
    PERFORM pg_temp.expect_provenance_error('SELECT metadata FROM public.review_component_calls','42501');
    PERFORM pg_temp.expect_provenance_error('SELECT public.record_review_component_event(NULL,NULL,''{}'')','42501');
    RESET ROLE;
    SET LOCAL ROLE service_role;
    PERFORM pg_temp.expect_provenance_error('SELECT metadata FROM public.review_component_calls','42501');
    -- A second logical review, first job attempt fails transiently after starting a provider.
    created:=public.create_contract_review(actor,contract,repeat('3',64),repeat('4',64),'demo',3);
    second_task:=public.claim_review_job_v2(gen_random_uuid(),180);
    job:=(second_task->>'job_id')::uuid; token:=(second_task->>'lease_token')::uuid; execution:=gen_random_uuid();
    PERFORM public.activate_review_execution(execution,job,token,host);
    -- Existing candidate from the OTHER review/run must not be accepted as evidence.
    PERFORM pg_temp.expect_provenance_error(format('SELECT public.record_review_component_event(%L,%L,%L::jsonb)',
        job,token,jsonb_build_object('kind','start','call_id',unknown_call,'operation_id',unknown_call,
            'provider_attempt',1,'generation_index',0,'candidate_call_id',candidate,'metadata',
            jsonb_build_object('stage','backend_validation','provider','backend','pipeline_version','synthetic-v1'))),'23503');
    event:=jsonb_build_object('kind','start','call_id',unknown_call,'operation_id',unknown_call,'provider_attempt',1,'generation_index',0,
        'metadata',jsonb_build_object('stage','llm_generation','provider','fake','requested_model','fake-model-b',
            'prompt_version','synthetic-v2','pipeline_version','synthetic-v2'));
    PERFORM public.record_review_component_event(job,token,event);
    IF NOT public.retry_review_job(job,token,'LLM_TIMEOUT',1) THEN RAISE EXCEPTION 'Retry rejected'; END IF;
    PERFORM public.release_review_execution(execution,token,host,job,contract);
    RESET ROLE;
    UPDATE public.review_jobs SET available_at=clock_timestamp()-interval '1 second' WHERE id=job;
    IF NOT EXISTS(SELECT 1 FROM public.review_component_calls WHERE id=unknown_call AND outcome='unknown') THEN
        RAISE EXCEPTION 'Interrupted provider call not marked unknown'; END IF;
    SET LOCAL ROLE service_role;
    task:=public.claim_review_job_v2(gen_random_uuid(),180);
    IF task->>'job_id'<>second_task->>'job_id' OR (task->>'attempt_count')::integer<>2 OR task->>'run_id'=second_task->>'run_id' THEN
        RAISE EXCEPTION 'Retry overwrote its previous run'; END IF;
    token:=(task->>'lease_token')::uuid; execution:=gen_random_uuid();
    PERFORM public.activate_review_execution(execution,job,token,host);
    -- Failed/unreadable runs legitimately have no report-provenance link.
    IF NOT public.finish_review_job(job,token,'needs_attention','DOCUMENT_UNREADABLE',NULL) THEN RAISE EXCEPTION 'Unreadable blocked'; END IF;
    PERFORM public.release_review_execution(execution,token,host,job,contract);
    PERFORM public.create_contract_review(actor,contract,repeat('5',64),repeat('6',64),'demo',1);
    task:=public.claim_review_job_v2(gen_random_uuid(),180);
    job:=(task->>'job_id')::uuid; token:=(task->>'lease_token')::uuid; execution:=gen_random_uuid();
    PERFORM public.activate_review_execution(execution,job,token,host);
    IF NOT public.retry_review_job(job,token,'LLM_TIMEOUT',1) THEN RAISE EXCEPTION 'Retry exhaustion failed'; END IF;
    PERFORM public.release_review_execution(execution,token,host,job,contract);
    RESET ROLE;
    IF NOT EXISTS(SELECT 1 FROM public.review_runs r JOIN public.contract_reviews cr ON cr.id=r.review_id
        WHERE r.id=(task->>'run_id')::uuid AND r.outcome='failed' AND cr.status='failed'
            AND cr.result_json IS NULL AND cr.error_code='LLM_TIMEOUT') THEN RAISE EXCEPTION 'Exhausted retry bypassed terminal provenance flow'; END IF;
    SET LOCAL ROLE service_role;
    PERFORM public.create_contract_review(actor,contract,repeat('7',64),repeat('8',64),'demo',1);
    task:=public.claim_review_job_v2(gen_random_uuid(),180);
    -- Simulate death between claim and activation, with the retry budget exhausted.
    RESET ROLE;
    UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=(task->>'job_id')::uuid;
    SET LOCAL ROLE service_role;
    IF public.claim_review_job_v2(gen_random_uuid(),180) IS NOT NULL THEN RAISE EXCEPTION 'Exhausted unactivated job reclaimed'; END IF;
    RESET ROLE;
    IF NOT EXISTS(SELECT 1 FROM public.review_runs r JOIN public.review_jobs j ON j.id=r.job_id
        WHERE r.id=(task->>'run_id')::uuid AND r.outcome='unknown' AND r.execution_id IS NULL AND j.status='failed') THEN
        RAISE EXCEPTION 'Final pre-activation crash left a permanently running ledger'; END IF;
    SET LOCAL ROLE service_role;
    deletion:=public.request_contract_deletion(actor,contract);
    IF public.record_review_component_event(job,token,event) OR public.finish_review_job(job,token,'completed',NULL,report) THEN
        RAISE EXCEPTION 'Deletion fence bypassed'; END IF;
    RESET ROLE;
    UPDATE public.review_jobs SET quiescence_until=clock_timestamp()-interval '1 second';
    SET LOCAL ROLE service_role;
    d:=public.claim_contract_deletion(180);
    IF d IS NULL OR public.finish_contract_deletion(deletion,gen_random_uuid(),true) THEN RAISE EXCEPTION 'Deletion lease validation failed'; END IF;
    IF NOT public.finish_contract_deletion(deletion,(d->>'lease_token')::uuid,true) THEN RAISE EXCEPTION 'Provenance purge failed'; END IF;
    RESET ROLE;
    IF EXISTS(SELECT 1 FROM public.review_runs) OR EXISTS(SELECT 1 FROM public.review_component_calls)
        OR EXISTS(SELECT 1 FROM public.review_report_provenance) OR EXISTS(SELECT 1 FROM public.contracts)
        OR EXISTS(SELECT 1 FROM public.review_executions) THEN RAISE EXCEPTION 'Deletion retained private metadata'; END IF;
    IF NOT EXISTS(SELECT 1 FROM public.data_deletion_requests WHERE id=deletion AND status='completed') THEN RAISE EXCEPTION 'Tombstone missing'; END IF;
END $$;
-- ACL is distinct from row filtering: no client table/column privileges or RLS policies.
DO $$ DECLARE n text; role_name text; column_name text; signature regprocedure; BEGIN
    FOREACH n IN ARRAY ARRAY['review_runs','review_component_calls','review_report_provenance'] LOOP
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=('public.'||n)::regclass)
            OR EXISTS(SELECT 1 FROM pg_policy WHERE polrelid=('public.'||n)::regclass) THEN RAISE EXCEPTION 'RLS default deny missing'; END IF;
        IF EXISTS(SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
            WHERE c.oid=('public.'||n)::regclass AND a.grantee=0) THEN RAISE EXCEPTION 'PUBLIC table grant'; END IF;
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
            IF has_table_privilege(role_name,'public.'||n,'SELECT,INSERT,UPDATE,DELETE')
                OR has_any_column_privilege(role_name,'public.'||n,'SELECT,INSERT,UPDATE') THEN RAISE EXCEPTION 'Inherited/direct ACL exposed'; END IF;
        END LOOP;
        FOR column_name IN SELECT attname FROM pg_attribute WHERE attrelid=('public.'||n)::regclass AND attnum>0 AND NOT attisdropped LOOP
            IF EXISTS(SELECT 1 FROM pg_attribute c CROSS JOIN LATERAL aclexplode(c.attacl) a
                WHERE c.attrelid=('public.'||n)::regclass AND c.attname=column_name AND a.grantee=0) THEN RAISE EXCEPTION 'PUBLIC column grant'; END IF;
        END LOOP;
    END LOOP;
    FOR signature IN SELECT p.oid::regprocedure FROM pg_proc p JOIN pg_namespace ns ON ns.oid=p.pronamespace
        WHERE ns.nspname='safenest_private' AND (p.proname LIKE '%pre_0014' OR p.proname IN ('guard_review_provenance','canonical_review_json','close_expired_review_run')) LOOP
        IF has_function_privilege('service_role',signature,'EXECUTE') THEN RAISE EXCEPTION 'Private bypass exposed'; END IF;
    END LOOP;
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF has_function_privilege(role_name,'public.record_review_component_event(uuid,uuid,jsonb)','EXECUTE') THEN RAISE EXCEPTION 'Client metadata RPC exposed'; END IF;
    END LOOP;
END $$;
ROLLBACK;
BEGIN READ ONLY;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.review_runs)
        OR EXISTS(SELECT 1 FROM public.review_component_calls) OR EXISTS(SELECT 1 FROM public.review_report_provenance)
        OR EXISTS(SELECT 1 FROM public.data_deletion_requests)
        OR to_regprocedure('pg_temp.expect_provenance_error(text,text)') IS NOT NULL THEN
        RAISE EXCEPTION '0014 fixture/helper rollback failed'; END IF;
    RAISE NOTICE '0014 atomicity, retry, idempotency, ACL, deletion and rollback passed';
END $$;
COMMIT;
