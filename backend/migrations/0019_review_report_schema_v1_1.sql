-- 0019 (report schema v1.1, Coverage Ledger). Forward-only; apply after 0014 (and 0017) as owner. NOT applied to any
-- shared database by this repository. Design: docs/superpowers/specs/2026-11-06-coverage-ledger-schema-v1-1-design.md §9.
-- 1. contract_reviews.schema_version accepts '1.0' and '1.1'; a 1.1 report must carry a coverage object.
-- 2. create_contract_review gains p_schema_version DEFAULT '1.0' (one signature only: the 6-argument one is dropped in this
--    transaction so PostgREST never sees two overloads; callers that omit the argument keep getting '1.0').
-- 3. claim_review_job_v2 (the 0014 wrapper) also returns the review row's schema_version; behaviour otherwise unchanged.
-- finish_review_job, the result_json CHECK, canonical_review_json and every provenance function are NOT touched.
-- Rollback: rollbacks/0019_review_report_schema_v1_1_rollback.sql (refuses while any 1.1 review exists).
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF to_regclass('public.contract_reviews') IS NULL OR to_regprocedure('public.create_contract_review(uuid,uuid,text,text,text,integer)') IS NULL OR to_regprocedure('public.claim_review_job_v2(uuid,integer)') IS NULL
        OR to_regprocedure('safenest_private.claim_review_job_v2_pre_0014(uuid,integer)') IS NULL THEN
        RAISE EXCEPTION 'Apply 0005, 0010 and 0014 before 0019' USING ERRCODE='55000';
    END IF;
END $$;
DO $$
DECLARE found text[];
BEGIN
    -- The inline column CHECK of 0005 has a generated name: look it up by its exact definition, never by guessing.
    SELECT array_agg(conname) INTO found FROM pg_constraint
        WHERE conrelid='public.contract_reviews'::regclass AND contype='c'
          AND pg_get_constraintdef(oid) IN ('CHECK (((schema_version)::text = ''1.0''::text))');
    IF coalesce(array_length(found,1),0)<>1 THEN
        RAISE EXCEPTION 'Expected exactly one schema_version CHECK on contract_reviews' USING ERRCODE='55000';
    END IF;
    EXECUTE format('ALTER TABLE public.contract_reviews DROP CONSTRAINT %I',found[1]);
END $$;
ALTER TABLE public.contract_reviews ADD CONSTRAINT contract_reviews_schema_version_check
    CHECK (schema_version IN ('1.0','1.1'));
ALTER TABLE public.contract_reviews ADD CONSTRAINT contract_reviews_v1_1_coverage_check
    CHECK (schema_version='1.0' OR result_json IS NULL OR coalesce(jsonb_typeof(result_json->'coverage')='object',false));

DROP FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer);
CREATE FUNCTION public.create_contract_review(p_actor_id uuid,p_contract_id uuid,p_key_hash text,
    p_fingerprint text,p_corpus_version text,p_max_attempts integer,p_schema_version text DEFAULT '1.0') RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; key_row public.idempotency_keys; review_id uuid;
BEGIN
    SELECT * INTO c FROM public.contracts WHERE id=p_contract_id AND owner_id=p_actor_id FOR UPDATE;
    IF c.id IS NULL OR c.deletion_status<>'active' THEN
        RAISE EXCEPTION 'Contract unavailable' USING ERRCODE='P0002';
    END IF;
    IF c.upload_status<>'ready' THEN RAISE EXCEPTION 'Contract not ready' USING ERRCODE='SN002'; END IF;
    IF p_key_hash IS NULL OR p_key_hash !~ '^[0-9a-f]{64}$' OR p_fingerprint IS NULL OR p_fingerprint !~ '^[0-9a-f]{64}$'
        OR p_corpus_version IS NULL OR btrim(p_corpus_version)=''
        OR p_schema_version IS NULL OR p_schema_version NOT IN ('1.0','1.1') THEN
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
        VALUES (p_contract_id,p_actor_id,p_schema_version,p_corpus_version) RETURNING id INTO review_id;
    INSERT INTO public.review_jobs (review_id,max_attempts) VALUES (review_id,p_max_attempts);
    INSERT INTO public.idempotency_keys (user_id,key_hash,resource_type,request_fingerprint,resource_id)
        VALUES (p_actor_id,p_key_hash,'contract_review',p_fingerprint,review_id);
    RETURN jsonb_build_object('created',true,'review',safenest_private.review_response(review_id));
END;
$$;
REVOKE ALL ON FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer,text) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.create_contract_review(uuid,uuid,text,text,text,integer,text) TO service_role;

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
    RETURN task||jsonb_build_object('run_id',run_id,'schema_version',
        (SELECT r.schema_version FROM public.contract_reviews r WHERE r.id=(task->>'review_id')::uuid));
END $$;
REVOKE ALL ON FUNCTION public.claim_review_job_v2(uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.claim_review_job_v2(uuid,integer) TO service_role;
COMMIT;
