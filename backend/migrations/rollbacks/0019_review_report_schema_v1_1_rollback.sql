-- Rollback of 0019. Only for a database that has NEVER stored a 1.1 review: persisted 1.1 reports are digest-bound and are
-- never downgraded, so this script refuses (SQLSTATE 55000) and changes nothing while any exists. Set
-- REVIEW_SCHEMA_VERSION=1.0 on every API process first. Restores the 0005 function, the 0014 claim wrapper and the 1.0 CHECK.
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF to_regprocedure('public.create_contract_review(uuid,uuid,text,text,text,integer,text)') IS NULL THEN
        RAISE EXCEPTION '0019 is not applied' USING ERRCODE='55000'; END IF;
    IF EXISTS (SELECT 1 FROM public.contract_reviews WHERE schema_version='1.1') THEN
        RAISE EXCEPTION 'Report schema 1.1 reviews exist; keep 0019 in place' USING ERRCODE='55000'; END IF;
END $$;
ALTER TABLE public.contract_reviews DROP CONSTRAINT contract_reviews_v1_1_coverage_check;
ALTER TABLE public.contract_reviews DROP CONSTRAINT contract_reviews_schema_version_check;
ALTER TABLE public.contract_reviews ADD CONSTRAINT contract_reviews_schema_version_check CHECK (schema_version='1.0');

DROP FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer,text);
CREATE FUNCTION public.create_contract_review(p_actor_id uuid,p_contract_id uuid,p_key_hash text,
    p_fingerprint text,p_corpus_version text,p_max_attempts integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; key_row public.idempotency_keys; review_id uuid;
BEGIN
    SELECT * INTO c FROM public.contracts WHERE id=p_contract_id AND owner_id=p_actor_id FOR UPDATE;
    IF c.id IS NULL OR c.deletion_status<>'active' THEN
        RAISE EXCEPTION 'Contract unavailable' USING ERRCODE='P0002';
    END IF;
    IF c.upload_status<>'ready' THEN RAISE EXCEPTION 'Contract not ready' USING ERRCODE='SN002'; END IF;
    IF p_key_hash IS NULL OR p_key_hash !~ '^[0-9a-f]{64}$' OR p_fingerprint IS NULL OR p_fingerprint !~ '^[0-9a-f]{64}$'
        OR p_corpus_version IS NULL OR btrim(p_corpus_version)='' THEN
        RAISE EXCEPTION 'Invalid review parameters' USING ERRCODE='22023';
    END IF;
    -- Same user/key across different contracts also serializes. Hash collisions only serialize extra work.
    PERFORM pg_advisory_xact_lock(hashtextextended(p_actor_id::text||p_key_hash,0));
    SELECT * INTO key_row FROM public.idempotency_keys
        WHERE user_id=p_actor_id AND key_hash=p_key_hash AND resource_type='contract_review';
    IF key_row.id IS NOT NULL THEN
        IF key_row.request_fingerprint<>p_fingerprint THEN
            RAISE EXCEPTION 'Idempotency conflict' USING ERRCODE='SN001';
        END IF;
        RETURN jsonb_build_object('created',false,'review',safenest_private.review_response(key_row.resource_id));
    END IF;
    INSERT INTO public.contract_reviews (contract_id,owner_id,schema_version,corpus_version)
        VALUES (p_contract_id,p_actor_id,'1.0',p_corpus_version) RETURNING id INTO review_id;
    INSERT INTO public.review_jobs (review_id,max_attempts) VALUES (review_id,p_max_attempts);
    INSERT INTO public.idempotency_keys (user_id,key_hash,resource_type,request_fingerprint,resource_id)
        VALUES (p_actor_id,p_key_hash,'contract_review',p_fingerprint,review_id);
    RETURN jsonb_build_object('created',true,'review',safenest_private.review_response(review_id));
END;
$$;
REVOKE ALL ON FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer) TO service_role;

CREATE OR REPLACE FUNCTION public.claim_review_job_v2(p_worker_id uuid,p_lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE task jsonb; run_id uuid;
BEGIN
    task:=safenest_private.claim_review_job_v2_pre_0014(p_worker_id,p_lease_seconds);
    IF task IS NULL THEN RETURN NULL; END IF;
    UPDATE public.review_component_calls c SET outcome='unknown',ended_at=clock_timestamp()
        FROM public.review_runs r WHERE c.run_id=r.id AND r.job_id=(task->>'job_id')::uuid AND c.outcome='started';
    UPDATE public.review_runs SET outcome='unknown',ended_at=clock_timestamp()
        WHERE job_id=(task->>'job_id')::uuid AND outcome='running';
    INSERT INTO public.review_runs(job_id,review_id,contract_id,job_attempt,corpus_version)
        VALUES((task->>'job_id')::uuid,(task->>'review_id')::uuid,(task->>'contract_id')::uuid,
            (task->>'attempt_count')::integer,task->>'corpus_version') RETURNING id INTO run_id;
    RETURN task||jsonb_build_object('run_id',run_id);
END $$;
REVOKE ALL ON FUNCTION public.claim_review_job_v2(uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.claim_review_job_v2(uuid,integer) TO service_role;
COMMIT;
