-- LOCAL PROTOTYPE ONLY, not migration 0015/0016. Never loaded by app startup.
-- Requires approved 0001-0014 AND the separate vector draft, not promoted here.
-- Policy interpreter deliberately accepts SYNTHETIC reviewed allowlists only.
-- Real applicability/publication policy and worker rollout remain BLOCKED.
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[a-z0-9_]+$'
        OR current_user<>session_user OR to_regclass('public.legal_documents') IS NULL
        OR to_regclass('public.review_report_provenance') IS NULL THEN
        RAISE EXCEPTION 'Owned disposable database, 0014 and vector draft required' USING ERRCODE='55000';
    END IF;
    LOCK TABLE public.review_jobs IN ACCESS EXCLUSIVE MODE;
    IF EXISTS(SELECT 1 FROM public.review_jobs WHERE status='running')
        OR EXISTS(SELECT 1 FROM public.review_executions WHERE released_at IS NULL) THEN
        RAISE EXCEPTION 'Drain workers and execution barriers before prototype installation' USING ERRCODE='55000';
    END IF;
END $$;

CREATE TABLE safenest_private.citation_protocol (
    singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
    enforced boolean NOT NULL DEFAULT false
);
INSERT INTO safenest_private.citation_protocol DEFAULT VALUES;
CREATE TABLE safenest_private.legal_policy_releases (
    id uuid PRIMARY KEY,
    corpus_version text NOT NULL CHECK(corpus_version ~ '^[A-Za-z0-9][A-Za-z0-9._/+-]{0,199}$'),
    artifact jsonb NOT NULL CHECK(jsonb_typeof(artifact)='object' AND octet_length(artifact::text)<=262144),
    digest text NOT NULL CHECK(digest ~ '^[0-9a-f]{64}$'),
    approved boolean NOT NULL DEFAULT false,
    approval_epoch bigint NOT NULL DEFAULT 1 CHECK(approval_epoch>0),
    UNIQUE(id,corpus_version,digest)
);
CREATE TABLE safenest_private.legal_manifest_releases (
    LIKE safenest_private.legal_policy_releases INCLUDING ALL
);
-- Immutable artifacts, explicit owner-only approval. No service/client curation RPC.
CREATE FUNCTION safenest_private.guard_citation_release() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$ BEGIN
    IF TG_OP='INSERT' THEN
        NEW.digest:=encode(sha256(convert_to(safenest_private.canonical_review_json(NEW.artifact),'UTF8')),'hex');
        NEW.approval_epoch:=1;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW)-ARRAY['approved','approval_epoch','digest']) IS DISTINCT FROM
       (to_jsonb(OLD)-ARRAY['approved','approval_epoch','digest']) THEN
        RAISE EXCEPTION 'Create a new registry release' USING ERRCODE='23514'; END IF;
    NEW.digest:=OLD.digest;
    NEW.approval_epoch:=OLD.approval_epoch+1;
    RETURN NEW;
END $$;
CREATE TRIGGER citation_policy_immutable BEFORE INSERT OR UPDATE ON safenest_private.legal_policy_releases
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_citation_release();
CREATE TRIGGER citation_manifest_immutable BEFORE INSERT OR UPDATE ON safenest_private.legal_manifest_releases
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_citation_release();

-- Sidecar avoids modifying the vector draft's immutable snapshot trigger/schema.
CREATE TABLE safenest_private.legal_source_approvals (
    legal_document_id uuid PRIMARY KEY REFERENCES public.legal_documents(id) ON DELETE CASCADE,
    approval_epoch bigint NOT NULL DEFAULT 1 CHECK(approval_epoch>0)
);
INSERT INTO safenest_private.legal_source_approvals(legal_document_id) SELECT id FROM public.legal_documents;
CREATE FUNCTION safenest_private.bump_legal_source_epoch() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$ BEGIN
    IF TG_OP='INSERT' THEN
        INSERT INTO safenest_private.legal_source_approvals(legal_document_id) VALUES(NEW.id);
    ELSIF (NEW.legal_status,NEW.verified_by,NEW.verified_at) IS DISTINCT FROM
          (OLD.legal_status,OLD.verified_by,OLD.verified_at) THEN
        UPDATE safenest_private.legal_source_approvals SET approval_epoch=approval_epoch+1
            WHERE legal_document_id=NEW.id;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER legal_source_approval_epoch AFTER INSERT OR UPDATE ON public.legal_documents
    FOR EACH ROW EXECUTE FUNCTION safenest_private.bump_legal_source_epoch();

ALTER TABLE public.review_runs ADD CONSTRAINT review_runs_citation_identity
    UNIQUE(id,review_id,contract_id,corpus_version);
ALTER TABLE public.review_report_provenance ADD CONSTRAINT accepted_review_run UNIQUE(review_id,run_id);
ALTER TABLE public.legal_documents ADD CONSTRAINT legal_document_citation_identity UNIQUE(id,corpus_version,source_sha256);
ALTER TABLE public.legal_chunks ADD CONSTRAINT legal_chunk_citation_identity
    UNIQUE(id,legal_document_id,corpus_version,content_sha256);

CREATE TABLE safenest_private.review_citation_contexts (
    run_id uuid PRIMARY KEY,
    review_id uuid NOT NULL,
    contract_id uuid NOT NULL,
    corpus_version text NOT NULL,
    context jsonb NOT NULL CHECK(jsonb_typeof(context)='object' AND octet_length(context::text)<4096),
    manifest_id uuid,
    manifest_digest text,
    policy_id uuid,
    policy_digest text,
    FOREIGN KEY(run_id,review_id,contract_id,corpus_version)
        REFERENCES public.review_runs(id,review_id,contract_id,corpus_version),
    FOREIGN KEY(manifest_id,corpus_version,manifest_digest)
        REFERENCES safenest_private.legal_manifest_releases(id,corpus_version,digest),
    FOREIGN KEY(policy_id,corpus_version,policy_digest)
        REFERENCES safenest_private.legal_policy_releases(id,corpus_version,digest),
    CHECK ((manifest_id IS NULL AND manifest_digest IS NULL AND policy_id IS NULL AND policy_digest IS NULL)
        OR (manifest_id IS NOT NULL AND manifest_digest IS NOT NULL AND policy_id IS NOT NULL AND policy_digest IS NOT NULL))
);
CREATE TABLE safenest_private.review_citation_receipts (
    validation_call_id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES safenest_private.review_citation_contexts(run_id),
    report_digest text NOT NULL CHECK(report_digest ~ '^[0-9a-f]{64}$'),
    evidence_digest text NOT NULL CHECK(evidence_digest ~ '^[0-9a-f]{64}$'),
    FOREIGN KEY(run_id,validation_call_id) REFERENCES public.review_component_calls(run_id,id)
);
CREATE TABLE public.review_citation_attestations (
    review_id uuid PRIMARY KEY,
    run_id uuid NOT NULL,
    contract_id uuid NOT NULL,
    corpus_version text NOT NULL,
    protocol_version text NOT NULL CHECK(protocol_version='citation-evidence-v1'),
    report_digest text NOT NULL CHECK(report_digest ~ '^[0-9a-f]{64}$'),
    evidence_digest text NOT NULL CHECK(evidence_digest ~ '^[0-9a-f]{64}$'),
    bundle jsonb NOT NULL CHECK(jsonb_typeof(bundle)='object' AND octet_length(bundle::text)<=300000),
    resolution_state text NOT NULL CHECK(resolution_state IN ('verified','abstained','not_configured')),
    checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY(run_id) REFERENCES safenest_private.review_citation_contexts(run_id),
    FOREIGN KEY(review_id,run_id) REFERENCES public.review_report_provenance(review_id,run_id),
    FOREIGN KEY(run_id,review_id,contract_id,corpus_version)
        REFERENCES public.review_runs(id,review_id,contract_id,corpus_version),
    UNIQUE(review_id,corpus_version)
);
CREATE TABLE public.review_citation_evidence (
    review_id uuid NOT NULL,
    finding_ordinal integer NOT NULL CHECK(finding_ordinal BETWEEN 1 AND 30),
    reference_ordinal integer NOT NULL CHECK(reference_ordinal BETWEEN 1 AND 5),
    legal_document_id uuid NOT NULL,
    corpus_version text NOT NULL,
    source_sha256 text NOT NULL,
    article_number text NOT NULL CHECK(length(article_number) BETWEEN 1 AND 100),
    clause_number text CHECK(length(clause_number) BETWEEN 1 AND 100),
    approval_epoch bigint NOT NULL CHECK(approval_epoch>0),
    PRIMARY KEY(review_id,finding_ordinal,reference_ordinal),
    UNIQUE NULLS NOT DISTINCT(review_id,finding_ordinal,legal_document_id,article_number,clause_number),
    FOREIGN KEY(review_id,corpus_version) REFERENCES public.review_citation_attestations(review_id,corpus_version),
    FOREIGN KEY(legal_document_id,corpus_version,source_sha256)
        REFERENCES public.legal_documents(id,corpus_version,source_sha256),
    UNIQUE(review_id,finding_ordinal,reference_ordinal,legal_document_id,corpus_version)
);
CREATE TABLE public.review_citation_evidence_chunks (
    review_id uuid NOT NULL,
    finding_ordinal integer NOT NULL,
    reference_ordinal integer NOT NULL,
    chunk_ordinal integer NOT NULL CHECK(chunk_ordinal BETWEEN 1 AND 100),
    legal_document_id uuid NOT NULL,
    corpus_version text NOT NULL,
    legal_chunk_id uuid NOT NULL,
    content_sha256 text NOT NULL,
    PRIMARY KEY(review_id,finding_ordinal,reference_ordinal,chunk_ordinal),
    UNIQUE(review_id,finding_ordinal,reference_ordinal,legal_chunk_id),
    FOREIGN KEY(review_id,finding_ordinal,reference_ordinal,legal_document_id,corpus_version)
        REFERENCES public.review_citation_evidence(review_id,finding_ordinal,reference_ordinal,legal_document_id,corpus_version),
    FOREIGN KEY(legal_chunk_id,legal_document_id,corpus_version,content_sha256)
        REFERENCES public.legal_chunks(id,legal_document_id,corpus_version,content_sha256)
);
CREATE INDEX citation_attestations_contract ON public.review_citation_attestations(contract_id,run_id);
CREATE INDEX citation_evidence_source ON public.review_citation_evidence(legal_document_id,corpus_version);
CREATE INDEX citation_chunks_source ON public.review_citation_evidence_chunks(legal_chunk_id);
CREATE FUNCTION safenest_private.citation_immutable() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$ BEGIN
    RAISE EXCEPTION 'Accepted citation metadata is immutable' USING ERRCODE='23514';
END $$;
DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['public.review_citation_attestations','public.review_citation_evidence',
        'public.review_citation_evidence_chunks','safenest_private.review_citation_contexts',
        'safenest_private.review_citation_receipts'] LOOP
        EXECUTE format('CREATE TRIGGER citation_immutable BEFORE UPDATE ON %s FOR EACH ROW EXECUTE FUNCTION safenest_private.citation_immutable()',t);
    END LOOP;
END $$;

CREATE FUNCTION safenest_private.citation_keys(value jsonb, keys text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path='' AS $$
    SELECT jsonb_typeof(value)='object' AND value ?& keys AND NOT EXISTS
        (SELECT 1 FROM jsonb_object_keys(value) k WHERE k<>ALL(keys));
$$;
CREATE FUNCTION safenest_private.citation_digest(value jsonb) RETURNS text
LANGUAGE sql STABLE SET search_path='' AS $$
    SELECT encode(sha256(convert_to(safenest_private.canonical_review_json(value),'UTF8')),'hex');
$$;

-- Per-run protocol opt-in is atomic with claim; no public/LLM supplied context JSON.
ALTER FUNCTION public.claim_review_job_v2(uuid,integer) RENAME TO claim_review_job_phase2a_legacy;
ALTER FUNCTION public.claim_review_job_phase2a_legacy(uuid,integer) SET SCHEMA safenest_private;
CREATE FUNCTION public.claim_review_job_v2(p_worker_id uuid,p_lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$ BEGIN
    IF (SELECT enforced FROM safenest_private.citation_protocol) THEN
        RAISE EXCEPTION 'Citation protocol requires v3 claim' USING ERRCODE='55000'; END IF;
    RETURN safenest_private.claim_review_job_phase2a_legacy(p_worker_id,p_lease_seconds);
END $$;
CREATE FUNCTION public.claim_review_job_v3(p_worker_id uuid,p_lease_seconds integer,p_policy_id uuid,p_manifest_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE task jsonb; ctx jsonb; pol safenest_private.legal_policy_releases; man safenest_private.legal_manifest_releases;
BEGIN
    task:=safenest_private.claim_review_job_phase2a_legacy(p_worker_id,p_lease_seconds);
    IF task IS NULL THEN RETURN NULL; END IF;
    ctx:=jsonb_build_object('protocol_version','citation-evidence-v1','corpus_version',task->>'corpus_version',
        'policy_id',NULL,'policy_epoch',NULL,'policy_digest',NULL,'manifest_id',NULL,'manifest_epoch',NULL,'manifest_digest',NULL);
    IF p_policy_id IS NOT NULL OR p_manifest_id IS NOT NULL THEN
        -- Contract/review/job/run locks already held by claim; registry order is fixed.
        SELECT * INTO pol FROM safenest_private.legal_policy_releases WHERE id=p_policy_id FOR SHARE;
        SELECT * INTO man FROM safenest_private.legal_manifest_releases WHERE id=p_manifest_id FOR SHARE;
        IF pol.id IS NULL OR man.id IS NULL OR NOT pol.approved OR NOT man.approved
            OR pol.corpus_version IS DISTINCT FROM task->>'corpus_version'
            OR man.corpus_version IS DISTINCT FROM pol.corpus_version
            OR pol.artifact IS DISTINCT FROM jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',man.digest) THEN
            RAISE EXCEPTION 'Approved supported registry releases required' USING ERRCODE='55000'; END IF;
        ctx:=ctx||jsonb_build_object('policy_id',pol.id,'policy_epoch',pol.approval_epoch,'policy_digest',pol.digest,
            'manifest_id',man.id,'manifest_epoch',man.approval_epoch,'manifest_digest',man.digest);
    END IF;
    INSERT INTO safenest_private.review_citation_contexts
        (run_id,review_id,contract_id,corpus_version,context,manifest_id,manifest_digest,policy_id,policy_digest)
        VALUES((task->>'run_id')::uuid,(task->>'review_id')::uuid,(task->>'contract_id')::uuid,
            task->>'corpus_version',ctx,man.id,man.digest,pol.id,pol.digest);
    RETURN task||jsonb_build_object('citation_context',ctx);
END $$;

-- Extra parent-owned ACK binds BOTH digests to the existing validation call.
-- Existing event/IPC schemas remain unchanged in Phase 2A.
CREATE FUNCTION public.record_citation_validation(p_job_id uuid,p_lease_token uuid,p_validation_call_id uuid,
    p_report_digest text,p_evidence_digest text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; r public.review_runs; v public.review_component_calls; prior safenest_private.review_citation_receipts;
BEGIN
    SELECT contract_id INTO target FROM public.review_runs WHERE job_id=p_job_id ORDER BY job_attempt DESC LIMIT 1;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='active' AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM public.contract_reviews WHERE id=(SELECT review_id FROM public.review_jobs WHERE id=p_job_id) FOR UPDATE;
    PERFORM 1 FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    SELECT run.* INTO r FROM public.review_runs run JOIN public.review_jobs j ON run.job_id=j.id
        AND run.job_attempt=j.attempt_count WHERE j.id=p_job_id FOR UPDATE OF run;
    IF r.id IS NULL OR NOT public.review_execution_is_current(r.execution_id,p_lease_token) THEN RETURN false; END IF;
    SELECT * INTO v FROM public.review_component_calls WHERE id=p_validation_call_id AND run_id=r.id
        AND stage='backend_validation' AND outcome='succeeded';
    IF v.id IS NULL OR v.finish_payload->>'artifact_digest' IS DISTINCT FROM p_report_digest
        OR p_report_digest IS NULL OR p_evidence_digest IS NULL THEN
        RAISE EXCEPTION 'Trusted validation receipt required' USING ERRCODE='23514'; END IF;
    SELECT * INTO prior FROM safenest_private.review_citation_receipts WHERE validation_call_id=v.id;
    IF FOUND THEN
        IF (prior.run_id,prior.report_digest,prior.evidence_digest) IS DISTINCT FROM (r.id,p_report_digest,p_evidence_digest) THEN
            RAISE EXCEPTION 'Conflicting citation validation ACK' USING ERRCODE='23514'; END IF;
        RETURN true;
    END IF;
    INSERT INTO safenest_private.review_citation_receipts VALUES(v.id,r.id,p_report_digest,p_evidence_digest);
    RETURN true;
END $$;

ALTER FUNCTION public.finish_review_job(uuid,uuid,text,text,jsonb) RENAME TO finish_review_job_phase2a_legacy;
ALTER FUNCTION public.finish_review_job_phase2a_legacy(uuid,uuid,text,text,jsonb) SET SCHEMA safenest_private;
CREATE FUNCTION public.finish_review_job(p_job_id uuid,p_lease_token uuid,p_status text,p_error_code text,p_report jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$ BEGIN
    IF p_report IS NOT NULL AND ((SELECT enforced FROM safenest_private.citation_protocol) OR EXISTS(
        SELECT 1 FROM safenest_private.review_citation_contexts c JOIN public.review_runs r ON r.id=c.run_id
        JOIN public.review_jobs j ON j.id=r.job_id AND j.attempt_count=r.job_attempt WHERE j.id=p_job_id)) THEN
        RAISE EXCEPTION 'Citation protocol requires v3 finalization' USING ERRCODE='23514'; END IF;
    RETURN safenest_private.finish_review_job_phase2a_legacy(p_job_id,p_lease_token,p_status,p_error_code,p_report);
END $$;

CREATE FUNCTION public.finish_review_job_v3(p_job_id uuid,p_lease_token uuid,p_status text,p_error_code text,
    p_report jsonb,p_bundle jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; j public.review_jobs; r public.review_runs; ctx safenest_private.review_citation_contexts;
    pol safenest_private.legal_policy_releases; man safenest_private.legal_manifest_releases;
    v public.review_component_calls; receipt safenest_private.review_citation_receipts;
    att public.review_citation_attestations; d public.legal_documents; ch public.legal_chunks;
    f jsonb; rf jsonb; ev jsonb; part jsonb; manifest_entry jsonb; pipeline jsonb;
    fi integer; ri integer; ci integer; source_id uuid; digest text; rdigest text; epoch bigint;
BEGIN
    SELECT cr.contract_id INTO target FROM public.review_jobs x JOIN public.contract_reviews cr ON cr.id=x.review_id WHERE x.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='active' AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN jsonb_build_object('outcome','deleted'); END IF;
    PERFORM 1 FROM public.contract_reviews WHERE id=(SELECT review_id FROM public.review_jobs WHERE id=p_job_id) FOR UPDATE;
    SELECT * INTO j FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    SELECT run.* INTO r FROM public.review_runs run JOIN public.review_executions e ON e.id=run.execution_id
        WHERE run.job_id=j.id AND run.job_attempt=j.attempt_count AND e.lease_token=p_lease_token FOR UPDATE OF run;
    SELECT * INTO ctx FROM safenest_private.review_citation_contexts WHERE run_id=r.id;
    IF r.id IS NULL OR ctx.run_id IS NULL THEN RETURN jsonb_build_object('outcome','stale'); END IF;
    IF p_report IS NULL THEN
        IF p_bundle IS NOT NULL THEN RAISE EXCEPTION 'No evidence for null report' USING ERRCODE='22023'; END IF;
        IF safenest_private.finish_review_job_phase2a_legacy(p_job_id,p_lease_token,p_status,p_error_code,NULL) THEN
            RETURN jsonb_build_object('outcome','accepted'); END IF;
        RETURN jsonb_build_object('outcome','stale');
    END IF;
    IF NOT coalesce(safenest_private.citation_keys(p_bundle,ARRAY['protocol_version','review_id','run_id','contract_id',
        'corpus_version','report_digest','context','findings']),false)
        OR octet_length(safenest_private.canonical_review_json(p_bundle))>262144
        OR p_bundle->>'protocol_version' IS DISTINCT FROM 'citation-evidence-v1'
        OR p_bundle->>'review_id' IS DISTINCT FROM r.review_id::text OR p_bundle->>'run_id' IS DISTINCT FROM r.id::text
        OR p_bundle->>'contract_id' IS DISTINCT FROM r.contract_id::text
        OR p_bundle->>'corpus_version' IS DISTINCT FROM r.corpus_version OR p_bundle->'context' IS DISTINCT FROM ctx.context
        OR jsonb_typeof(p_bundle->'findings') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Invalid citation bundle identity' USING ERRCODE='23514'; END IF;
    digest:=safenest_private.citation_digest(p_bundle); rdigest:=safenest_private.citation_digest(p_report);
    IF p_bundle->>'report_digest' IS DISTINCT FROM rdigest THEN
        RAISE EXCEPTION 'Report binding mismatch' USING ERRCODE='23514'; END IF;
    SELECT * INTO att FROM public.review_citation_attestations WHERE review_id=r.review_id;
    IF r.outcome<>'running' THEN
        IF r.outcome NOT IN ('succeeded','failed') THEN RETURN jsonb_build_object('outcome','stale'); END IF;
        IF att.run_id=r.id AND att.bundle=p_bundle AND att.evidence_digest=digest AND att.report_digest=rdigest
            AND EXISTS(SELECT 1 FROM public.contract_reviews cr WHERE cr.id=r.review_id AND cr.result_json=p_report
                AND cr.status=p_status AND cr.error_code IS NOT DISTINCT FROM p_error_code) THEN
            RETURN jsonb_build_object('outcome','replayed'); END IF;
        RETURN jsonb_build_object('outcome','conflict');
    END IF;
    IF NOT public.review_execution_is_current(r.execution_id,p_lease_token) THEN RETURN jsonb_build_object('outcome','stale'); END IF;
    SELECT * INTO v FROM public.review_component_calls WHERE run_id=r.id AND stage='backend_validation'
        AND outcome='succeeded' ORDER BY call_seq DESC LIMIT 1;
    SELECT * INTO receipt FROM safenest_private.review_citation_receipts WHERE validation_call_id=v.id;
    IF receipt.run_id IS DISTINCT FROM r.id OR receipt.report_digest IS DISTINCT FROM rdigest
        OR receipt.evidence_digest IS DISTINCT FROM digest THEN
        RAISE EXCEPTION 'Report/evidence validation ACK required' USING ERRCODE='23514'; END IF;
    IF ctx.policy_id IS NOT NULL AND EXISTS(SELECT 1 FROM public.review_component_calls
        WHERE id=v.candidate_call_id AND run_id=r.id AND stage='mock') THEN
        RAISE EXCEPTION 'MOCK cannot assert legal source verification' USING ERRCODE='23514'; END IF;
    IF jsonb_typeof(p_report->'findings') IS DISTINCT FROM 'array'
        OR jsonb_array_length(p_report->'findings')<>jsonb_array_length(p_bundle->'findings')
        OR jsonb_array_length(p_bundle->'findings')>30 THEN
        RAISE EXCEPTION 'Finding evidence bijection required' USING ERRCODE='23514'; END IF;
    IF ctx.policy_id IS NOT NULL THEN
        SELECT * INTO pol FROM safenest_private.legal_policy_releases WHERE id=ctx.policy_id FOR SHARE;
        SELECT * INTO man FROM safenest_private.legal_manifest_releases WHERE id=ctx.manifest_id FOR SHARE;
        IF NOT pol.approved OR NOT man.approved OR pol.approval_epoch IS DISTINCT FROM (ctx.context->>'policy_epoch')::bigint
            OR man.approval_epoch IS DISTINCT FROM (ctx.context->>'manifest_epoch')::bigint
            OR pol.digest IS DISTINCT FROM ctx.policy_digest OR man.digest IS DISTINCT FROM ctx.manifest_digest THEN
            RETURN jsonb_build_object('outcome','source_changed'); END IF;
        IF pol.artifact IS DISTINCT FROM jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',man.digest)
            OR NOT coalesce(safenest_private.citation_keys(man.artifact,ARRAY['corpus_version','pipeline','citations']),false)
            OR man.artifact->>'corpus_version' IS DISTINCT FROM r.corpus_version
            OR jsonb_typeof(man.artifact->'citations') IS DISTINCT FROM 'array' THEN
            RAISE EXCEPTION 'Unsupported registry artifact' USING ERRCODE='55000'; END IF;
        pipeline:=man.artifact->'pipeline';
        IF NOT coalesce(safenest_private.citation_keys(pipeline,ARRAY['embedding_model','model_revision','preprocessing_version','segmenter_id','segmenter_version','dimension']),false)
            OR pipeline->>'embedding_model' IS DISTINCT FROM 'bkai-foundation-models/vietnamese-bi-encoder'
            OR pipeline->>'dimension' IS DISTINCT FROM '768' OR pipeline->>'model_revision' !~ '^[0-9a-f]{40}$' THEN
            RAISE EXCEPTION 'Unsupported pinned embedding pipeline' USING ERRCODE='55000'; END IF;
    END IF;
    -- Lock ALL referenced documents in UUID order, including implicit epoch/FK locks.
    -- Snapshot/embedding child DML already locks this parent FOR UPDATE in vector draft.
    FOR source_id IN SELECT DISTINCT (refs.value->>'legal_document_id')::uuid FROM jsonb_array_elements(p_bundle->'findings') findings(value),
        LATERAL jsonb_array_elements(findings.value->'references') refs(value) ORDER BY 1 LOOP
        SELECT * INTO d FROM public.legal_documents WHERE id=source_id FOR SHARE;
        IF d.id IS NULL OR d.legal_status<>'verified_active' THEN RETURN jsonb_build_object('outcome','source_changed'); END IF;
        PERFORM 1 FROM safenest_private.legal_source_approvals WHERE legal_document_id=source_id FOR SHARE;
    END LOOP;
    fi:=0;
    FOR f IN SELECT value FROM jsonb_array_elements(p_bundle->'findings') LOOP
        fi:=fi+1; rf:=p_report->'findings'->(fi-1);
        IF NOT coalesce(safenest_private.citation_keys(f,ARRAY['finding_ordinal','finding_id','outcome','references']),false)
            OR f->'finding_ordinal' IS DISTINCT FROM to_jsonb(fi) OR f->>'finding_id' IS DISTINCT FROM 'finding-'||fi::text
            OR rf->>'finding_id' IS DISTINCT FROM f->>'finding_id' OR jsonb_typeof(f->'references') IS DISTINCT FROM 'array'
            OR jsonb_typeof(rf->'legal_references') IS DISTINCT FROM 'array'
            OR jsonb_array_length(f->'references')<>jsonb_array_length(rf->'legal_references')
            OR jsonb_array_length(f->'references')>5 THEN RAISE EXCEPTION 'Invalid finding evidence' USING ERRCODE='23514'; END IF;
        IF (jsonb_array_length(f->'references')>0 AND f->>'outcome' IS DISTINCT FROM 'verified')
            OR (jsonb_array_length(f->'references')=0 AND f->>'outcome' IS DISTINCT FROM
                CASE WHEN ctx.policy_id IS NULL THEN 'not_configured' ELSE 'abstained' END)
            OR (ctx.policy_id IS NULL AND jsonb_array_length(f->'references')>0) THEN
            RAISE EXCEPTION 'Evidence outcome overclaims verification' USING ERRCODE='23514'; END IF;
        ri:=0;
        FOR ev IN SELECT value FROM jsonb_array_elements(f->'references') LOOP
            ri:=ri+1;
            IF NOT coalesce(safenest_private.citation_keys(ev,ARRAY['reference_ordinal','legal_document_id','source_sha256','approval_epoch','article_number','clause_number','chunks']),false)
                OR ev->'reference_ordinal' IS DISTINCT FROM to_jsonb(ri) OR jsonb_typeof(ev->'chunks') IS DISTINCT FROM 'array'
                OR jsonb_array_length(ev->'chunks') NOT BETWEEN 1 AND 100 THEN
                RAISE EXCEPTION 'Invalid reference evidence' USING ERRCODE='23514'; END IF;
            SELECT value INTO manifest_entry FROM jsonb_array_elements(man.artifact->'citations')
                WHERE value->'reference'=rf->'legal_references'->(ri-1) AND value-ARRAY['reference','context_complete']=ev-'reference_ordinal'
                AND value->'context_complete'='true'::jsonb;
            IF manifest_entry IS NULL OR (SELECT count(*) FROM jsonb_array_elements(man.artifact->'citations')
                WHERE value->'reference'=rf->'legal_references'->(ri-1) AND value-ARRAY['reference','context_complete']=ev-'reference_ordinal'
                AND value->'context_complete'='true'::jsonb)<>1 THEN
                RAISE EXCEPTION 'Reference not exactly reviewed by manifest' USING ERRCODE='23514'; END IF;
            SELECT * INTO d FROM public.legal_documents WHERE id=(ev->>'legal_document_id')::uuid;
            SELECT approval_epoch INTO epoch FROM safenest_private.legal_source_approvals WHERE legal_document_id=d.id;
            IF epoch IS DISTINCT FROM (ev->>'approval_epoch')::bigint OR d.corpus_version IS DISTINCT FROM r.corpus_version
                OR d.source_sha256 IS DISTINCT FROM ev->>'source_sha256' THEN RETURN jsonb_build_object('outcome','source_changed'); END IF;
            IF rf->'legal_references'->(ri-1) IS DISTINCT FROM jsonb_build_object('legal_document_id',d.id,
                'document_number',d.document_number,'source_url',d.official_source_url,'article_number',ev->>'article_number',
                'clause_number',ev->'clause_number','corpus_version',d.corpus_version) THEN
                RAISE EXCEPTION 'Report citation metadata mismatch' USING ERRCODE='23514'; END IF;
            IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(ev->'chunks') parts(value) WHERE
                parts.value->>'article_number'=ev->>'article_number' AND parts.value->'clause_number'=ev->'clause_number') THEN
                RAISE EXCEPTION 'Primary anchor missing' USING ERRCODE='23514'; END IF;
            FOR part IN SELECT value FROM jsonb_array_elements(ev->'chunks') LOOP
                IF NOT coalesce(safenest_private.citation_keys(part,ARRAY['legal_chunk_id','chunk_index','content_sha256','article_number','clause_number']),false) THEN
                    RAISE EXCEPTION 'Invalid chunk fields' USING ERRCODE='23514'; END IF;
                SELECT * INTO ch FROM public.legal_chunks WHERE id=(part->>'legal_chunk_id')::uuid;
                IF ch.legal_document_id IS DISTINCT FROM d.id OR ch.corpus_version IS DISTINCT FROM r.corpus_version
                    OR ch.content_sha256 IS DISTINCT FROM part->>'content_sha256' OR to_jsonb(ch.chunk_index) IS DISTINCT FROM part->'chunk_index'
                    OR ch.article_number IS DISTINCT FROM part->>'article_number' OR to_jsonb(ch.clause_number) IS DISTINCT FROM nullif(part->'clause_number','null'::jsonb)
                    OR NOT EXISTS(SELECT 1 FROM public.legal_chunk_embeddings e WHERE e.legal_chunk_id=ch.id AND e.corpus_version=r.corpus_version
                        AND e.chunk_sha256=ch.content_sha256 AND e.embedding_model=pipeline->>'embedding_model'
                        AND e.model_revision=pipeline->>'model_revision' AND e.preprocessing_version=pipeline->>'preprocessing_version'
                        AND e.segmenter_id=pipeline->>'segmenter_id' AND e.segmenter_version=pipeline->>'segmenter_version') THEN
                    RAISE EXCEPTION 'Chunk or embedding snapshot mismatch' USING ERRCODE='23514'; END IF;
            END LOOP;
        END LOOP;
    END LOOP;
    -- Fresh wall-clock check AFTER all waits. No external work is done in this RPC.
    IF NOT public.review_execution_is_current(r.execution_id,p_lease_token) THEN RETURN jsonb_build_object('outcome','stale'); END IF;
    IF NOT safenest_private.finish_review_job_phase2a_legacy(p_job_id,p_lease_token,p_status,p_error_code,p_report) THEN
        RAISE EXCEPTION 'Finalization fence changed' USING ERRCODE='40001'; END IF;
    INSERT INTO public.review_citation_attestations(review_id,run_id,contract_id,corpus_version,protocol_version,report_digest,evidence_digest,bundle,resolution_state)
        VALUES(r.review_id,r.id,r.contract_id,r.corpus_version,'citation-evidence-v1',rdigest,digest,p_bundle,
            CASE WHEN ctx.policy_id IS NULL THEN 'not_configured' WHEN EXISTS(
                SELECT 1 FROM jsonb_array_elements(p_bundle->'findings') finding_rows(value) WHERE finding_rows.value->>'outcome'='verified')
                THEN 'verified' ELSE 'abstained' END);
    fi:=0;
    FOR f IN SELECT value FROM jsonb_array_elements(p_bundle->'findings') LOOP
        fi:=fi+1; ri:=0;
        FOR ev IN SELECT value FROM jsonb_array_elements(f->'references') LOOP
            ri:=ri+1;
            INSERT INTO public.review_citation_evidence VALUES(r.review_id,fi,ri,(ev->>'legal_document_id')::uuid,r.corpus_version,
                ev->>'source_sha256',ev->>'article_number',ev->>'clause_number',(ev->>'approval_epoch')::bigint);
            ci:=0;
            FOR part IN SELECT value FROM jsonb_array_elements(ev->'chunks') LOOP
                ci:=ci+1;
                INSERT INTO public.review_citation_evidence_chunks VALUES(r.review_id,fi,ri,ci,(ev->>'legal_document_id')::uuid,
                    r.corpus_version,(part->>'legal_chunk_id')::uuid,part->>'content_sha256');
            END LOOP;
        END LOOP;
    END LOOP;
    RETURN jsonb_build_object('outcome','accepted');
END $$;

ALTER FUNCTION public.finish_contract_deletion(uuid,uuid,boolean) RENAME TO finish_contract_deletion_phase2a_legacy;
ALTER FUNCTION public.finish_contract_deletion_phase2a_legacy(uuid,uuid,boolean) SET SCHEMA safenest_private;
CREATE FUNCTION public.finish_contract_deletion(p_deletion_id uuid,p_lease_token uuid,p_success boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE target uuid; d public.data_deletion_requests; accepted boolean;
BEGIN
    SELECT resource_id INTO target FROM public.data_deletion_requests WHERE id=p_deletion_id;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='deleting' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT * INTO d FROM public.data_deletion_requests WHERE id=p_deletion_id FOR UPDATE;
    IF d.status<>'processing' OR d.lease_token IS DISTINCT FROM p_lease_token OR d.lease_expires_at<=clock_timestamp()
        OR EXISTS(SELECT 1 FROM public.review_executions WHERE contract_id=target AND released_at IS NULL) THEN RETURN false; END IF;
    IF p_success THEN
        DELETE FROM public.review_citation_evidence_chunks WHERE review_id IN (SELECT id FROM public.contract_reviews WHERE contract_id=target);
        DELETE FROM public.review_citation_evidence WHERE review_id IN (SELECT id FROM public.contract_reviews WHERE contract_id=target);
        DELETE FROM public.review_citation_attestations WHERE contract_id=target;
        DELETE FROM safenest_private.review_citation_receipts WHERE run_id IN (SELECT id FROM public.review_runs WHERE contract_id=target);
        DELETE FROM safenest_private.review_citation_contexts WHERE contract_id=target;
    END IF;
    accepted:=safenest_private.finish_contract_deletion_phase2a_legacy(p_deletion_id,p_lease_token,p_success);
    IF NOT accepted THEN RAISE EXCEPTION 'Deletion ACK expired' USING ERRCODE='40001'; END IF;
    RETURN true;
END $$;

DO $$ DECLARE t text; sig text; BEGIN
    FOREACH t IN ARRAY ARRAY['safenest_private.citation_protocol','safenest_private.legal_policy_releases',
        'safenest_private.legal_manifest_releases','safenest_private.legal_source_approvals',
        'safenest_private.review_citation_contexts','safenest_private.review_citation_receipts',
        'public.review_citation_attestations','public.review_citation_evidence','public.review_citation_evidence_chunks'] LOOP
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('REVOKE ALL ON %s FROM PUBLIC,anon,authenticated,service_role',t);
    END LOOP;
    FOREACH sig IN ARRAY ARRAY['claim_review_job_v2(uuid,integer)','claim_review_job_v3(uuid,integer,uuid,uuid)',
        'record_citation_validation(uuid,uuid,uuid,text,text)','finish_review_job(uuid,uuid,text,text,jsonb)',
        'finish_review_job_v3(uuid,uuid,text,text,jsonb,jsonb)','finish_contract_deletion(uuid,uuid,boolean)'] LOOP
        EXECUTE 'REVOKE ALL ON FUNCTION public.'||sig||' FROM PUBLIC,anon,authenticated,service_role';
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.'||sig||' TO service_role';
    END LOOP;
    FOREACH sig IN ARRAY ARRAY['claim_review_job_phase2a_legacy(uuid,integer)',
        'finish_review_job_phase2a_legacy(uuid,uuid,text,text,jsonb)',
        'finish_contract_deletion_phase2a_legacy(uuid,uuid,boolean)','guard_citation_release()',
        'bump_legal_source_epoch()','citation_immutable()','citation_keys(jsonb,text[])','citation_digest(jsonb)'] LOOP
        EXECUTE 'REVOKE ALL ON FUNCTION safenest_private.'||sig||' FROM PUBLIC,anon,authenticated,service_role';
    END LOOP;
END $$;
-- No new grants to corpus tables or view, no client/admin ledger access, no backfill.
COMMIT;
