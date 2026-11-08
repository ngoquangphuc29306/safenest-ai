-- Synthetic owner-only fixtures, explicit disposable runner only. Not a migration.
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR EXISTS(SELECT 1 FROM public.contracts) THEN
        RAISE EXCEPTION 'Fresh owned disposable database required'; END IF;
END $$;
INSERT INTO public.legal_documents(id,document_number,title,issuing_authority,official_source_url,
    source_sha256,corpus_version,effective_from)
VALUES('b2b00000-0000-4000-8000-000000000001','[DEMO] B2','[DEMO] Full synthetic context',
    '[DEMO] Synthetic curator','https://example.invalid/demo/b2',repeat('c',64),'demo-corpus-v1','2020-01-01');
INSERT INTO public.legal_chunks(id,legal_document_id,corpus_version,chunk_index,article_number,clause_number,chunk_text,content_sha256)
VALUES('b2b00000-0000-4000-8000-000000000002','b2b00000-0000-4000-8000-000000000001','demo-corpus-v1',0,'Điều 1',NULL,
    '[DEMO] Tiền đặt cọc là dữ liệu giả. Phải đọc ngoại lệ tại Điều 2.',repeat('0',64)),
    ('b2b00000-0000-4000-8000-000000000003','b2b00000-0000-4000-8000-000000000001','demo-corpus-v1',1,'Điều 2','ngoại lệ',
    '[DEMO] Ngoại lệ tổng hợp, không phải văn bản pháp luật thật.',repeat('0',64));
INSERT INTO public.legal_chunk_embeddings(legal_chunk_id,corpus_version,chunk_sha256,embedding,embedding_model,
    model_revision,preprocessing_version,segmenter_id,segmenter_version,input_token_count)
SELECT id,corpus_version,content_sha256,('['||'1,'||repeat('0,',766)||'0]')::extensions.vector,
    'bkai-foundation-models/vietnamese-bi-encoder',repeat('b',40),'demo-v1','demo-segmenter','1',20
FROM public.legal_chunks WHERE legal_document_id='b2b00000-0000-4000-8000-000000000001';
UPDATE public.legal_documents SET legal_status='verified_active',
    verified_by='a2a00000-0000-4000-8000-000000000001',verified_at=clock_timestamp()
WHERE id='b2b00000-0000-4000-8000-000000000001';
INSERT INTO safenest_private.legal_manifest_releases(id,corpus_version,approved,artifact)
SELECT 'b2b00000-0000-4000-8000-000000000004','demo-corpus-v1',true,
    jsonb_build_object('corpus_version',d.corpus_version,
        'pipeline',jsonb_build_object('embedding_model','bkai-foundation-models/vietnamese-bi-encoder',
            'dimension',768,'model_revision',repeat('b',40),'preprocessing_version','demo-v1',
            'segmenter_id','demo-segmenter','segmenter_version','1'),
        'citations',jsonb_build_array(jsonb_build_object('legal_document_id',d.id,'source_sha256',d.source_sha256,
            'approval_epoch',a.approval_epoch,'article_number','Điều 1','clause_number',NULL,'context_complete',true,
            'reference',jsonb_build_object('legal_document_id',d.id,'document_number',d.document_number,
                'article_number','Điều 1','clause_number',NULL,'source_url',d.official_source_url,'corpus_version',d.corpus_version),
            'chunks',(SELECT jsonb_agg(jsonb_build_object('legal_chunk_id',c.id,'chunk_index',c.chunk_index,
                'content_sha256',c.content_sha256,'article_number',c.article_number,'clause_number',c.clause_number)
                ORDER BY c.chunk_index) FROM public.legal_chunks c WHERE c.legal_document_id=d.id))))
FROM public.legal_documents d JOIN safenest_private.legal_source_approvals a ON a.legal_document_id=d.id
WHERE d.id='b2b00000-0000-4000-8000-000000000001';
INSERT INTO safenest_private.legal_policy_releases(id,corpus_version,artifact,approved)
SELECT 'b2b00000-0000-4000-8000-000000000005','demo-corpus-v1',
    jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',digest),true
FROM safenest_private.legal_manifest_releases WHERE id='b2b00000-0000-4000-8000-000000000004';

CREATE FUNCTION safenest_private.registry_b2_fixture(configured boolean DEFAULT true, with_context boolean DEFAULT true,
    manifest_id uuid DEFAULT 'b2b00000-0000-4000-8000-000000000004',
    policy_id uuid DEFAULT 'b2b00000-0000-4000-8000-000000000005') RETURNS jsonb
LANGUAGE plpgsql SET search_path='' AS $$
DECLARE actor uuid:='a2a00000-0000-4000-8000-000000000001'; contract uuid:=gen_random_uuid();
    host uuid:=gen_random_uuid(); execution uuid:=gen_random_uuid(); task jsonb;
BEGIN
    INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
        VALUES(contract,actor,actor::text||'/'||contract::text||'/source.jpg','[DEMO] B2.jpg','image/jpeg',3);
    UPDATE public.contracts SET upload_status='ready' WHERE id=contract;
    PERFORM public.create_contract_review(actor,contract,encode(sha256(convert_to(contract::text,'UTF8')),'hex'),repeat('f',64),'demo-corpus-v1',3);
    IF with_context THEN
        task:=public.claim_review_job_v3(host,180,CASE WHEN configured THEN policy_id END,CASE WHEN configured THEN manifest_id END);
    ELSE
        task:=public.claim_review_job_v2(host,180);
    END IF;
    IF task->>'contract_id' IS DISTINCT FROM contract::text OR NOT public.activate_review_execution(execution,
        (task->>'job_id')::uuid,(task->>'lease_token')::uuid,host) THEN
        RAISE EXCEPTION 'Synthetic fixture identity mismatch'; END IF;
    RETURN task||jsonb_build_object('execution_id',execution,'host_id',host);
END $$;
REVOKE ALL ON FUNCTION safenest_private.registry_b2_fixture(boolean,boolean,uuid,uuid)
    FROM PUBLIC,anon,authenticated,service_role;
