-- Synthetic fixtures only; fresh disposable LOCAL database; ON_ERROR_STOP=1.
BEGIN;
DO $$ BEGIN
 IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
 OR current_database() NOT LIKE 'safenest_mvp_validation_%' OR current_user<>session_user
 OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.contracts)
 OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.review_executions) THEN
 RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
END $$;

INSERT INTO auth.users(id) VALUES('a1000000-0000-4000-8000-000000000001');
INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
VALUES('a1000000-0000-4000-8000-000000000002','a1000000-0000-4000-8000-000000000001',
'a1000000-0000-4000-8000-000000000001/a1000000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
UPDATE public.contracts SET upload_status='ready';
SET LOCAL ROLE service_role;
DO $$ DECLARE task jsonb; e uuid:=gen_random_uuid(); host uuid:=gen_random_uuid(); owner_id uuid:='a1000000-0000-4000-8000-000000000001'; BEGIN
 PERFORM public.create_contract_review(owner_id,'a1000000-0000-4000-8000-000000000002',repeat('a',64),repeat('b',64),'demo',3);
 task:=public.claim_review_job_v2(gen_random_uuid(),180);
 IF task IS NULL THEN RAISE EXCEPTION 'Claim missing'; END IF;
 IF public.activate_review_execution(e,(task->>'job_id')::uuid,gen_random_uuid(),host) THEN RAISE EXCEPTION 'Wrong token activated'; END IF;
 IF NOT public.release_review_execution('a1000000-0000-4000-8000-000000000003',(task->>'lease_token')::uuid,host,(task->>'job_id')::uuid,'a1000000-0000-4000-8000-000000000002') THEN RAISE EXCEPTION 'Early cleanup ACK failed'; END IF;
 IF public.activate_review_execution('a1000000-0000-4000-8000-000000000003',(task->>'job_id')::uuid,(task->>'lease_token')::uuid,host) THEN RAISE EXCEPTION 'Late activation bypassed cleanup tombstone'; END IF;
 IF NOT public.activate_review_execution(e,(task->>'job_id')::uuid,(task->>'lease_token')::uuid,host)
 OR NOT public.review_execution_is_current(e,(task->>'lease_token')::uuid) THEN RAISE EXCEPTION 'Activation failed'; END IF;
 IF public.release_review_execution(e,gen_random_uuid(),host,(task->>'job_id')::uuid,'a1000000-0000-4000-8000-000000000002') OR public.release_review_execution(e,(task->>'lease_token')::uuid,gen_random_uuid(),(task->>'job_id')::uuid,'a1000000-0000-4000-8000-000000000002') THEN RAISE EXCEPTION 'Forged acknowledgement'; END IF;
END $$;
RESET ROLE;
-- Test-clock advance; no sleeps or reliance on lease expiry as a liveness signal.
UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second';
SET LOCAL ROLE service_role;
DO $$ BEGIN
 IF public.claim_review_job_v2(gen_random_uuid(),180) IS NOT NULL THEN RAISE EXCEPTION 'Expired but active execution reclaimed'; END IF;
 PERFORM public.request_contract_deletion('a1000000-0000-4000-8000-000000000001','a1000000-0000-4000-8000-000000000002');
END $$;
RESET ROLE;
UPDATE public.review_jobs SET quiescence_until=clock_timestamp()-interval '1 second';
DO $$ DECLARE e public.review_executions; d jsonb; role_name text; BEGIN
 SELECT * INTO STRICT e FROM public.review_executions WHERE released_at IS NULL;
 IF public.review_execution_is_current(e.id,e.lease_token) THEN RAISE EXCEPTION 'Tombstone accepted as current'; END IF;
 IF public.claim_contract_deletion(180) IS NOT NULL THEN RAISE EXCEPTION 'Deletion bypassed live execution barrier'; END IF;
 IF public.finish_review_job(e.job_id,e.lease_token,'failed','PIPELINE_ERROR',NULL) THEN RAISE EXCEPTION 'Late result resurrected'; END IF;
 IF NOT public.release_review_execution(e.id,e.lease_token,e.host_id,e.job_id,e.contract_id) OR NOT public.release_review_execution(e.id,e.lease_token,e.host_id,e.job_id,e.contract_id) THEN RAISE EXCEPTION 'Cleanup acknowledgement not idempotent'; END IF;
 IF public.activate_review_execution(gen_random_uuid(),e.job_id,e.lease_token,e.host_id) THEN RAISE EXCEPTION 'Activation after tombstone'; END IF;
 d:=public.claim_contract_deletion(180);
 IF d IS NULL OR NOT public.finish_contract_deletion((d->>'deletion_request_id')::uuid,(d->>'lease_token')::uuid,true) THEN RAISE EXCEPTION 'Acknowledged deletion failed'; END IF;
 IF EXISTS(SELECT 1 FROM public.review_executions) OR EXISTS(SELECT 1 FROM public.contracts) THEN RAISE EXCEPTION 'Private state retained'; END IF;
 IF NOT public.release_review_execution(e.id,e.lease_token,e.host_id,e.job_id,e.contract_id) OR EXISTS(SELECT 1 FROM public.review_executions) THEN RAISE EXCEPTION 'Late ACK recreated deleted metadata'; END IF;
 FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
  IF has_table_privilege(role_name,'public.review_executions','SELECT,INSERT,UPDATE,DELETE') OR has_any_column_privilege(role_name,'public.review_executions','SELECT,INSERT,UPDATE') THEN RAISE EXCEPTION 'Execution journal direct ACL exposed'; END IF;
 END LOOP;
 IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.review_executions'::regclass) THEN RAISE EXCEPTION 'Missing RLS'; END IF;
 IF has_function_privilege('anon','public.activate_review_execution(uuid,uuid,uuid,uuid)','EXECUTE') OR has_function_privilege('authenticated','public.release_review_execution(uuid,uuid,uuid,uuid,uuid)','EXECUTE')
 OR has_function_privilege('service_role','safenest_private.claim_review_job(uuid,integer)','EXECUTE') THEN RAISE EXCEPTION 'Protocol privilege exposed'; END IF;
END $$;
ROLLBACK;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.review_executions) OR EXISTS(SELECT 1 FROM public.data_deletion_requests) THEN RAISE EXCEPTION 'Execution fixture rollback failed'; END IF;
 RAISE NOTICE '0010 execution barrier, ACL and rollback assertions passed';
END $$;
