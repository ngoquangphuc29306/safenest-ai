-- LOCAL preparation. Apply after 0014 as owner. NOT applied to any shared database by this repository.
-- Forward-only, function-only: replaces public.record_review_component_event(uuid,uuid,jsonb) so the metadata
-- ledger accepts Gemini embedding identity (gemini-embedding-2, 768 dimensions, input policy, namespace id).
-- Gemini reports no model revision: it may NOT assert requested/embedding revision, preprocessing or segmenter.
-- Legacy (non-Gemini) embedding rules from 0014 are unchanged. No table, constraint, trigger or data change.
-- The signature, SECURITY DEFINER, search_path='' and the service_role-only EXECUTE grant are re-asserted below.
-- Does not touch 0014/0015/0016. No namespace id is hard-coded. Backout: re-run the function text from 0014.
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF to_regclass('public.review_component_calls') IS NULL
        OR to_regprocedure('public.record_review_component_event(uuid,uuid,jsonb)') IS NULL THEN
        RAISE EXCEPTION 'Apply 0014 before 0017' USING ERRCODE='55000';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION public.record_review_component_event(p_job_id uuid,p_lease_token uuid,p_event jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; j public.review_jobs; r public.review_runs; prior public.review_component_calls;
    source public.review_component_calls; key text; value jsonb; m jsonb; call_id uuid; kind text;
BEGIN
    SELECT v.contract_id INTO target FROM public.review_jobs x JOIN public.contract_reviews v ON v.id=x.review_id WHERE x.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='active' AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM public.contract_reviews WHERE id=(SELECT review_id FROM public.review_jobs WHERE id=p_job_id) FOR UPDATE;
    SELECT * INTO j FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    IF j.status<>'running' OR j.lease_token IS DISTINCT FROM p_lease_token OR j.lease_expires_at<=clock_timestamp() THEN RETURN false; END IF;
    SELECT * INTO r FROM public.review_runs WHERE job_id=j.id AND job_attempt=j.attempt_count AND outcome='running' FOR UPDATE;
    IF r.id IS NULL OR NOT public.review_execution_is_current(r.execution_id,p_lease_token) THEN RETURN false; END IF;
    IF jsonb_typeof(p_event) IS DISTINCT FROM 'object' OR octet_length(p_event::text)>8192 THEN
        RAISE EXCEPTION 'Invalid metadata event' USING ERRCODE='22023'; END IF;
    FOR key IN SELECT jsonb_object_keys(p_event) LOOP
        IF key<>ALL(ARRAY['call_id','kind','generation_index','operation_id','provider_attempt','metadata','outcome',
            'reported_model','reported_revision','revision_status','candidate_call_id','reused_from_call_id','artifact_digest']) THEN
            RAISE EXCEPTION 'Unexpected metadata field' USING ERRCODE='22023'; END IF;
    END LOOP;
    FOREACH key IN ARRAY ARRAY['reported_model','reported_revision'] LOOP
        IF p_event->>key IS NOT NULL AND (length(p_event->>key) NOT BETWEEN 1 AND 200
            OR p_event->>key !~ '^[A-Za-z0-9][A-Za-z0-9._/+-]*$'
            OR p_event->>key ~ '^(eyJ|sk-|sb_secret_|sb_publishable_)') THEN
            RAISE EXCEPTION 'Unsafe provider identity' USING ERRCODE='22023'; END IF;
    END LOOP;
    IF p_event->>'artifact_digest' IS NOT NULL AND p_event->>'artifact_digest' !~ '^[0-9a-f]{64}$'
        OR p_event->>'revision_status' IS NOT NULL AND p_event->>'revision_status' NOT IN ('reported','not_reported','not_applicable') THEN
        RAISE EXCEPTION 'Invalid receipt identity' USING ERRCODE='22023'; END IF;
    call_id:=(p_event->>'call_id')::uuid; kind:=p_event->>'kind';
    IF call_id IS NULL OR p_event->>'operation_id' IS NULL OR
        coalesce((p_event->>'provider_attempt')::integer,0)<1 OR
        ((p_event->>'generation_index') IS NOT NULL AND p_event->>'generation_index' NOT IN ('0','1')) THEN
        RAISE EXCEPTION 'Invalid event identity' USING ERRCODE='22023'; END IF;
    SELECT * INTO prior FROM public.review_component_calls WHERE id=call_id;
    IF prior.id IS NOT NULL AND prior.run_id<>r.id THEN RAISE EXCEPTION 'Cross-run event' USING ERRCODE='23514'; END IF;
    IF kind='start' THEN
        IF prior.id IS NOT NULL THEN
            IF prior.start_payload=p_event THEN RETURN true; END IF;
            RAISE EXCEPTION 'Conflicting start receipt' USING ERRCODE='23514';
        END IF;
        m:=p_event->'metadata';
        IF jsonb_typeof(m) IS DISTINCT FROM 'object' OR m->>'stage' IS NULL OR m->>'provider' IS NULL OR m->>'pipeline_version' IS NULL
            OR p_event->>'outcome' IS NOT NULL OR p_event->>'reused_from_call_id' IS NOT NULL
            OR p_event->>'reported_model' IS NOT NULL OR p_event->>'reported_revision' IS NOT NULL
            OR p_event->>'artifact_digest' IS NOT NULL THEN
            RAISE EXCEPTION 'Invalid start metadata' USING ERRCODE='22023'; END IF;
        FOR key,value IN SELECT * FROM jsonb_each(m) LOOP
            IF key<>ALL(ARRAY['stage','provider','pipeline_version','software_version','requested_model','requested_revision','prompt_version',
                'corpus_version','preprocessing_version','segmenter_id','segmenter_version','dimension','embedding_model','embedding_revision',
                'input_policy_version','embedding_namespace_id']) THEN
                RAISE EXCEPTION 'Unexpected component field' USING ERRCODE='22023'; END IF;
            IF value<>'null'::jsonb AND key<>'dimension' AND (jsonb_typeof(value)<>'string'
                OR length(value#>>'{}') NOT BETWEEN 1 AND 200 OR value#>>'{}' !~ '^[A-Za-z0-9][A-Za-z0-9._/+-]*$'
                OR value#>>'{}' ~ '^(eyJ|sk-|sb_secret_|sb_publishable_)') THEN
                RAISE EXCEPTION 'Unsafe metadata identifier' USING ERRCODE='22023'; END IF;
        END LOOP;
        IF m->'dimension' NOT IN ('null'::jsonb,'768'::jsonb)
            OR m->>'embedding_revision' IS NOT NULL AND m->>'embedding_revision' !~ '^[0-9a-f]{40}$'
            OR m->>'stage'<>'backend_validation' AND p_event->>'candidate_call_id' IS NOT NULL THEN
            RAISE EXCEPTION 'Invalid component field type' USING ERRCODE='22023'; END IF;
        IF m->>'embedding_namespace_id' IS NOT NULL AND m->>'embedding_namespace_id' !~ '^[0-9a-f]{64}$'
            OR (m->>'input_policy_version' IS NOT NULL OR m->>'embedding_namespace_id' IS NOT NULL)
            AND (m->>'provider' IS DISTINCT FROM 'gemini' OR m->>'stage' NOT IN ('embedding','retrieval')) THEN
            RAISE EXCEPTION 'Invalid embedding identity field' USING ERRCODE='22023'; END IF;
        IF m->>'corpus_version' IS NOT NULL AND m->>'corpus_version'<>r.corpus_version THEN
            RAISE EXCEPTION 'Wrong corpus' USING ERRCODE='23514'; END IF;
        IF m->>'provider'='gemini' AND (m->>'stage'='embedding' OR m->>'embedding_model' IS NOT NULL) THEN
            -- Gemini reports no revision: none, nor any segmenter/preprocessing, may be asserted for it.
            IF m->>'dimension' IS DISTINCT FROM '768' OR m->>'corpus_version' IS NULL
                OR m->>'input_policy_version' IS NULL OR m->>'embedding_namespace_id' IS NULL
                OR (m->>'stage'='embedding' AND (m->>'requested_model' IS NULL OR m->>'embedding_model' IS NOT NULL))
                OR (m->>'stage'<>'embedding' AND (m->>'stage'<>'retrieval' OR m->>'embedding_model' IS NULL))
                OR m->>'requested_revision' IS NOT NULL OR m->>'embedding_revision' IS NOT NULL
                OR m->>'preprocessing_version' IS NOT NULL OR m->>'segmenter_id' IS NOT NULL
                OR m->>'segmenter_version' IS NOT NULL THEN
                RAISE EXCEPTION 'Incomplete embedding identity' USING ERRCODE='22023'; END IF;
        END IF;
        IF m->>'provider' IS DISTINCT FROM 'gemini' AND m->>'stage'='embedding' AND (m->>'dimension' IS DISTINCT FROM '768'
            OR m->>'requested_model' IS DISTINCT FROM 'bkai-foundation-models/vietnamese-bi-encoder'
            OR coalesce(m->>'requested_revision','') !~ '^[0-9a-f]{40}$'
            OR m->>'preprocessing_version' IS NULL OR m->>'segmenter_id' IS NULL
            OR m->>'segmenter_version' IS NULL OR m->>'corpus_version' IS NULL) THEN
            RAISE EXCEPTION 'Incomplete embedding identity' USING ERRCODE='22023'; END IF;
        IF m->>'provider' IS DISTINCT FROM 'gemini' AND m->>'embedding_model' IS NOT NULL AND (m->>'stage'<>'retrieval'
            OR m->>'embedding_model'<>'bkai-foundation-models/vietnamese-bi-encoder'
            OR coalesce(m->>'embedding_revision','') !~ '^[0-9a-f]{40}$' OR m->>'dimension' IS DISTINCT FROM '768'
            OR m->>'corpus_version' IS NULL OR m->>'preprocessing_version' IS NULL
            OR m->>'segmenter_id' IS NULL OR m->>'segmenter_version' IS NULL) THEN
            RAISE EXCEPTION 'Incomplete retrieval index identity' USING ERRCODE='22023'; END IF;
        IF m->>'stage' IN ('llm_generation','ocr') AND (m->>'requested_model' IS NULL OR m->>'prompt_version' IS NULL) THEN
            RAISE EXCEPTION 'Model and prompt required' USING ERRCODE='22023'; END IF;
        INSERT INTO public.review_component_calls(id,run_id,call_seq,generation_index,operation_id,provider_attempt,stage,metadata,start_payload,candidate_call_id)
            VALUES(call_id,r.id,(SELECT coalesce(max(c.call_seq),0)+1 FROM public.review_component_calls c WHERE c.run_id=r.id),
                (p_event->>'generation_index')::integer,(p_event->>'operation_id')::uuid,
                (p_event->>'provider_attempt')::integer,m->>'stage',m,p_event,(p_event->>'candidate_call_id')::uuid);
    ELSIF kind='finish' THEN
        IF prior.id IS NULL OR prior.generation_index IS DISTINCT FROM (p_event->>'generation_index')::integer
            OR prior.operation_id IS DISTINCT FROM (p_event->>'operation_id')::uuid
            OR prior.provider_attempt IS DISTINCT FROM (p_event->>'provider_attempt')::integer
            OR p_event->>'metadata' IS NOT NULL OR p_event->>'reused_from_call_id' IS NOT NULL THEN
            RAISE EXCEPTION 'Missing or mismatched start' USING ERRCODE='23514'; END IF;
        IF prior.finish_payload IS NOT NULL THEN
            IF prior.finish_payload=p_event THEN RETURN true; END IF;
            RAISE EXCEPTION 'Conflicting finish receipt' USING ERRCODE='23514';
        END IF;
        FOREACH key IN ARRAY ARRAY['reported_model','reported_revision'] LOOP
            IF p_event->>key IS NOT NULL AND (length(p_event->>key) NOT BETWEEN 1 AND 200
                OR p_event->>key !~ '^[A-Za-z0-9][A-Za-z0-9._/+-]*$'
                OR p_event->>key ~ '^(eyJ|sk-|sb_secret_|sb_publishable_)') THEN
                RAISE EXCEPTION 'Unsafe provider identity' USING ERRCODE='22023'; END IF;
        END LOOP;
        IF (p_event->>'revision_status'='reported') IS DISTINCT FROM (p_event->>'reported_revision' IS NOT NULL)
            OR coalesce(p_event->>'revision_status','') NOT IN ('reported','not_reported','not_applicable')
            OR coalesce(p_event->>'outcome','') NOT IN ('succeeded','failed','unknown','rejected','not_configured') THEN
            RAISE EXCEPTION 'Invalid outcome or revision status' USING ERRCODE='22023'; END IF;
        IF p_event->>'artifact_digest' IS NOT NULL AND (prior.stage<>'backend_validation'
            OR p_event->>'artifact_digest' !~ '^[0-9a-f]{64}$') THEN
            RAISE EXCEPTION 'Invalid validation artifact digest' USING ERRCODE='22023'; END IF;
        UPDATE public.review_component_calls SET finish_payload=p_event,outcome=p_event->>'outcome',ended_at=clock_timestamp() WHERE id=call_id;
    ELSIF kind='reuse' THEN
        IF prior.id IS NOT NULL THEN
            IF prior.start_payload=p_event THEN RETURN true; END IF;
            RAISE EXCEPTION 'Conflicting reuse receipt' USING ERRCODE='23514'; END IF;
        SELECT * INTO source FROM public.review_component_calls WHERE id=(p_event->>'reused_from_call_id')::uuid
            AND run_id=r.id AND stage IN ('ocr','pdf_extraction') AND outcome='succeeded';
        IF source.id IS NULL OR p_event->>'metadata' IS NOT NULL OR p_event->>'outcome' IS NOT NULL THEN
            RAISE EXCEPTION 'Untrusted extraction cache reference' USING ERRCODE='23514'; END IF;
        INSERT INTO public.review_component_calls(id,run_id,call_seq,generation_index,operation_id,provider_attempt,stage,metadata,start_payload,
            reused_from_call_id,outcome,ended_at)
            VALUES(call_id,r.id,(SELECT coalesce(max(c.call_seq),0)+1 FROM public.review_component_calls c WHERE c.run_id=r.id),
                (p_event->>'generation_index')::integer,(p_event->>'operation_id')::uuid,
                (p_event->>'provider_attempt')::integer,source.stage,source.metadata,p_event,source.id,'reused',clock_timestamp());
    ELSE RAISE EXCEPTION 'Invalid metadata event kind' USING ERRCODE='22023'; END IF;
    RETURN true;
END $$;

REVOKE ALL ON FUNCTION public.record_review_component_event(uuid,uuid,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.record_review_component_event(uuid,uuid,jsonb) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
