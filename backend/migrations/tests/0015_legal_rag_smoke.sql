-- Stage B, SYNTHETIC ONLY. Owner approval and project identity preflight required.
-- Intended development project: fntbymywgrjrdghqmixp. Never execute on the former project.
-- Run after migration 0004, as database owner with SET ROLE permission. Entire fixture rolls back.
BEGIN;
SET LOCAL ROLE service_role;
DO $$
DECLARE
    ns text:=repeat('a',64); run_id text:=repeat('b',64);
    worker uuid:='00000000-0000-0000-0000-000000000004';
    c1 text:=repeat('1',64); c2 text:=repeat('2',64);
    body text:='Synthetic rental provision. No real legal content.';
    source_hash text; input_hash text; config jsonb; manifest jsonb; doc jsonb; parent jsonb;
    decision jsonb; chunk jsonb; request jsonb; item1 jsonb; item2 jsonb;
    result jsonb; states jsonb; v double precision[]; rejected boolean; n integer;
BEGIN
    IF EXISTS(SELECT 1 FROM public.legal_rag_namespaces WHERE namespace_id=ns) THEN
        RAISE EXCEPTION 'synthetic namespace collision; no existing data may be overwritten';
    END IF;
    source_hash:=encode(sha256(convert_to(body,'UTF8')),'hex');
    input_hash:=encode(sha256(convert_to('title: synthetic | text: '||body,'UTF8')),'hex');
    config:=jsonb_build_object(
        'namespace_id',ns,'storage_version','legal-rag-storage-v1','dataset_kind','synthetic',
        'model_id','gemini-embedding-2','model_revision',NULL,'output_dimensionality',768,
        'input_policy_version','synthetic-storage-smoke-v1','eligibility_policy_version','legal-rag-eligibility-v2',
        'embedding_generation','synthetic-only','corpus_snapshot_sha256',source_hash,
        'input_set_sha256',input_hash,'approval_sha256',repeat('c',64),'usable_input_tokens',7936
    );
    doc:=jsonb_build_object('document_id','SYNTHETIC-ONLY','source_sha256',source_hash,
        'source_path','synthetic/phase3c','scope_ids',jsonb_build_array('main'),
        'node_index',jsonb_build_object('synthetic-node',jsonb_build_object('scope_id','main')));
    parent:=jsonb_build_object('parent_context_id','synthetic-parent','document_id','SYNTHETIC-ONLY',
        'source_sha256',source_hash,'scope_id','main','source_text',body);
    decision:=jsonb_build_object('chunk_id',c1,'indexing_eligible',true,'retrieval_candidate_eligible',true,
        'independent_citation_eligible',false,'requires_parent_expansion',true,'requires_amendment_context',false,
        'review_required',false,'chunk_payload_sha256',repeat('d',64),'context_sha256',repeat('e',64),
        'source_text_sha256',source_hash,'policy_version','legal-rag-eligibility-v2','approval_sha256',repeat('c',64));
    chunk:=jsonb_build_object('chunk_id',c1,'document_id','SYNTHETIC-ONLY','source_sha256',source_hash,
        'scope_id','main','scope_category','document','parent_context_id','synthetic-parent',
        'article_number','1','source_spans',jsonb_build_array(jsonb_build_object('block_index',0,'start',0,'end',length(body))),
        'source_text',body,'source_node_ids',jsonb_build_array('synthetic-node'),
        'context_parent_ids','[]'::jsonb,'amendment_context_node_ids','[]'::jsonb);
    request:=jsonb_build_object('chunk_id',c1,'document_id','SYNTHETIC-ONLY','source_sha256',source_hash,
        'scope_id','main','source_text',body,'source_spans',chunk->'source_spans',
        'embedding_text','title: synthetic | text: '||body,'embedding_text_sha256',input_hash,
        'model_id','gemini-embedding-2','model_revision',NULL,'output_dimensionality',768,
        'input_policy_version','synthetic-storage-smoke-v1','activation_decision',decision);
    item1:=jsonb_build_object('chunk',chunk,'request',request);
    -- A separately identified synthetic search-excluded row proves filtering without altering real policy.
    item2:=jsonb_set(item1,'{chunk,chunk_id}',to_jsonb(c2));
    item2:=jsonb_set(item2,'{request,chunk_id}',to_jsonb(c2));
    item2:=jsonb_set(item2,'{request,activation_decision,chunk_id}',to_jsonb(c2));
    item2:=jsonb_set(item2,'{request,activation_decision,retrieval_candidate_eligible}','false'::jsonb);
    manifest:=jsonb_build_object('namespace_id',ns,'namespace',config-'namespace_id',
        'destination',jsonb_build_object('host','fntbymywgrjrdghqmixp.supabase.co','environment','development'),
        'max_api_requests',4,'max_embedding_tokens',100,
        'items',jsonb_build_array(
            jsonb_build_object('chunk_id',c1,'embedding_text_sha256',input_hash,'chunk_payload_sha256',repeat('d',64),'context_sha256',repeat('e',64)),
            jsonb_build_object('chunk_id',c2,'embedding_text_sha256',input_hash,'chunk_payload_sha256',repeat('d',64),'context_sha256',repeat('e',64))));
    PERFORM public.legal_rag_begin_run(config,manifest,run_id,worker,900);
    PERFORM public.legal_rag_begin_run(config,manifest,run_id,worker,900); -- retry is idempotent
    rejected:=false;
    BEGIN
        PERFORM public.legal_rag_begin_run(config,manifest,run_id,
            '00000000-0000-0000-0000-000000000005',900);
    EXCEPTION WHEN SQLSTATE '55000' THEN rejected:=true;
    END;
    IF NOT rejected THEN RAISE EXCEPTION 'concurrent namespace writer was not fenced'; END IF;
    states:=public.legal_rag_stage_batch(run_id,worker,jsonb_build_array(doc),jsonb_build_array(parent),jsonb_build_array(item1,item2));
    PERFORM public.legal_rag_stage_batch(run_id,worker,jsonb_build_array(doc),jsonb_build_array(parent),jsonb_build_array(item1,item2));
    SELECT count(*) INTO n FROM public.legal_rag_chunks WHERE namespace_id=ns;
    IF n<>2 THEN RAISE EXCEPTION 'idempotent stage failed'; END IF;
    PERFORM public.legal_rag_record_progress(run_id,worker,c1,
        '{"event_id":"synthetic-count","operation":"count_tokens","embedding_tokens_upper_bound":0}');
    PERFORM public.legal_rag_record_progress(run_id,worker,c1,
        '{"event_id":"synthetic-count","operation":"count_tokens","embedding_tokens_upper_bound":0}');
    PERFORM public.legal_rag_record_progress(run_id,worker,c1,'{"status":"token_counted","token_count":7}');
    PERFORM public.legal_rag_record_progress(run_id,worker,c2,'{"status":"token_counted","token_count":7}');
    PERFORM public.legal_rag_record_progress(run_id,worker,c1,
        '{"event_id":"synthetic-embed","operation":"embedding","embedding_tokens_upper_bound":7}');
    v:=array_fill(0::double precision,ARRAY[768]); v[1]:=1;
    PERFORM public.legal_rag_complete_item(run_id,worker,c1,input_hash,7,v);
    PERFORM public.legal_rag_complete_item(run_id,worker,c1,input_hash,7,v);
    PERFORM public.legal_rag_complete_item(run_id,worker,c2,input_hash,7,v);
    SELECT count(*) INTO n FROM public.legal_rag_embeddings WHERE namespace_id=ns;
    IF n<>2 THEN RAISE EXCEPTION 'duplicate vector persisted'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_search(ns,config-'namespace_id',v,10,NULL,NULL,false);
    IF n<>1 THEN RAISE EXCEPTION 'retrieval-candidate filtering failed'; END IF;
    IF (SELECT distance FROM public.legal_rag_search(ns,config-'namespace_id',v,10,'SYNTHETIC-ONLY','document',false))>0.000001 THEN
        RAISE EXCEPTION 'cosine distance mismatch';
    END IF;
    SELECT count(*) INTO n FROM public.legal_rag_search(ns,config-'namespace_id',v,10,'NONEXISTENT',NULL,false);
    IF n<>0 THEN RAISE EXCEPTION 'document filtering failed'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_search(ns,config-'namespace_id',v,10,NULL,'appendix',false);
    IF n<>0 THEN RAISE EXCEPTION 'scope filtering failed'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_search(ns,config-'namespace_id',v,10,NULL,NULL,true);
    IF n<>1 THEN RAISE EXCEPTION 'approximate query filtering failed'; END IF;
    rejected:=false;
    BEGIN
        PERFORM public.legal_rag_search(ns,(config-'namespace_id')||'{"model_id":"wrong-model"}',v,10,NULL,NULL,false);
    EXCEPTION WHEN OTHERS THEN rejected:=true;
    END;
    IF NOT rejected THEN RAISE EXCEPTION 'model isolation failed'; END IF;
    rejected:=false;
    BEGIN
        PERFORM public.legal_rag_complete_item(run_id,worker,c1,input_hash,7,v[1:767]);
    EXCEPTION WHEN OTHERS THEN rejected:=true;
    END;
    IF NOT rejected THEN RAISE EXCEPTION 'dimension enforcement failed'; END IF;
    rejected:=false;
    BEGIN
        PERFORM public.legal_rag_complete_item(run_id,worker,c1,repeat('f',64),7,v);
    EXCEPTION WHEN foreign_key_violation THEN rejected:=true;
    END;
    IF NOT rejected THEN RAISE EXCEPTION 'input hash reference enforcement failed'; END IF;
    -- Constraints must reject a new dangling parent reference, not modify a stored row.
    rejected:=false;
    BEGIN
        UPDATE public.legal_rag_chunks SET parent_context_id='missing-parent' WHERE namespace_id=ns AND chunk_id=c1;
    EXCEPTION WHEN foreign_key_violation THEN rejected:=true;
    END;
    IF NOT rejected THEN RAISE EXCEPTION 'parent FK enforcement failed'; END IF;
    rejected:=false;
    BEGIN
        UPDATE public.legal_rag_chunks SET independent_citation_eligible=true WHERE namespace_id=ns AND chunk_id=c1;
    EXCEPTION WHEN check_violation THEN rejected:=true;
    END;
    IF NOT rejected THEN RAISE EXCEPTION 'citation promotion constraint failed'; END IF;
    result:=public.legal_rag_finish_run(run_id,worker,false);
    IF result->>'status'<>'completed' OR (result->>'request_attempt_reservations')::integer<>2 THEN
        RAISE EXCEPTION 'run accounting or deduplicated event count failed';
    END IF;
    IF result IS DISTINCT FROM public.legal_rag_finish_run(run_id,worker,false) THEN
        RAISE EXCEPTION 'finish retry was not idempotent';
    END IF;
END $$;
RESET ROLE;
DO $$
DECLARE t record; f record;
BEGIN
    FOR t IN SELECT c.oid,c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname='public' AND c.relkind='r' AND c.relname LIKE 'legal_rag_%' LOOP
        IF NOT t.relrowsecurity OR has_table_privilege('anon',t.oid,'SELECT')
            OR has_table_privilege('authenticated',t.oid,'SELECT')
            OR has_table_privilege('anon',t.oid,'INSERT')
            OR has_table_privilege('authenticated',t.oid,'INSERT') THEN
            RAISE EXCEPTION 'RLS/ACL boundary mismatch';
        END IF;
    END LOOP;
    FOR f IN SELECT p.oid,p.prosecdef FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
             WHERE n.nspname='public' AND p.proname LIKE 'legal_rag_%' LOOP
        IF f.prosecdef OR has_function_privilege('anon',f.oid,'EXECUTE')
            OR has_function_privilege('authenticated',f.oid,'EXECUTE') THEN
            RAISE EXCEPTION 'RPC boundary mismatch';
        END IF;
    END LOOP;
END $$;
SET LOCAL ROLE anon;
DO $$
DECLARE denied boolean:=false;
BEGIN
    BEGIN PERFORM * FROM public.legal_rag_chunks;
    EXCEPTION WHEN insufficient_privilege THEN denied:=true; END;
    IF NOT denied THEN RAISE EXCEPTION 'anon read was not denied'; END IF;
END $$;
RESET ROLE;
SET LOCAL ROLE authenticated;
DO $$
DECLARE denied boolean:=false;
BEGIN
    BEGIN PERFORM public.legal_rag_storage_info();
    EXCEPTION WHEN insufficient_privilege THEN denied:=true; END;
    IF NOT denied THEN RAISE EXCEPTION 'authenticated RPC was not denied'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
DO $$
BEGIN
    IF EXISTS(SELECT 1 FROM public.legal_rag_namespaces WHERE namespace_id=repeat('a',64)) THEN
        RAISE EXCEPTION 'synthetic cleanup failed';
    END IF;
END $$;
