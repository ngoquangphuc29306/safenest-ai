-- ONLY an empty disposable LOCAL database after 0001/0002/0004/0005. Never cloud.
-- Fresh owner connection, CREATEROLE, no concurrent worker/session; ON_ERROR_STOP=1.
-- Explicit SET safenest.test_environment='disposable_local' is operator opt-in, not detection.
BEGIN;
DO $$
BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_user<>session_user THEN RAISE EXCEPTION 'Disposable local owner required'; END IF;
    IF EXISTS (SELECT 1 FROM auth.users) OR EXISTS (SELECT 1 FROM public.contracts)
        OR EXISTS (SELECT 1 FROM public.contract_reviews) OR EXISTS (SELECT 1 FROM public.review_jobs)
        OR EXISTS (SELECT 1 FROM public.data_deletion_requests) OR EXISTS (SELECT 1 FROM public.idempotency_keys)
        OR EXISTS (SELECT 1 FROM public.contract_extractions) OR EXISTS (SELECT 1 FROM public.audit_logs) THEN
        RAISE EXCEPTION 'Requires fresh empty disposable database; never touch existing data';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='safenest_mvp_review_probe') THEN
        RAISE EXCEPTION 'Probe role already exists';
    END IF;
END;
$$;
CREATE FUNCTION pg_temp.expect_error(statement text,expected_state text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE=expected_state THEN RETURN; END IF; RAISE; END;
    RAISE EXCEPTION 'Expected SQLSTATE %',expected_state;
END;
$$;
GRANT EXECUTE ON FUNCTION pg_temp.expect_error(text,text) TO service_role,anon,authenticated;
INSERT INTO auth.users (id) VALUES
    ('95000000-0000-4000-8000-000000000001'),('95000000-0000-4000-8000-000000000002');
SET LOCAL ROLE service_role;
INSERT INTO public.contracts (id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
VALUES ('96000000-0000-4000-8000-000000000001','95000000-0000-4000-8000-000000000001',
    '95000000-0000-4000-8000-000000000001/96000000-0000-4000-8000-000000000001/source.jpg','[DEMO].jpg','image/jpeg',3),
    ('96000000-0000-4000-8000-000000000002','95000000-0000-4000-8000-000000000001',
    '95000000-0000-4000-8000-000000000001/96000000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
UPDATE public.contracts SET upload_status='ready' WHERE owner_id='95000000-0000-4000-8000-000000000001';
DO $$
DECLARE
    actor uuid:='95000000-0000-4000-8000-000000000001'; other_actor uuid:='95000000-0000-4000-8000-000000000002';
    contract_uuid uuid:='96000000-0000-4000-8000-000000000001';
    accepted jsonb; replay jsonb; claimed jsonb; review_uuid uuid; deletion_uuid uuid; response jsonb;
    report jsonb:='{"schema_version":"1.0","corpus_version":"demo","input_quality":"acceptable",
        "document_summary":"[DEMO] Database smoke fixture.","findings":[],
        "overall_assessment":{"summary":"[DEMO] No actual legal analysis performed.","overall_risk_level":"undetermined","limitations":[]},
        "disclaimer":"[DEMO] Not legal advice."}';
BEGIN
    accepted:=public.create_contract_review(actor,contract_uuid,repeat('a',64),repeat('b',64),'demo',3);
    review_uuid:=(accepted->'review'->>'review_id')::uuid;
    replay:=public.create_contract_review(actor,contract_uuid,repeat('a',64),repeat('b',64),'changed-config',3);
    IF accepted->>'created'<>'true' OR replay->>'created'<>'false' OR replay->'review'->>'review_id'<>review_uuid::text THEN
        RAISE EXCEPTION 'Atomic idempotency/replay failed';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.create_contract_review(%L,%L,%L,%L,''demo'',3)',
        actor,'96000000-0000-4000-8000-000000000002',repeat('a',64),repeat('c',64)),'SN001');
    PERFORM pg_temp.expect_error(format('SELECT public.get_my_review(%L,%L)',other_actor,review_uuid),'P0002');
    claimed:=public.claim_review_job(gen_random_uuid(),180);
    IF claimed->>'review_id'<>review_uuid::text OR public.claim_review_job(gen_random_uuid(),180) IS NOT NULL THEN
        RAISE EXCEPTION 'Job claimed twice before lease expiry';
    END IF;
    IF public.finish_review_job((claimed->>'job_id')::uuid,gen_random_uuid(),'completed',NULL,report) THEN
        RAISE EXCEPTION 'Stale token accepted';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.finish_review_job(%L,%L,''completed'',NULL,NULL)',
        claimed->>'job_id',claimed->>'lease_token'),'23514');
    IF NOT public.finish_review_job((claimed->>'job_id')::uuid,(claimed->>'lease_token')::uuid,'completed',NULL,report) THEN
        RAISE EXCEPTION 'Valid report completion rejected';
    END IF;
    response:=public.get_my_review(actor,review_uuid);
    IF response->>'status'<>'completed' OR response->'report'->>'corpus_version'<>'demo' THEN
        RAISE EXCEPTION 'Owner report read failed';
    END IF;
    -- Create another active job; deleting immediately fences its worker result.
    accepted:=public.create_contract_review(actor,contract_uuid,repeat('d',64),repeat('b',64),'demo',3);
    claimed:=public.claim_review_job(gen_random_uuid(),180);
    deletion_uuid:=public.request_contract_deletion(actor,contract_uuid);
    IF deletion_uuid<>public.request_contract_deletion(actor,contract_uuid) THEN
        RAISE EXCEPTION 'Deletion acceptance is not idempotent';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.get_my_contract(%L,%L)',actor,contract_uuid),'P0002');
    PERFORM pg_temp.expect_error(format('SELECT public.get_my_review(%L,%L)',actor,review_uuid),'P0002');
    PERFORM pg_temp.expect_error(format('SELECT public.create_contract_review(%L,%L,%L,%L,''demo'',3)',
        actor,contract_uuid,repeat('e',64),repeat('b',64)),'P0002');
    IF public.finish_review_job((claimed->>'job_id')::uuid,(claimed->>'lease_token')::uuid,'completed',NULL,report) THEN
        RAISE EXCEPTION 'Running worker resurrected deleted report';
    END IF;
    IF public.claim_contract_deletion(180) IS NOT NULL THEN
        RAISE EXCEPTION 'Physical deletion did not wait for running-worker quiescence';
    END IF;
END;
$$;
RESET ROLE;
-- Test clock control: only synthetic fixtures in this explicitly empty database, no sleep.
UPDATE public.review_jobs SET quiescence_until=clock_timestamp()-interval '1 second'
WHERE review_id IN (SELECT id FROM public.contract_reviews WHERE contract_id='96000000-0000-4000-8000-000000000001');
SET LOCAL ROLE service_role;
DO $$
DECLARE task jsonb;
BEGIN
    task:=public.claim_contract_deletion(180);
    IF task IS NULL OR jsonb_array_length(task->'storage_paths')<>1 THEN
        RAISE EXCEPTION 'Deletion manifest missing';
    END IF;
    -- SQL-only fixture: no Storage object was created. Simulate removal failure first.
    IF NOT public.finish_contract_deletion((task->>'deletion_request_id')::uuid,(task->>'lease_token')::uuid,false) THEN
        RAISE EXCEPTION 'Failure transition rejected';
    END IF;
END;
$$;
RESET ROLE;
UPDATE public.data_deletion_requests SET available_at=clock_timestamp()-interval '1 second'
    WHERE resource_id='96000000-0000-4000-8000-000000000001';
SET LOCAL ROLE service_role;
DO $$
DECLARE task jsonb; response jsonb;
BEGIN
    task:=public.claim_contract_deletion(180);
    IF task IS NULL OR NOT public.finish_contract_deletion((task->>'deletion_request_id')::uuid,
        (task->>'lease_token')::uuid,true) THEN RAISE EXCEPTION 'Cleanup completion failed'; END IF;
    response:=public.get_my_deletion_request('95000000-0000-4000-8000-000000000001',(task->>'deletion_request_id')::uuid);
    IF response->>'status'<>'completed' THEN RAISE EXCEPTION 'Completion status missing'; END IF;
    -- Keep a separate accessible review so the RLS probe below tests filtering real rows.
    PERFORM public.create_contract_review('95000000-0000-4000-8000-000000000001',
        '96000000-0000-4000-8000-000000000002',repeat('f',64),repeat('a',64),'demo',3);
END;
$$;
RESET ROLE;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.contracts WHERE id='96000000-0000-4000-8000-000000000001')
        OR EXISTS (SELECT 1 FROM public.contract_reviews WHERE contract_id='96000000-0000-4000-8000-000000000001')
        OR EXISTS (SELECT 1 FROM public.review_jobs j JOIN public.contract_reviews r ON r.id=j.review_id
            WHERE r.contract_id='96000000-0000-4000-8000-000000000001')
        OR EXISTS (SELECT 1 FROM public.contract_extractions) THEN
        RAISE EXCEPTION 'System-controlled database data not purged';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.contract_reviews) OR NOT EXISTS (SELECT 1 FROM public.data_deletion_requests) THEN
        RAISE EXCEPTION 'RLS probe requires actual rows visible to owner';
    END IF;
    IF has_table_privilege('service_role','public.contract_reviews','SELECT')
        OR has_any_column_privilege('authenticated','public.contract_reviews','SELECT') THEN
        RAISE EXCEPTION 'Unexpected direct report grant';
    END IF;
END;
$$;
-- ACL checks and actual default-deny RLS are separate. No production role gets a grant.
SET LOCAL ROLE anon;
SELECT pg_temp.expect_error('SELECT * FROM public.contract_reviews','42501');
SELECT pg_temp.expect_error('SELECT public.claim_review_job(gen_random_uuid(),180)','42501');
RESET ROLE;
CREATE ROLE safenest_mvp_review_probe NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
-- The runner has CREATEROLE, not necessarily SUPERUSER. Grant only the test role to
-- its creator so SET ROLE is possible; the probe gains no membership/owner/BYPASSRLS.
-- Both the role and this membership disappear at ROLLBACK.
GRANT safenest_mvp_review_probe TO CURRENT_USER;
GRANT USAGE ON SCHEMA public TO safenest_mvp_review_probe;
GRANT SELECT ON public.contract_reviews,public.data_deletion_requests TO safenest_mvp_review_probe;
SET LOCAL ROLE safenest_mvp_review_probe;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.data_deletion_requests) OR EXISTS (SELECT 1 FROM public.contract_reviews) THEN
        RAISE EXCEPTION 'Default-deny RLS leaked rows to probe';
    END IF;
END;
$$;
RESET ROLE;
ROLLBACK;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM auth.users WHERE id IN ('95000000-0000-4000-8000-000000000001','95000000-0000-4000-8000-000000000002'))
        OR EXISTS (SELECT 1 FROM public.contract_reviews) OR EXISTS (SELECT 1 FROM public.review_jobs)
        OR EXISTS (SELECT 1 FROM public.data_deletion_requests) OR EXISTS (SELECT 1 FROM public.idempotency_keys)
        OR EXISTS (SELECT 1 FROM public.audit_logs) OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname='safenest_mvp_review_probe') THEN
        RAISE EXCEPTION 'Fixture or probe role survived rollback';
    END IF;
    RAISE NOTICE '0005 lifecycle smoke assertions and rollback completed';
END;
$$;
