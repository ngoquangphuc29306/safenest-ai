-- Stop and drain ALL v1 workers BEFORE applying. New workers require protocol v2.
-- Lease expiry is not proof of process death. Unknown execution hosts block deletion.
BEGIN;
LOCK TABLE public.review_jobs IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM public.review_jobs WHERE status='running') THEN
        RAISE EXCEPTION 'Drain existing workers before migration' USING ERRCODE='55000';
    END IF;
END $$;
CREATE TABLE public.review_executions (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL,
    contract_id uuid NOT NULL,
    lease_token uuid NOT NULL,
    host_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    released_at timestamptz,
    CHECK(released_at IS NULL OR released_at>=created_at)
);
-- Opaque references intentionally survive job purge until deletion completes atomically.
-- Activation validates all relationships under the parent lock; never trust supplied IDs.
CREATE UNIQUE INDEX review_executions_active_job_idx ON public.review_executions(job_id) WHERE released_at IS NULL;
CREATE INDEX review_executions_active_contract_idx ON public.review_executions(contract_id) WHERE released_at IS NULL;
ALTER TABLE public.review_executions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.review_executions FROM PUBLIC,anon,authenticated,service_role;
ALTER FUNCTION public.claim_review_job(uuid,integer) SET SCHEMA safenest_private;
REVOKE ALL ON FUNCTION safenest_private.claim_review_job(uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.claim_review_job_v2(p_worker_id uuid,p_lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; r public.contract_reviews; j public.review_jobs; token uuid;
BEGIN
    IF p_worker_id IS NULL OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'Invalid worker lease' USING ERRCODE='22023';
    END IF;
    SELECT c0.* INTO c FROM public.contracts c0 JOIN public.contract_reviews r0 ON r0.contract_id=c0.id
        JOIN public.review_jobs j0 ON j0.review_id=r0.id
        WHERE NOT EXISTS(SELECT 1 FROM public.review_executions e WHERE e.job_id=j0.id AND e.released_at IS NULL) AND c0.deletion_status='active' AND c0.upload_status='ready' AND (
            (j0.status IN ('queued','retry_wait') AND j0.available_at<=clock_timestamp())
            OR (j0.status='running' AND j0.lease_expires_at<=clock_timestamp()))
        ORDER BY j0.available_at,j0.id LIMIT 1 FOR UPDATE OF c0 SKIP LOCKED;
    IF c.id IS NULL THEN RETURN NULL; END IF;
    SELECT r0.* INTO r FROM public.contract_reviews r0 JOIN public.review_jobs j0 ON j0.review_id=r0.id
        WHERE NOT EXISTS(SELECT 1 FROM public.review_executions e WHERE e.job_id=j0.id AND e.released_at IS NULL) AND r0.contract_id=c.id AND ((j0.status IN ('queued','retry_wait') AND j0.available_at<=clock_timestamp())
            OR (j0.status='running' AND j0.lease_expires_at<=clock_timestamp()))
        ORDER BY j0.available_at,j0.id LIMIT 1 FOR UPDATE OF r0 SKIP LOCKED;
    IF r.id IS NULL THEN RETURN NULL; END IF;
    SELECT * INTO j FROM public.review_jobs WHERE review_id=r.id FOR UPDATE SKIP LOCKED;
    IF j.id IS NULL THEN RETURN NULL; END IF;
    IF j.attempt_count>=j.max_attempts THEN
        UPDATE public.review_jobs SET status='failed',last_error_code='PIPELINE_ERROR',lease_token=NULL,
            lease_expires_at=NULL,worker_id=NULL,updated_at=now() WHERE id=j.id;
        UPDATE public.contract_reviews SET status='failed',error_code='PIPELINE_ERROR',result_json=NULL,
            completed_at=now() WHERE id=r.id;
        RETURN NULL;
    END IF;
    token:=gen_random_uuid();
    UPDATE public.review_jobs SET status='running',attempt_count=attempt_count+1,claimed_at=clock_timestamp(),
        lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),lease_token=token,
        worker_id=p_worker_id,updated_at=now() WHERE id=j.id;
    UPDATE public.contract_reviews SET status='processing',error_code=NULL,result_json=NULL,
        started_at=coalesce(started_at,now()),completed_at=NULL WHERE id=r.id;
    RETURN jsonb_build_object('job_id',j.id,'review_id',r.id,'contract_id',c.id,'lease_token',token,
        'corpus_version',r.corpus_version,'storage_path',c.storage_path,'content_type',c.detected_content_type,
        'size_bytes',c.size_bytes,'attempt_count',j.attempt_count+1,'owner_id',c.owner_id);
END;
$$;
CREATE FUNCTION public.activate_review_execution(p_execution_id uuid,p_job_id uuid,p_lease_token uuid,p_host_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; accepted uuid;
BEGIN
    SELECT r.contract_id INTO target FROM public.review_jobs j JOIN public.contract_reviews r ON r.id=j.review_id WHERE j.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='active' AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM public.review_jobs WHERE id=p_job_id AND status='running' AND lease_token=p_lease_token AND lease_expires_at>clock_timestamp() FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO public.review_executions(id,job_id,contract_id,lease_token,host_id)
        VALUES(p_execution_id,p_job_id,target,p_lease_token,p_host_id) ON CONFLICT(id) DO NOTHING RETURNING id INTO accepted;
    RETURN accepted IS NOT NULL;
END $$;
CREATE FUNCTION public.review_execution_is_current(p_execution_id uuid,p_lease_token uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path='' AS $$
    SELECT EXISTS(SELECT 1 FROM public.review_executions e JOIN public.review_jobs j ON j.id=e.job_id
        JOIN public.contracts c ON c.id=e.contract_id WHERE e.id=p_execution_id AND e.lease_token=p_lease_token
        AND e.released_at IS NULL AND j.status='running' AND j.lease_token=p_lease_token
        AND j.lease_expires_at>clock_timestamp() AND c.deletion_status='active' AND c.upload_status='ready');
$$;
CREATE FUNCTION public.release_review_execution(p_execution_id uuid,p_lease_token uuid,p_host_id uuid,p_job_id uuid,p_contract_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE moment timestamptz:=clock_timestamp(); accepted uuid;
BEGIN
    PERFORM 1 FROM public.contracts WHERE id=p_contract_id FOR UPDATE;
    IF NOT FOUND THEN
        -- No parent => activation cannot succeed. Do not recreate even opaque job
        -- metadata after completed deletion. Unexpected active orphans stay blocked.
        RETURN NOT EXISTS(SELECT 1 FROM public.review_executions WHERE id=p_execution_id AND released_at IS NULL);
    END IF;
    -- Durable release tombstone also fences an activation request arriving AFTER a
    -- timed-out caller cleaned its workspace. Missing activation is NOT proof of abort.
    INSERT INTO public.review_executions AS e(id,job_id,contract_id,lease_token,host_id,created_at,released_at)
        VALUES(p_execution_id,p_job_id,p_contract_id,p_lease_token,p_host_id,moment,moment)
        ON CONFLICT(id) DO UPDATE SET released_at=coalesce(e.released_at,moment)
        WHERE e.lease_token=p_lease_token AND e.host_id=p_host_id AND e.job_id=p_job_id AND e.contract_id=p_contract_id
        RETURNING id INTO accepted;
    RETURN accepted IS NOT NULL;
END $$;
ALTER FUNCTION public.finish_review_job(uuid,uuid,text,text,jsonb) SET SCHEMA safenest_private;
REVOKE ALL ON FUNCTION safenest_private.finish_review_job(uuid,uuid,text,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.finish_review_job(p_job_id uuid,p_lease_token uuid,p_status text,p_error_code text,p_report jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    IF NOT EXISTS(SELECT 1 FROM public.review_executions WHERE job_id=p_job_id AND lease_token=p_lease_token AND released_at IS NULL) THEN RETURN false; END IF;
    RETURN safenest_private.finish_review_job(p_job_id,p_lease_token,p_status,p_error_code,p_report);
END $$;
CREATE OR REPLACE FUNCTION public.claim_contract_deletion(p_lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; d public.data_deletion_requests; token uuid; paths jsonb;
BEGIN
    IF p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'Invalid lease' USING ERRCODE='22023';
    END IF;
    SELECT c0.* INTO c FROM public.contracts c0 JOIN public.data_deletion_requests d0 ON d0.resource_id=c0.id
        WHERE ((d0.attempt_count<3 AND d0.status IN ('accepted','failed') AND d0.available_at<=clock_timestamp())
            OR (d0.status='processing' AND d0.lease_expires_at<=clock_timestamp()))
        AND NOT EXISTS (SELECT 1 FROM public.review_executions e WHERE e.contract_id=c0.id AND e.released_at IS NULL)
        AND NOT EXISTS (SELECT 1 FROM public.review_jobs j JOIN public.contract_reviews r ON r.id=j.review_id
            WHERE r.contract_id=c0.id AND j.quiescence_until>clock_timestamp())
        ORDER BY d0.created_at,d0.id LIMIT 1 FOR UPDATE OF c0 SKIP LOCKED;
    IF c.id IS NULL THEN RETURN NULL; END IF;
    SELECT * INTO d FROM public.data_deletion_requests WHERE resource_id=c.id AND requester_id=c.owner_id FOR UPDATE;
    IF d.attempt_count>=3 THEN
        UPDATE public.contracts SET deletion_status='deletion_failed' WHERE id=c.id;
        UPDATE public.data_deletion_requests SET status='failed',last_error_code='DELETION_FAILED',
            lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=d.id;
        RETURN NULL;
    END IF;
    token:=gen_random_uuid();
    UPDATE public.contracts SET deletion_status='deleting' WHERE id=c.id;
    UPDATE public.data_deletion_requests SET status='processing',attempt_count=attempt_count+1,
        lease_token=token,lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),updated_at=now() WHERE id=d.id;
    SELECT coalesce(jsonb_agg(extracted_text_path),'[]') INTO paths FROM public.contract_extractions WHERE contract_id=c.id;
    RETURN jsonb_build_object('deletion_request_id',d.id,'contract_id',c.id,'owner_id',c.owner_id,
        'lease_token',token,'storage_paths',jsonb_build_array(c.storage_path)||paths);
END;
$$;
ALTER FUNCTION public.finish_contract_deletion(uuid,uuid,boolean) SET SCHEMA safenest_private;
REVOKE ALL ON FUNCTION safenest_private.finish_contract_deletion(uuid,uuid,boolean) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.finish_contract_deletion(p_deletion_id uuid,p_lease_token uuid,p_success boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; accepted boolean;
BEGIN
    SELECT resource_id INTO target FROM public.data_deletion_requests WHERE id=p_deletion_id;
    PERFORM 1 FROM public.contracts WHERE id=target FOR UPDATE;
    IF EXISTS(SELECT 1 FROM public.review_executions WHERE contract_id=target AND released_at IS NULL) THEN RETURN false; END IF;
    accepted:=safenest_private.finish_contract_deletion(p_deletion_id,p_lease_token,p_success);
    IF accepted AND p_success THEN DELETE FROM public.review_executions WHERE contract_id=target; END IF;
    RETURN accepted;
END $$;
DO $$ DECLARE signature text; BEGIN
    FOREACH signature IN ARRAY ARRAY['public.claim_review_job_v2(uuid,integer)',
        'public.activate_review_execution(uuid,uuid,uuid,uuid)', 'public.review_execution_is_current(uuid,uuid)',
        'public.release_review_execution(uuid,uuid,uuid,uuid,uuid)', 'public.finish_review_job(uuid,uuid,text,text,jsonb)',
        'public.finish_contract_deletion(uuid,uuid,boolean)'] LOOP
        EXECUTE 'REVOKE ALL ON FUNCTION '||signature||' FROM PUBLIC,anon,authenticated,service_role';
        EXECUTE 'GRANT EXECUTE ON FUNCTION '||signature||' TO service_role';
    END LOOP;
END $$;
NOTIFY pgrst,'reload schema';
COMMIT;
