-- LOCAL preparation. Apply after 0013 as owner, with ALL review workers stopped/drained.
-- Forward-only: never infer historical provider metadata. No HTTP/report schema change.
-- Takes an ACCESS EXCLUSIVE review_jobs lock during installation. Use a maintenance window.
-- Backout: stop workers; retain ledger, do not drop history or enable an unfenced old writer.
BEGIN;
SET LOCAL lock_timeout='5s';
LOCK TABLE public.review_jobs IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
    IF to_regclass('public.review_report_provenance') IS NOT NULL
        OR NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname='listing_versions_validate_coordinates')
        OR EXISTS(SELECT 1 FROM public.review_jobs WHERE status='running')
        OR EXISTS(SELECT 1 FROM public.review_executions WHERE released_at IS NULL) THEN
        RAISE EXCEPTION 'Apply 0013, resolve executions and drain workers before 0014' USING ERRCODE='55000';
    END IF;
END $$;

ALTER TABLE public.review_jobs ADD CONSTRAINT review_jobs_id_review_unique UNIQUE(id,review_id);
CREATE TABLE public.review_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL,
    review_id uuid NOT NULL,
    contract_id uuid NOT NULL,
    job_attempt integer NOT NULL CHECK(job_attempt>0),
    execution_id uuid UNIQUE REFERENCES public.review_executions(id),
    corpus_version varchar(50) NOT NULL CHECK(btrim(corpus_version)<>''),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    outcome text NOT NULL DEFAULT 'running' CHECK(outcome IN
        ('running','succeeded','failed','retry_scheduled','cancelled','unknown')),
    FOREIGN KEY(job_id,review_id) REFERENCES public.review_jobs(id,review_id),
    FOREIGN KEY(review_id,contract_id) REFERENCES public.contract_reviews(id,contract_id),
    UNIQUE(job_id,job_attempt), UNIQUE(id,review_id),
    CHECK((outcome='running')=(ended_at IS NULL)),
    CHECK(ended_at IS NULL OR ended_at>=created_at)
);
CREATE INDEX review_runs_review_created_idx ON public.review_runs(review_id,created_at,id);
CREATE INDEX review_runs_contract_idx ON public.review_runs(contract_id);
CREATE TABLE public.review_component_calls (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES public.review_runs(id),
    -- Allocated while holding the run lock. Unlike a sequence, fixture rollback
    -- also rolls this ordering state back completely.
    call_seq bigint NOT NULL CHECK(call_seq>0),
    generation_index integer CHECK(generation_index IN (0,1)),
    operation_id uuid NOT NULL,
    provider_attempt integer NOT NULL CHECK(provider_attempt>0),
    stage text NOT NULL CHECK(stage IN
        ('pdf_extraction','ocr','embedding','retrieval','llm_generation','backend_validation','mock')),
    metadata jsonb NOT NULL CHECK(jsonb_typeof(metadata)='object'),
    start_payload jsonb NOT NULL,
    finish_payload jsonb,
    candidate_call_id uuid,
    reused_from_call_id uuid,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    outcome text NOT NULL DEFAULT 'started' CHECK(outcome IN
        ('started','succeeded','failed','unknown','rejected','not_configured','reused')),
    UNIQUE(run_id,id),
    UNIQUE(run_id,call_seq),
    UNIQUE(run_id,operation_id,provider_attempt),
    FOREIGN KEY(run_id,candidate_call_id) REFERENCES public.review_component_calls(run_id,id),
    FOREIGN KEY(run_id,reused_from_call_id) REFERENCES public.review_component_calls(run_id,id),
    CHECK((outcome='started')=(ended_at IS NULL)),
    CHECK(ended_at IS NULL OR ended_at>=created_at)
);
CREATE INDEX review_component_calls_run_seq_idx ON public.review_component_calls(run_id,call_seq);
CREATE INDEX review_component_calls_generation_idx ON public.review_component_calls(run_id,generation_index,stage);
CREATE TABLE public.review_report_provenance (
    review_id uuid PRIMARY KEY REFERENCES public.contract_reviews(id),
    run_id uuid NOT NULL,
    accepted_generation_index integer NOT NULL CHECK(accepted_generation_index IN (0,1)),
    candidate_call_id uuid NOT NULL,
    validation_call_id uuid NOT NULL,
    provenance_version integer NOT NULL DEFAULT 1 CHECK(provenance_version=1),
    accepted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY(run_id,review_id) REFERENCES public.review_runs(id,review_id),
    FOREIGN KEY(run_id,candidate_call_id) REFERENCES public.review_component_calls(run_id,id),
    FOREIGN KEY(run_id,validation_call_id) REFERENCES public.review_component_calls(run_id,id)
);
DO $$ DECLARE n text; BEGIN
    FOREACH n IN ARRAY ARRAY['review_runs','review_component_calls','review_report_provenance'] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',n);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,anon,authenticated,service_role',n);
    END LOOP;
END $$;

CREATE FUNCTION safenest_private.guard_review_provenance() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$ BEGIN
    IF TG_TABLE_NAME='review_report_provenance' THEN
        RAISE EXCEPTION 'Accepted provenance is immutable' USING ERRCODE='23514';
    ELSIF TG_TABLE_NAME='review_component_calls' THEN
        IF OLD.outcome<>'started' OR NEW.outcome='started'
            OR (to_jsonb(NEW)-ARRAY['finish_payload','outcome','ended_at']) IS DISTINCT FROM
               (to_jsonb(OLD)-ARRAY['finish_payload','outcome','ended_at']) THEN
            RAISE EXCEPTION 'Call identity and terminal receipts are immutable' USING ERRCODE='23514';
        END IF;
    ELSE
        IF OLD.outcome<>'running' OR
            (to_jsonb(NEW)-ARRAY['execution_id','outcome','ended_at']) IS DISTINCT FROM
            (to_jsonb(OLD)-ARRAY['execution_id','outcome','ended_at'])
            OR (OLD.execution_id IS NOT NULL AND NEW.execution_id IS DISTINCT FROM OLD.execution_id) THEN
            RAISE EXCEPTION 'Run identity and outcome are immutable' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER review_runs_immutable BEFORE UPDATE ON public.review_runs
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_review_provenance();
CREATE TRIGGER review_component_calls_immutable BEFORE UPDATE ON public.review_component_calls
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_review_provenance();
CREATE TRIGGER review_report_provenance_immutable BEFORE UPDATE ON public.review_report_provenance
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_review_provenance();
REVOKE ALL ON FUNCTION safenest_private.guard_review_provenance() FROM PUBLIC,anon,authenticated,service_role;

-- A final claim can crash BEFORE activation. Legacy claim exhaustion then returns
-- NULL, with no execution for release/recovery to acknowledge. Close only the ledger
-- under that same lifecycle transaction; do not change scheduling or retry policy.
CREATE FUNCTION safenest_private.close_expired_review_run() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$ BEGIN
    UPDATE public.review_component_calls c SET outcome='unknown',ended_at=clock_timestamp()
        FROM public.review_runs r WHERE c.run_id=r.id AND r.job_id=NEW.id AND c.outcome='started';
    UPDATE public.review_runs SET outcome='unknown',ended_at=clock_timestamp()
        WHERE job_id=NEW.id AND outcome='running';
    RETURN NEW;
END $$;
CREATE TRIGGER review_jobs_close_expired_run AFTER UPDATE OF status ON public.review_jobs
    FOR EACH ROW WHEN (NEW.status='failed' AND OLD.status='running' AND OLD.lease_expires_at<=clock_timestamp())
    EXECUTE FUNCTION safenest_private.close_expired_review_run();
REVOKE ALL ON FUNCTION safenest_private.close_expired_review_run() FROM PUBLIC,anon,authenticated,service_role;

-- Canonical JSON for the already-validated report (strings/integers/arrays/objects).
-- This digest binds the validation receipt to the exact persisted payload, not raw prompts.
CREATE FUNCTION safenest_private.canonical_review_json(value jsonb) RETURNS text
LANGUAGE plpgsql IMMUTABLE STRICT SET search_path='' AS $$ DECLARE result text; BEGIN
    IF jsonb_typeof(value)='object' THEN
        SELECT '{'||coalesce(string_agg(to_jsonb(e.key)::text||':'||safenest_private.canonical_review_json(e.value),',' ORDER BY e.key COLLATE "C"),'')||'}'
            INTO result FROM jsonb_each(value) e;
    ELSIF jsonb_typeof(value)='array' THEN
        SELECT '['||coalesce(string_agg(safenest_private.canonical_review_json(e.value),',' ORDER BY e.ordinality),'')||']'
            INTO result FROM jsonb_array_elements(value) WITH ORDINALITY e(value,ordinality);
    ELSE result:=value::text; END IF;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION safenest_private.canonical_review_json(jsonb) FROM PUBLIC,anon,authenticated,service_role;

-- Preserve old implementations privately, inaccessible even to the service-role RPC caller.
ALTER FUNCTION public.claim_review_job_v2(uuid,integer) RENAME TO claim_review_job_v2_pre_0014;
ALTER FUNCTION public.claim_review_job_v2_pre_0014(uuid,integer) SET SCHEMA safenest_private;
ALTER FUNCTION public.activate_review_execution(uuid,uuid,uuid,uuid) RENAME TO activate_review_execution_pre_0014;
ALTER FUNCTION public.activate_review_execution_pre_0014(uuid,uuid,uuid,uuid) SET SCHEMA safenest_private;
ALTER FUNCTION public.finish_review_job(uuid,uuid,text,text,jsonb) RENAME TO finish_review_job_pre_0014;
ALTER FUNCTION public.finish_review_job_pre_0014(uuid,uuid,text,text,jsonb) SET SCHEMA safenest_private;
ALTER FUNCTION public.retry_review_job(uuid,uuid,text,integer) RENAME TO retry_review_job_pre_0014;
ALTER FUNCTION public.retry_review_job_pre_0014(uuid,uuid,text,integer) SET SCHEMA safenest_private;
ALTER FUNCTION public.release_review_execution(uuid,uuid,uuid,uuid,uuid) RENAME TO release_review_execution_pre_0014;
ALTER FUNCTION public.release_review_execution_pre_0014(uuid,uuid,uuid,uuid,uuid) SET SCHEMA safenest_private;
ALTER FUNCTION public.request_contract_deletion(uuid,uuid) RENAME TO request_contract_deletion_pre_0014;
ALTER FUNCTION public.request_contract_deletion_pre_0014(uuid,uuid) SET SCHEMA safenest_private;
ALTER FUNCTION public.finish_contract_deletion(uuid,uuid,boolean) RENAME TO finish_contract_deletion_pre_0014;
ALTER FUNCTION public.finish_contract_deletion_pre_0014(uuid,uuid,boolean) SET SCHEMA safenest_private;

CREATE FUNCTION public.claim_review_job_v2(p_worker_id uuid,p_lease_seconds integer) RETURNS jsonb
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
CREATE FUNCTION public.activate_review_execution(p_execution_id uuid,p_job_id uuid,p_lease_token uuid,p_host_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$ BEGIN
    IF NOT safenest_private.activate_review_execution_pre_0014(p_execution_id,p_job_id,p_lease_token,p_host_id) THEN RETURN false; END IF;
    UPDATE public.review_runs r SET execution_id=p_execution_id FROM public.review_jobs j
        WHERE r.job_id=j.id AND j.id=p_job_id AND r.job_attempt=j.attempt_count AND r.outcome='running';
    IF NOT FOUND THEN RAISE EXCEPTION 'Run missing for execution' USING ERRCODE='55000'; END IF;
    RETURN true;
END $$;

CREATE FUNCTION public.record_review_component_event(p_job_id uuid,p_lease_token uuid,p_event jsonb) RETURNS boolean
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
                'corpus_version','preprocessing_version','segmenter_id','segmenter_version','dimension','embedding_model','embedding_revision']) THEN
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
        IF m->>'corpus_version' IS NOT NULL AND m->>'corpus_version'<>r.corpus_version THEN
            RAISE EXCEPTION 'Wrong corpus' USING ERRCODE='23514'; END IF;
        IF m->>'stage'='embedding' AND (m->>'dimension' IS DISTINCT FROM '768'
            OR m->>'requested_model' IS DISTINCT FROM 'bkai-foundation-models/vietnamese-bi-encoder'
            OR coalesce(m->>'requested_revision','') !~ '^[0-9a-f]{40}$'
            OR m->>'preprocessing_version' IS NULL OR m->>'segmenter_id' IS NULL
            OR m->>'segmenter_version' IS NULL OR m->>'corpus_version' IS NULL) THEN
            RAISE EXCEPTION 'Incomplete embedding identity' USING ERRCODE='22023'; END IF;
        IF m->>'embedding_model' IS NOT NULL AND (m->>'stage'<>'retrieval'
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

CREATE FUNCTION public.finish_review_job(p_job_id uuid,p_lease_token uuid,p_status text,p_error_code text,p_report jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; j public.review_jobs; r public.review_runs; v public.review_component_calls;
    candidate public.review_component_calls; accepted boolean;
BEGIN
    SELECT cr.contract_id INTO target FROM public.review_jobs x JOIN public.contract_reviews cr ON cr.id=x.review_id WHERE x.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='active' AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM public.contract_reviews WHERE id=(SELECT review_id FROM public.review_jobs WHERE id=p_job_id) FOR UPDATE;
    SELECT * INTO j FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    SELECT run.* INTO r FROM public.review_runs run JOIN public.review_executions e ON e.id=run.execution_id
        WHERE run.job_id=j.id AND run.job_attempt=j.attempt_count AND e.lease_token=p_lease_token;
    IF r.id IS NULL THEN RETURN false; END IF;
    IF r.outcome<>'running' THEN
        -- Lost finish ACK: exact replay only; never publish a different report or revive deletion.
        RETURN EXISTS(SELECT 1 FROM public.contract_reviews cr WHERE cr.id=r.review_id AND cr.status=p_status
            AND cr.error_code IS NOT DISTINCT FROM p_error_code AND cr.result_json IS NOT DISTINCT FROM p_report
            AND r.outcome IN ('succeeded','failed'));
    END IF;
    IF NOT public.review_execution_is_current(r.execution_id,p_lease_token) THEN RETURN false; END IF;
    IF p_report IS NOT NULL THEN
        SELECT * INTO v FROM public.review_component_calls WHERE run_id=r.id AND stage='backend_validation'
            AND outcome='succeeded' ORDER BY call_seq DESC LIMIT 1;
        SELECT * INTO candidate FROM public.review_component_calls WHERE id=v.candidate_call_id AND run_id=r.id
            AND stage IN ('llm_generation','mock') AND outcome='succeeded' AND generation_index=v.generation_index;
        IF candidate.id IS NULL OR p_report->>'corpus_version' IS DISTINCT FROM r.corpus_version THEN
            RAISE EXCEPTION 'Accepted report requires trusted candidate provenance' USING ERRCODE='23514'; END IF;
        IF v.finish_payload->>'artifact_digest' IS DISTINCT FROM encode(sha256(convert_to(safenest_private.canonical_review_json(p_report),'UTF8')),'hex') THEN
            RAISE EXCEPTION 'Report differs from validated artifact' USING ERRCODE='23514'; END IF;
        IF EXISTS(SELECT 1 FROM public.review_component_calls WHERE run_id=r.id AND outcome='started') THEN
            RAISE EXCEPTION 'Unfinished component calls' USING ERRCODE='23514'; END IF;
    END IF;
    accepted:=safenest_private.finish_review_job_pre_0014(p_job_id,p_lease_token,p_status,p_error_code,p_report);
    IF NOT accepted THEN RETURN false; END IF;
    IF p_report IS NOT NULL THEN
        INSERT INTO public.review_report_provenance(review_id,run_id,accepted_generation_index,candidate_call_id,validation_call_id)
            VALUES(r.review_id,r.id,v.generation_index,candidate.id,v.id);
    END IF;
    UPDATE public.review_component_calls SET outcome='unknown',ended_at=clock_timestamp() WHERE run_id=r.id AND outcome='started';
    UPDATE public.review_runs SET outcome=CASE WHEN p_status='failed' THEN 'failed' ELSE 'succeeded' END,
        ended_at=clock_timestamp() WHERE id=r.id;
    RETURN true;
END $$;
CREATE FUNCTION public.retry_review_job(p_job_id uuid,p_lease_token uuid,p_error_code text,p_delay_seconds integer) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; selected_run_id uuid; accepted boolean;
BEGIN
    SELECT r.contract_id INTO target FROM public.review_jobs j JOIN public.contract_reviews r ON r.id=j.review_id WHERE j.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=target FOR UPDATE;
    SELECT r.id INTO selected_run_id FROM public.review_runs r JOIN public.review_jobs j ON j.id=r.job_id
        WHERE j.id=p_job_id AND j.lease_token=p_lease_token AND r.job_attempt=j.attempt_count AND r.outcome='running';
    IF selected_run_id IS NULL THEN RETURN false; END IF;
    accepted:=safenest_private.retry_review_job_pre_0014(p_job_id,p_lease_token,p_error_code,p_delay_seconds);
    IF accepted THEN
        UPDATE public.review_component_calls SET outcome='unknown',ended_at=clock_timestamp() WHERE run_id=selected_run_id AND outcome='started';
        UPDATE public.review_runs SET outcome='retry_scheduled',ended_at=clock_timestamp() WHERE id=selected_run_id AND outcome='running';
    END IF;
    RETURN accepted;
END $$;
CREATE FUNCTION public.release_review_execution(p_execution_id uuid,p_lease_token uuid,p_host_id uuid,p_job_id uuid,p_contract_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$ DECLARE accepted boolean; BEGIN
    accepted:=safenest_private.release_review_execution_pre_0014(p_execution_id,p_lease_token,p_host_id,p_job_id,p_contract_id);
    IF accepted THEN
        UPDATE public.review_component_calls c SET outcome='unknown',ended_at=clock_timestamp()
            FROM public.review_runs r WHERE c.run_id=r.id AND r.execution_id=p_execution_id AND c.outcome='started';
        UPDATE public.review_runs SET outcome='unknown',ended_at=clock_timestamp() WHERE execution_id=p_execution_id AND outcome='running';
    END IF;
    RETURN accepted;
END $$;
CREATE FUNCTION public.request_contract_deletion(p_actor_id uuid,p_contract_id uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$ DECLARE result uuid; BEGIN
    result:=safenest_private.request_contract_deletion_pre_0014(p_actor_id,p_contract_id);
    UPDATE public.review_component_calls c SET outcome='unknown',ended_at=clock_timestamp()
        FROM public.review_runs r WHERE c.run_id=r.id AND r.contract_id=p_contract_id AND c.outcome='started';
    UPDATE public.review_runs SET outcome='cancelled',ended_at=clock_timestamp() WHERE contract_id=p_contract_id AND outcome='running';
    RETURN result;
END $$;
CREATE FUNCTION public.finish_contract_deletion(p_deletion_id uuid,p_lease_token uuid,p_success boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE d public.data_deletion_requests; target uuid; accepted boolean;
BEGIN
    SELECT resource_id INTO target FROM public.data_deletion_requests WHERE id=p_deletion_id;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='deleting' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT * INTO d FROM public.data_deletion_requests WHERE id=p_deletion_id FOR UPDATE;
    IF d.status<>'processing' OR d.lease_token IS DISTINCT FROM p_lease_token OR d.lease_expires_at<=clock_timestamp()
        OR EXISTS(SELECT 1 FROM public.review_executions WHERE contract_id=target AND released_at IS NULL) THEN RETURN false; END IF;
    IF p_success THEN
        DELETE FROM public.review_report_provenance WHERE review_id IN (SELECT review_id FROM public.review_runs WHERE contract_id=target);
        -- Self FKs are checked at statement end: all source/reuse/candidate rows disappear together.
        DELETE FROM public.review_component_calls WHERE run_id IN (SELECT id FROM public.review_runs WHERE contract_id=target);
        DELETE FROM public.review_runs WHERE contract_id=target;
    END IF;
    accepted:=safenest_private.finish_contract_deletion_pre_0014(p_deletion_id,p_lease_token,p_success);
    IF NOT accepted THEN RAISE EXCEPTION 'Deletion acknowledgement expired' USING ERRCODE='40001'; END IF;
    RETURN true;
END $$;
DO $$ DECLARE signature text; BEGIN
    FOREACH signature IN ARRAY ARRAY['claim_review_job_v2(uuid,integer)','activate_review_execution(uuid,uuid,uuid,uuid)',
        'finish_review_job(uuid,uuid,text,text,jsonb)','retry_review_job(uuid,uuid,text,integer)',
        'release_review_execution(uuid,uuid,uuid,uuid,uuid)','request_contract_deletion(uuid,uuid)',
        'finish_contract_deletion(uuid,uuid,boolean)'] LOOP
        EXECUTE 'REVOKE ALL ON FUNCTION public.'||signature||' FROM PUBLIC,anon,authenticated,service_role';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.'||signature||' TO service_role';
        EXECUTE 'REVOKE ALL ON FUNCTION safenest_private.'||replace(signature,'(', '_pre_0014(')||' FROM PUBLIC,anon,authenticated,service_role';
    END LOOP;
END $$;
REVOKE ALL ON FUNCTION public.record_review_component_event(uuid,uuid,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.record_review_component_event(uuid,uuid,jsonb) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
