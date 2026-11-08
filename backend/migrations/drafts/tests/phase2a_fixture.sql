-- TEST-ONLY synthetic corpus/curation. No real law or provider, never a migration.
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[a-z0-9_]+$' OR current_user<>session_user THEN
        RAISE EXCEPTION 'Disposable owner database required'; END IF;
END $$;
INSERT INTO auth.users(id) VALUES('a2a00000-0000-4000-8000-000000000001');
INSERT INTO public.legal_documents(id,document_number,title,issuing_authority,official_source_url,source_sha256,
    corpus_version,effective_from) VALUES('a2a00000-0000-4000-8000-000000000002','[DEMO] 1','[DEMO] Synthetic only',
    '[DEMO] Test curator','https://example.invalid/demo/1',repeat('a',64),'demo-corpus-v1','2020-01-01');
INSERT INTO public.legal_chunks(id,legal_document_id,corpus_version,chunk_index,article_number,clause_number,chunk_text,content_sha256)
    VALUES('a2a00000-0000-4000-8000-000000000003','a2a00000-0000-4000-8000-000000000002','demo-corpus-v1',0,'1',NULL,
        '[DEMO] Synthetic complete context including exception. Not actual law.',repeat('0',64));
INSERT INTO public.legal_chunk_embeddings(legal_chunk_id,corpus_version,chunk_sha256,embedding,embedding_model,model_revision,
    preprocessing_version,segmenter_id,segmenter_version,input_token_count)
SELECT id,corpus_version,content_sha256,('['||'1,'||repeat('0,',766)||'0]')::extensions.vector,
    'bkai-foundation-models/vietnamese-bi-encoder',repeat('b',40),'demo-v1','demo-segmenter','1',20 FROM public.legal_chunks;
UPDATE public.legal_documents SET legal_status='verified_active',verified_by='a2a00000-0000-4000-8000-000000000001',verified_at=clock_timestamp();
INSERT INTO safenest_private.legal_manifest_releases(id,corpus_version,artifact,approved)
SELECT 'a2a00000-0000-4000-8000-000000000004','demo-corpus-v1',jsonb_build_object('corpus_version','demo-corpus-v1',
    'pipeline',jsonb_build_object('embedding_model','bkai-foundation-models/vietnamese-bi-encoder','model_revision',repeat('b',40),
        'preprocessing_version','demo-v1','segmenter_id','demo-segmenter','segmenter_version','1','dimension',768),
    'citations',jsonb_build_array(jsonb_build_object('legal_document_id',d.id,'source_sha256',d.source_sha256,'approval_epoch',a.approval_epoch,
        'article_number','1','clause_number',NULL,'context_complete',true,'reference',jsonb_build_object('legal_document_id',d.id,'document_number',d.document_number,
            'article_number','1','clause_number',NULL,'source_url',d.official_source_url,'corpus_version',d.corpus_version),
        'chunks',jsonb_build_array(jsonb_build_object('legal_chunk_id',c.id,'content_sha256',c.content_sha256,'chunk_index',0,
            'article_number','1','clause_number',NULL))))),true
    FROM public.legal_documents d JOIN public.legal_chunks c ON c.legal_document_id=d.id
    JOIN safenest_private.legal_source_approvals a ON a.legal_document_id=d.id;
INSERT INTO safenest_private.legal_policy_releases(id,corpus_version,artifact,approved)
SELECT 'a2a00000-0000-4000-8000-000000000005','demo-corpus-v1',
    jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',digest),true
    FROM safenest_private.legal_manifest_releases;

CREATE FUNCTION safenest_private.phase2a_fixture(configured boolean DEFAULT true, with_reference boolean DEFAULT true, mock_candidate boolean DEFAULT false,
    manifest_id uuid DEFAULT 'a2a00000-0000-4000-8000-000000000004',policy_id uuid DEFAULT 'a2a00000-0000-4000-8000-000000000005') RETURNS jsonb
LANGUAGE plpgsql SET search_path='' AS $$
DECLARE actor uuid:='a2a00000-0000-4000-8000-000000000001'; contract uuid:=gen_random_uuid();
    task jsonb; artifact jsonb; bundle jsonb; reference jsonb; entries jsonb; refs jsonb;
    candidate uuid:=gen_random_uuid(); validation uuid:=gen_random_uuid(); host uuid:=gen_random_uuid(); execution uuid:=gen_random_uuid();
    token uuid; job uuid; ev jsonb;
BEGIN
    INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
        VALUES(contract,actor,actor::text||'/'||contract::text||'/source.jpg','[DEMO].jpg','image/jpeg',3);
    UPDATE public.contracts SET upload_status='ready' WHERE id=contract;
    PERFORM public.create_contract_review(actor,contract,encode(sha256(convert_to(contract::text,'UTF8')),'hex'),repeat('f',64),'demo-corpus-v1',3);
    task:=public.claim_review_job_v3(host,180,CASE WHEN configured THEN policy_id END,CASE WHEN configured THEN manifest_id END);
    job:=(task->>'job_id')::uuid; token:=(task->>'lease_token')::uuid;
    IF task->>'contract_id' IS DISTINCT FROM contract::text OR NOT public.activate_review_execution(execution,job,token,host) THEN
        RAISE EXCEPTION 'Fixture claim identity mismatch'; END IF;
    SELECT m.artifact->'citations' INTO entries FROM safenest_private.legal_manifest_releases m WHERE m.id=manifest_id;
    SELECT CASE WHEN configured AND with_reference THEN jsonb_agg(e.value->'reference' ORDER BY e.ordinality) ELSE '[]'::jsonb END,
        CASE WHEN configured AND with_reference THEN jsonb_agg((e.value-ARRAY['reference','context_complete'])||jsonb_build_object('reference_ordinal',e.ordinality) ORDER BY e.ordinality)
        ELSE '[]'::jsonb END INTO reference,refs FROM jsonb_array_elements(entries) WITH ORDINALITY e(value,ordinality);
    artifact:=jsonb_build_object('schema_version','1.0','corpus_version','demo-corpus-v1','input_quality','acceptable',
        'document_summary','[DEMO] No legal analysis performed','findings',jsonb_build_array(jsonb_build_object(
            'finding_id','finding-1','category','deposit','severity','informational','title','[DEMO] Synthetic test',
            'contract_quote',jsonb_build_object('text',NULL,'page',NULL,'quote_status','unavailable'),
            'explanation','[DEMO] Synthetic fixture, not an actual legal conclusion.', 'legal_references',reference,
            'recommended_questions','[]'::jsonb,'recommended_actions','[]'::jsonb,'limitations',jsonb_build_array('[DEMO] Test only'))),
        'overall_assessment',jsonb_build_object('summary','[DEMO] No legal conclusion','overall_risk_level','undetermined','limitations','[]'::jsonb),
        'disclaimer','[DEMO] Not legal advice');
    bundle:=jsonb_build_object('protocol_version','citation-evidence-v1','review_id',task->>'review_id','run_id',task->>'run_id',
        'contract_id',contract,'corpus_version','demo-corpus-v1','context',task->'citation_context',
        'report_digest',safenest_private.citation_digest(artifact),
        'findings',jsonb_build_array(jsonb_build_object('finding_ordinal',1,'finding_id','finding-1',
            'outcome',CASE WHEN NOT configured THEN 'not_configured' WHEN with_reference THEN 'verified' ELSE 'abstained' END,
            'references',refs)));
    ev:=jsonb_build_object('kind','start','call_id',candidate,'operation_id',candidate,'provider_attempt',1,'generation_index',0,
        'metadata',jsonb_build_object('stage',CASE WHEN mock_candidate THEN 'mock' ELSE 'llm_generation' END,
            'provider',CASE WHEN mock_candidate THEN 'mock' ELSE 'fake' END,'requested_model','fake-model',
            'prompt_version','synthetic-v1','pipeline_version','synthetic-v1','corpus_version','demo-corpus-v1'));
    PERFORM public.record_review_component_event(job,token,ev);
    PERFORM public.record_review_component_event(job,token,ev-'metadata'||jsonb_build_object('kind','finish','outcome','succeeded','revision_status','not_applicable'));
    ev:=jsonb_build_object('kind','start','call_id',validation,'operation_id',validation,'provider_attempt',1,'generation_index',0,
        'candidate_call_id',candidate,'metadata',jsonb_build_object('stage','backend_validation','provider','backend','pipeline_version','synthetic-v1'));
    PERFORM public.record_review_component_event(job,token,ev);
    PERFORM public.record_review_component_event(job,token,ev-'metadata'||jsonb_build_object('kind','finish','outcome','succeeded',
        'revision_status','not_applicable','artifact_digest',safenest_private.citation_digest(artifact)));
    PERFORM public.record_citation_validation(job,token,validation,safenest_private.citation_digest(artifact),safenest_private.citation_digest(bundle));
    RETURN task||jsonb_build_object('report',artifact,'bundle',bundle,'validation_id',validation,'execution_id',execution,'host_id',host);
END $$;
REVOKE ALL ON FUNCTION safenest_private.phase2a_fixture(boolean,boolean,boolean,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION pg_temp.phase2a_expect(statement text,expected text) RETURNS void
LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement; EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected failure %, got success',expected;
END $$;
REVOKE ALL ON FUNCTION pg_temp.phase2a_expect(text,text) FROM PUBLIC;

CREATE FUNCTION safenest_private.phase2a_rebind(task jsonb, new_bundle jsonb, new_report jsonb DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SET search_path='' AS $$
DECLARE v uuid:=gen_random_uuid(); c uuid; ev jsonb; artifact jsonb:=coalesce(new_report,task->'report');
    b jsonb:=new_bundle||jsonb_build_object('report_digest',safenest_private.citation_digest(coalesce(new_report,task->'report')));
BEGIN
    SELECT candidate_call_id INTO c FROM public.review_component_calls WHERE id=(task->>'validation_id')::uuid;
    ev:=jsonb_build_object('kind','start','call_id',v,'operation_id',v,'provider_attempt',1,'generation_index',0,
        'candidate_call_id',c,'metadata',jsonb_build_object('stage','backend_validation','provider','backend','pipeline_version','synthetic-v1'));
    PERFORM public.record_review_component_event((task->>'job_id')::uuid,(task->>'lease_token')::uuid,ev);
    PERFORM public.record_review_component_event((task->>'job_id')::uuid,(task->>'lease_token')::uuid,ev-'metadata'||jsonb_build_object(
        'kind','finish','outcome','succeeded','revision_status','not_applicable','artifact_digest',safenest_private.citation_digest(artifact)));
    PERFORM public.record_citation_validation((task->>'job_id')::uuid,(task->>'lease_token')::uuid,v,
        safenest_private.citation_digest(artifact),safenest_private.citation_digest(b));
    RETURN task||jsonb_build_object('bundle',b,'report',artifact,'validation_id',v);
END $$;
REVOKE ALL ON FUNCTION safenest_private.phase2a_rebind(jsonb,jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;
