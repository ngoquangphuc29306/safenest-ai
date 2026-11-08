-- B2 SUPPLEMENTAL LOCAL DRAFT ONLY. No numbered migration or production wiring.
-- Apply explicitly AFTER 0001-0014, vector draft, and Phase 2A in an owned
-- disposable DB. Does not alter their schema, functions, policies or grants.
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user
        OR to_regclass('safenest_private.review_citation_contexts') IS NULL
        OR to_regprocedure('public.finish_review_job_v3(uuid,uuid,text,text,jsonb,jsonb)') IS NULL
        OR to_regprocedure('public.read_trusted_registry_b2(uuid,uuid,uuid)') IS NOT NULL THEN
        RAISE EXCEPTION 'Fresh owned disposable Phase 2A database required' USING ERRCODE='55000';
    END IF;
END $$;

CREATE FUNCTION safenest_private.registry_b2_result(state text, identity jsonb DEFAULT NULL,
    payload jsonb DEFAULT NULL) RETURNS jsonb
LANGUAGE sql STABLE SET search_path='' AS $$
    SELECT jsonb_build_object('protocol_version','trusted-registry-b2-v1','outcome',state,
        'environment',jsonb_build_object('database_name',current_database(),
            'test_environment',current_setting('safenest.test_environment',true)),
        'identity',identity,'payload',payload,'payload_digest',
        CASE WHEN payload IS NULL THEN NULL ELSE safenest_private.citation_digest(payload) END);
$$;

CREATE FUNCTION public.read_trusted_registry_b2(p_job_id uuid,p_lease_token uuid,p_execution_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' SET lock_timeout='5s' AS $$
DECLARE target uuid; cr public.contract_reviews; j public.review_jobs; r public.review_runs;
    e public.review_executions; ctx safenest_private.review_citation_contexts;
    pol safenest_private.legal_policy_releases; man safenest_private.legal_manifest_releases;
    d public.legal_documents; ch public.legal_chunks; emb public.legal_chunk_embeddings;
    entry jsonb; part jsonb; pipe jsonb; ident jsonb; result jsonb; source_id uuid;
    source_ids uuid[]; chunk_ids uuid[]; documents jsonb:='[]'; chunks jsonb:='[]';
    epoch bigint; found_ids uuid[]:='{}'; size_bytes bigint;
BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$' THEN
        RAISE EXCEPTION 'Synthetic disposable environment required' USING ERRCODE='55000'; END IF;
    IF p_job_id IS NULL OR p_lease_token IS NULL OR p_execution_id IS NULL THEN
        RAISE EXCEPTION 'Complete execution handles required' USING ERRCODE='22023'; END IF;
    -- No run/review/contract/corpus selector from a PostgREST caller.
    SELECT x.contract_id INTO target FROM public.review_jobs y
        JOIN public.contract_reviews x ON x.id=y.review_id WHERE y.id=p_job_id;
    IF target IS NULL THEN RETURN safenest_private.registry_b2_result('stale'); END IF;
    PERFORM 1 FROM public.contracts WHERE id=target AND deletion_status='active'
        AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN safenest_private.registry_b2_result('deleted'); END IF;
    SELECT * INTO cr FROM public.contract_reviews WHERE id=(SELECT review_id FROM public.review_jobs WHERE id=p_job_id) FOR UPDATE;
    SELECT * INTO j FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    SELECT * INTO r FROM public.review_runs WHERE job_id=j.id AND job_attempt=j.attempt_count FOR UPDATE;
    SELECT * INTO e FROM public.review_executions WHERE id=r.execution_id FOR SHARE;
    IF r.id IS NULL OR r.outcome<>'running' OR cr.status<>'processing'
        OR r.review_id IS DISTINCT FROM cr.id OR r.contract_id IS DISTINCT FROM target
        OR r.corpus_version IS DISTINCT FROM cr.corpus_version
        OR r.execution_id IS DISTINCT FROM p_execution_id OR e.job_id IS DISTINCT FROM j.id
        OR e.contract_id IS DISTINCT FROM target OR e.lease_token IS DISTINCT FROM p_lease_token
        OR NOT public.review_execution_is_current(p_execution_id,p_lease_token) THEN
        RETURN safenest_private.registry_b2_result('stale'); END IF;
    IF r.corpus_version NOT LIKE 'demo-%' THEN
        RETURN safenest_private.registry_b2_result('unsupported_policy'); END IF;
    SELECT * INTO ctx FROM safenest_private.review_citation_contexts WHERE run_id=r.id;
    IF ctx.run_id IS NULL OR ctx.review_id IS DISTINCT FROM r.review_id
        OR ctx.contract_id IS DISTINCT FROM r.contract_id OR ctx.corpus_version IS DISTINCT FROM r.corpus_version
        OR NOT coalesce(safenest_private.citation_keys(ctx.context,ARRAY['protocol_version','corpus_version',
            'manifest_id','manifest_epoch','manifest_digest','policy_id','policy_epoch','policy_digest']),false)
        OR ctx.context->>'protocol_version' IS DISTINCT FROM 'citation-evidence-v1'
        OR ctx.context->>'corpus_version' IS DISTINCT FROM r.corpus_version THEN
        RETURN safenest_private.registry_b2_result('invalid_context'); END IF;
    ident:=jsonb_build_object('job_id',j.id,'lease_token',p_lease_token,'review_id',r.review_id,
        'run_id',r.id,'contract_id',r.contract_id,'context',ctx.context);
    IF ctx.policy_id IS NULL AND ctx.manifest_id IS NULL THEN
        IF ctx.context IS DISTINCT FROM jsonb_build_object('protocol_version','citation-evidence-v1',
            'corpus_version',r.corpus_version,'policy_id',NULL,'policy_epoch',NULL,'policy_digest',NULL,
            'manifest_id',NULL,'manifest_epoch',NULL,'manifest_digest',NULL) THEN
            RETURN safenest_private.registry_b2_result('invalid_context'); END IF;
        result:=safenest_private.registry_b2_result('not_configured',ident);
        IF NOT public.review_execution_is_current(p_execution_id,p_lease_token) THEN
            RETURN safenest_private.registry_b2_result('stale'); END IF;
        RETURN result;
    END IF;
    -- Same lock order as finalization: contract/review/job/run/execution,
    -- policy -> manifest -> documents in UUID order -> each source epoch.
    SELECT * INTO pol FROM safenest_private.legal_policy_releases WHERE id=ctx.policy_id FOR SHARE;
    SELECT * INTO man FROM safenest_private.legal_manifest_releases WHERE id=ctx.manifest_id FOR SHARE;
    IF pol.id IS NULL OR man.id IS NULL THEN RETURN safenest_private.registry_b2_result('invalid_context'); END IF;
    IF NOT pol.approved OR NOT man.approved THEN RETURN safenest_private.registry_b2_result('release_withdrawn'); END IF;
    IF to_jsonb(pol.approval_epoch) IS DISTINCT FROM ctx.context->'policy_epoch'
        OR to_jsonb(man.approval_epoch) IS DISTINCT FROM ctx.context->'manifest_epoch' THEN
        RETURN safenest_private.registry_b2_result('epoch_changed'); END IF;
    IF ctx.context->>'policy_id' IS DISTINCT FROM pol.id::text
        OR ctx.context->>'manifest_id' IS DISTINCT FROM man.id::text
        OR ctx.context->>'policy_digest' IS DISTINCT FROM pol.digest OR ctx.policy_digest IS DISTINCT FROM pol.digest
        OR ctx.context->>'manifest_digest' IS DISTINCT FROM man.digest OR ctx.manifest_digest IS DISTINCT FROM man.digest
        OR pol.corpus_version IS DISTINCT FROM r.corpus_version OR man.corpus_version IS DISTINCT FROM r.corpus_version
        OR pol.digest IS DISTINCT FROM safenest_private.citation_digest(pol.artifact)
        OR man.digest IS DISTINCT FROM safenest_private.citation_digest(man.artifact) THEN
        RETURN safenest_private.registry_b2_result('snapshot_mismatch'); END IF;
    IF r.corpus_version NOT LIKE 'demo-%'
        OR pol.artifact IS DISTINCT FROM jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',man.digest)
        OR NOT coalesce(safenest_private.citation_keys(man.artifact,ARRAY['corpus_version','pipeline','citations']),false)
        OR man.artifact->>'corpus_version' IS DISTINCT FROM r.corpus_version
        OR jsonb_typeof(man.artifact->'citations') IS DISTINCT FROM 'array' THEN
        RETURN safenest_private.registry_b2_result('unsupported_policy'); END IF;
    IF jsonb_array_length(man.artifact->'citations')>150 THEN
        RETURN safenest_private.registry_b2_result('response_too_large'); END IF;
    pipe:=man.artifact->'pipeline';
    IF NOT coalesce(safenest_private.citation_keys(pipe,ARRAY['embedding_model','model_revision',
        'preprocessing_version','segmenter_id','segmenter_version','dimension']),false)
        OR pipe->>'embedding_model' IS DISTINCT FROM 'bkai-foundation-models/vietnamese-bi-encoder'
        OR pipe->'dimension' IS DISTINCT FROM '768'::jsonb OR coalesce(pipe->>'model_revision','') !~ '^[0-9a-f]{40}$'
        OR coalesce(btrim(pipe->>'preprocessing_version'),'')='' OR coalesce(btrim(pipe->>'segmenter_id'),'')=''
        OR coalesce(btrim(pipe->>'segmenter_version'),'')='' THEN
        RETURN safenest_private.registry_b2_result('snapshot_mismatch'); END IF;
    FOR entry IN SELECT value FROM jsonb_array_elements(man.artifact->'citations') LOOP
        IF NOT coalesce(safenest_private.citation_keys(entry,ARRAY['legal_document_id','source_sha256','approval_epoch',
            'article_number','clause_number','context_complete','reference','chunks']),false)
            OR entry->'context_complete' IS DISTINCT FROM 'true'::jsonb
            OR jsonb_typeof(entry->'chunks') IS DISTINCT FROM 'array' THEN
            RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
        IF jsonb_array_length(entry->'chunks') NOT BETWEEN 1 AND 100 THEN
            RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
        IF EXISTS(SELECT 1 FROM jsonb_array_elements(entry->'chunks') p
            GROUP BY p->>'legal_chunk_id' HAVING count(*)>1) THEN
            RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
    END LOOP;
    IF EXISTS(SELECT 1 FROM jsonb_array_elements(man.artifact->'citations') v
        GROUP BY v->>'legal_document_id',v->>'article_number',v->'clause_number' HAVING count(*)>1) THEN
        RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
    SELECT array_agg(DISTINCT (v->>'legal_document_id')::uuid ORDER BY (v->>'legal_document_id')::uuid)
        INTO source_ids FROM jsonb_array_elements(man.artifact->'citations') v;
    SELECT array_agg(DISTINCT (p->>'legal_chunk_id')::uuid ORDER BY (p->>'legal_chunk_id')::uuid)
        INTO chunk_ids FROM jsonb_array_elements(man.artifact->'citations') v,
        LATERAL jsonb_array_elements(v->'chunks') p;
    IF coalesce(cardinality(chunk_ids),0)>1000 THEN
        RETURN safenest_private.registry_b2_result('response_too_large'); END IF;
    FOREACH source_id IN ARRAY coalesce(source_ids,'{}'::uuid[]) LOOP
        SELECT * INTO d FROM public.legal_documents WHERE id=source_id FOR SHARE;
        SELECT approval_epoch INTO epoch FROM safenest_private.legal_source_approvals WHERE legal_document_id=source_id FOR SHARE;
        IF d.id IS NULL OR d.legal_status<>'verified_active' OR d.verified_by IS NULL OR d.verified_at IS NULL OR epoch IS NULL THEN
            RETURN safenest_private.registry_b2_result('source_changed'); END IF;
        IF d.corpus_version IS DISTINCT FROM r.corpus_version
            OR d.official_source_url !~ '^https://example[.]invalid(/|$)'
            OR d.title NOT LIKE '[DEMO]%' OR d.document_number NOT LIKE '[DEMO]%'
            OR d.issuing_authority NOT LIKE '[DEMO]%' THEN
            RETURN safenest_private.registry_b2_result('snapshot_mismatch'); END IF;
        IF octet_length(d.title)+octet_length(d.document_number)+octet_length(d.issuing_authority)
            +octet_length(d.official_source_url)>8192 THEN
            RETURN safenest_private.registry_b2_result('response_too_large'); END IF;
        documents:=documents||jsonb_build_array(jsonb_build_object('legal_document_id',d.id,
            'title',d.title,'document_number',d.document_number,'issuing_authority',d.issuing_authority,
            'official_source_url',d.official_source_url,'source_sha256',d.source_sha256,'corpus_version',d.corpus_version,
            'effective_from',d.effective_from,'effective_until',d.effective_until,'legal_status',d.legal_status,
            'verified_by',d.verified_by,'verified_at',d.verified_at,'approval_epoch',epoch));
    END LOOP;
    -- Bound legal text BEFORE serializing it. Never select vectors or private contracts.
    SELECT coalesce(sum(octet_length(chunk_text)),0) INTO size_bytes FROM public.legal_chunks WHERE id=ANY(chunk_ids);
    IF size_bytes>524288 THEN RETURN safenest_private.registry_b2_result('response_too_large'); END IF;
    FOR entry IN SELECT value FROM jsonb_array_elements(man.artifact->'citations') LOOP
        SELECT * INTO d FROM public.legal_documents WHERE id=(entry->>'legal_document_id')::uuid;
        SELECT approval_epoch INTO epoch FROM safenest_private.legal_source_approvals WHERE legal_document_id=d.id;
        IF to_jsonb(epoch) IS DISTINCT FROM entry->'approval_epoch' THEN
            RETURN safenest_private.registry_b2_result('epoch_changed'); END IF;
        IF d.source_sha256 IS DISTINCT FROM entry->>'source_sha256' THEN
            RETURN safenest_private.registry_b2_result('snapshot_mismatch'); END IF;
        IF entry->'reference' IS DISTINCT FROM jsonb_build_object('legal_document_id',d.id,'document_number',d.document_number,
            'source_url',d.official_source_url,'corpus_version',d.corpus_version,'article_number',entry->>'article_number',
            'clause_number',entry->'clause_number') THEN RETURN safenest_private.registry_b2_result('snapshot_mismatch'); END IF;
        IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(entry->'chunks') p WHERE
            p->>'article_number'=entry->>'article_number' AND p->'clause_number'=entry->'clause_number') THEN
            RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
        FOR part IN SELECT value FROM jsonb_array_elements(entry->'chunks') LOOP
            IF NOT coalesce(safenest_private.citation_keys(part,ARRAY['legal_chunk_id','chunk_index',
                'content_sha256','article_number','clause_number']),false) THEN
                RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
            SELECT * INTO ch FROM public.legal_chunks WHERE id=(part->>'legal_chunk_id')::uuid;
            IF ch.id IS NULL THEN RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
            IF ch.legal_document_id IS DISTINCT FROM d.id OR ch.corpus_version IS DISTINCT FROM r.corpus_version
                OR ch.content_sha256 IS DISTINCT FROM part->>'content_sha256'
                OR ch.content_sha256 IS DISTINCT FROM encode(sha256(convert_to(ch.chunk_text,'UTF8')),'hex')
                OR to_jsonb(ch.chunk_index) IS DISTINCT FROM part->'chunk_index'
                OR ch.article_number IS DISTINCT FROM part->>'article_number'
                OR to_jsonb(ch.clause_number) IS DISTINCT FROM nullif(part->'clause_number','null'::jsonb) THEN
                RETURN safenest_private.registry_b2_result('snapshot_mismatch'); END IF;
            SELECT * INTO emb FROM public.legal_chunk_embeddings x WHERE x.legal_chunk_id=ch.id
                AND x.corpus_version=r.corpus_version AND x.chunk_sha256=ch.content_sha256
                AND x.embedding_model=pipe->>'embedding_model' AND x.model_revision=pipe->>'model_revision'
                AND x.preprocessing_version=pipe->>'preprocessing_version'
                AND x.segmenter_id=pipe->>'segmenter_id' AND x.segmenter_version=pipe->>'segmenter_version';
            IF emb.id IS NULL THEN RETURN safenest_private.registry_b2_result('incomplete_snapshot'); END IF;
            IF NOT ch.id=ANY(found_ids) THEN
                found_ids:=array_append(found_ids,ch.id);
                chunks:=chunks||jsonb_build_array(jsonb_build_object('legal_document_id',d.id,
                    'document_number',d.document_number,'issuing_authority',d.issuing_authority,
                    'official_source_url',d.official_source_url,'source_sha256',d.source_sha256,
                    'effective_from',d.effective_from,'effective_until',d.effective_until,
                    'legal_chunk_id',ch.id,'chunk_index',ch.chunk_index,'article_number',ch.article_number,
                    'clause_number',ch.clause_number,'chunk_text',ch.chunk_text,'content_sha256',ch.content_sha256,
                    'corpus_version',r.corpus_version,'embedding_id',emb.id,'embedding_model',emb.embedding_model,
                    'model_revision',emb.model_revision,'preprocessing_version',emb.preprocessing_version,
                    'segmenter_id',emb.segmenter_id,'segmenter_version',emb.segmenter_version));
            END IF;
        END LOOP;
    END LOOP;
    result:=jsonb_build_object('policy',to_jsonb(pol),'manifest',to_jsonb(man),'documents',documents,'chunks',chunks,
        'expected_source_count',coalesce(cardinality(source_ids),0),'expected_chunk_count',coalesce(cardinality(chunk_ids),0),
        'expected_citation_count',jsonb_array_length(man.artifact->'citations'));
    IF octet_length(safenest_private.canonical_review_json(result))>1048576 THEN
        RETURN safenest_private.registry_b2_result('response_too_large'); END IF;
    result:=safenest_private.registry_b2_result('loaded',ident,result);
    -- AFTER waits AND complete serialization/digest work, not merely after locking.
    IF NOT public.review_execution_is_current(p_execution_id,p_lease_token) THEN
        RETURN safenest_private.registry_b2_result('stale'); END IF;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION safenest_private.registry_b2_result(text,jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.read_trusted_registry_b2(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.read_trusted_registry_b2(uuid,uuid,uuid) TO service_role;
-- No table/column grants, curation RPC, changes to existing RLS, or automatic execution.
COMMIT;
