-- Smoke for migration 0016 (lexical search + exact lookup), SYNTHETIC ONLY. NOT YET EXECUTED by anyone: it was written
-- statically in Phase III-H4.1 and must first be run on a disposable LOCAL PostgreSQL that has 0015 and 0016 applied.
-- Owner approval and a project identity preflight are required before it touches any hosted project; never run it on
-- production. Run as the database owner with SET ROLE permission. The whole fixture rolls back.
-- Covers: lexical hit / eligibility filter / document+scope filters / empty result / invalid input, exact lookup hit /
-- empty / invalid input, namespace isolation (two namespaces with identical text), and the ACL/RLS boundary.
BEGIN;
SET LOCAL ROLE service_role;
DO $$
DECLARE
    nss text[]:=ARRAY[repeat('a',64),repeat('9',64)];
    runs text[]:=ARRAY[repeat('b',64),repeat('8',64)];
    oks text[]:=ARRAY[repeat('1',64),repeat('3',64)];       -- retrieval-candidate-eligible chunk per namespace
    offs text[]:=ARRAY[repeat('2',64),repeat('4',64)];      -- same text, search-excluded chunk per namespace
    worker uuid:='00000000-0000-0000-0000-000000000016';
    body text:='Synthetic rental provision. Tiền đặt cọc không hoàn lại. No real legal content.';
    source_hash text; input_hash text; config jsonb; manifest jsonb; doc jsonb; parent jsonb;
    decision jsonb; chunk jsonb; request jsonb; item1 jsonb; item2 jsonb;
    ns text; run_id text; c1 text; c2 text; cfg jsonb; cfg_b jsonb; rejected boolean; n integer; ids text[]; s real;
BEGIN
    FOR i IN 1..2 LOOP
        ns:=nss[i]; run_id:=runs[i]; c1:=oks[i]; c2:=offs[i];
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
            'input_set_sha256',input_hash,'approval_sha256',repeat('c',64),'usable_input_tokens',7936);
        doc:=jsonb_build_object('document_id','SYNTHETIC-ONLY','source_sha256',source_hash,
            'source_path','synthetic/phase3h41','scope_ids',jsonb_build_array('main'),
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
        -- Identical text but excluded from retrieval: proves the eligibility filter.
        item2:=jsonb_set(item1,'{chunk,chunk_id}',to_jsonb(c2));
        item2:=jsonb_set(item2,'{request,chunk_id}',to_jsonb(c2));
        item2:=jsonb_set(item2,'{request,activation_decision,chunk_id}',to_jsonb(c2));
        item2:=jsonb_set(item2,'{request,activation_decision,retrieval_candidate_eligible}','false'::jsonb);
        manifest:=jsonb_build_object('namespace_id',ns,'namespace',config-'namespace_id',
            'destination',jsonb_build_object('host','synthetic.invalid','environment','development'),
            'max_api_requests',4,'max_embedding_tokens',100,
            'items',jsonb_build_array(
                jsonb_build_object('chunk_id',c1,'embedding_text_sha256',input_hash,'chunk_payload_sha256',repeat('d',64),'context_sha256',repeat('e',64)),
                jsonb_build_object('chunk_id',c2,'embedding_text_sha256',input_hash,'chunk_payload_sha256',repeat('d',64),'context_sha256',repeat('e',64))));
        PERFORM public.legal_rag_begin_run(config,manifest,run_id,worker,900);
        PERFORM public.legal_rag_stage_batch(run_id,worker,jsonb_build_array(doc),jsonb_build_array(parent),jsonb_build_array(item1,item2));
    END LOOP;
    cfg:=(SELECT payload-'namespace_id' FROM public.legal_rag_namespaces WHERE namespace_id=nss[1]);
    cfg_b:=(SELECT payload-'namespace_id' FROM public.legal_rag_namespaces WHERE namespace_id=nss[2]);

    -- Lexical search: hit, eligibility filter, namespace isolation, score.
    SELECT array_agg(chunk_id), max(score) INTO ids, s FROM public.legal_rag_lexical_search(nss[1],cfg,'đặt cọc',10);
    IF ids IS DISTINCT FROM ARRAY[oks[1]] OR s IS NULL OR s<=0 THEN
        RAISE EXCEPTION 'lexical search must return only the eligible chunk of its own namespace with a positive score';
    END IF;
    SELECT array_agg(chunk_id) INTO ids FROM public.legal_rag_lexical_search(nss[2],cfg_b,'đặt cọc',10);
    IF ids IS DISTINCT FROM ARRAY[oks[2]] THEN RAISE EXCEPTION 'lexical namespace isolation failed'; END IF;
    -- Document / scope filters.
    SELECT count(*) INTO n FROM public.legal_rag_lexical_search(nss[1],cfg,'đặt cọc',10,'SYNTHETIC-ONLY','document');
    IF n<>1 THEN RAISE EXCEPTION 'lexical filters must keep the matching chunk'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_lexical_search(nss[1],cfg,'đặt cọc',10,'NONEXISTENT',NULL);
    IF n<>0 THEN RAISE EXCEPTION 'lexical document filter failed'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_lexical_search(nss[1],cfg,'đặt cọc',10,NULL,'appendix');
    IF n<>0 THEN RAISE EXCEPTION 'lexical scope filter failed'; END IF;
    -- Empty results are not errors: no matching term, and a query with no searchable term at all.
    SELECT count(*) INTO n FROM public.legal_rag_lexical_search(nss[1],cfg,'zzzunmatched',10);
    IF n<>0 THEN RAISE EXCEPTION 'unmatched lexical query must be empty'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_lexical_search(nss[1],cfg,'!!! ???',10);
    IF n<>0 THEN RAISE EXCEPTION 'a query without searchable terms must be empty, not an error'; END IF;
    -- Invalid input is rejected.
    FOREACH s IN ARRAY ARRAY[0,41]::real[] LOOP
        rejected:=false;
        BEGIN PERFORM * FROM public.legal_rag_lexical_search(nss[1],cfg,'đặt cọc',s::integer);
        EXCEPTION WHEN OTHERS THEN rejected:=true; END;
        IF NOT rejected THEN RAISE EXCEPTION 'lexical limit % was accepted',s; END IF;
    END LOOP;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_lexical_search(nss[1],cfg,'   ',10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'blank lexical query was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_lexical_search(nss[1],cfg,repeat('x',1001),10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'oversized lexical query was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_lexical_search(nss[1],cfg,NULL,10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'NULL lexical query was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_lexical_search(repeat('7',64),cfg,'đặt cọc',10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'unknown namespace was accepted by lexical search'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_lexical_search(nss[1],cfg||'{"model_id":"wrong-model"}','đặt cọc',10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'lexical search accepted a namespace payload that differs from the stored one'; END IF;

    -- Exact lookup: hit, namespace isolation, empty result.
    SELECT array_agg(chunk_id) INTO ids FROM public.legal_rag_exact_lookup(nss[1],cfg,NULL,'1',NULL,NULL,10);
    IF ids IS DISTINCT FROM ARRAY[oks[1]] THEN RAISE EXCEPTION 'exact lookup must return only the eligible chunk'; END IF;
    SELECT array_agg(chunk_id) INTO ids FROM public.legal_rag_exact_lookup(nss[2],cfg_b,NULL,'1',NULL,NULL,10);
    IF ids IS DISTINCT FROM ARRAY[oks[2]] THEN RAISE EXCEPTION 'exact namespace isolation failed'; END IF;
    SELECT count(*) INTO n FROM public.legal_rag_exact_lookup(nss[1],cfg,NULL,'2',NULL,NULL,10);
    IF n<>0 THEN RAISE EXCEPTION 'exact lookup of an absent article must be empty'; END IF;
    -- Invalid input is rejected.
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_exact_lookup(nss[1],cfg,NULL,NULL,NULL,NULL,10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'exact lookup without any selector was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_exact_lookup(nss[1],cfg,NULL,'   ',NULL,NULL,10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'exact lookup with only a blank selector was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_exact_lookup(nss[1],cfg,NULL,repeat('9',31),NULL,NULL,10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'oversized article selector was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_exact_lookup(nss[1],cfg,NULL,'1',NULL,NULL,41);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'exact lookup limit 41 was accepted'; END IF;
    rejected:=false;
    BEGIN PERFORM * FROM public.legal_rag_exact_lookup(repeat('7',64),cfg,NULL,'1',NULL,NULL,10);
    EXCEPTION WHEN OTHERS THEN rejected:=true; END;
    IF NOT rejected THEN RAISE EXCEPTION 'unknown namespace was accepted by exact lookup'; END IF;
END $$;
RESET ROLE;

-- Indexes created by 0016 exist; ACL/RLS boundary for the two functions.
DO $$
DECLARE f text; fn oid;
BEGIN
    IF (SELECT count(*) FROM pg_indexes WHERE schemaname='public' AND indexname IN (
            'legal_rag_chunks_source_fts_idx','legal_rag_chunks_exact_idx','legal_rag_documents_number_idx'))<>3 THEN
        RAISE EXCEPTION 'migration 0016 indexes are missing';
    END IF;
    FOREACH f IN ARRAY ARRAY['legal_rag_lexical_search','legal_rag_exact_lookup'] LOOP
        SELECT p.oid INTO fn FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='public' AND p.proname=f;
        IF fn IS NULL THEN RAISE EXCEPTION '% is missing',f; END IF;
        IF (SELECT prosecdef FROM pg_proc WHERE oid=fn)
           OR has_function_privilege('anon',fn,'EXECUTE') OR has_function_privilege('authenticated',fn,'EXECUTE')
           OR has_function_privilege('public',fn,'EXECUTE') OR NOT has_function_privilege('service_role',fn,'EXECUTE') THEN
            RAISE EXCEPTION 'ACL mismatch for %',f;
        END IF;
    END LOOP;
END $$;
SET LOCAL ROLE anon;
DO $$
DECLARE denied boolean:=false;
BEGIN
    BEGIN PERFORM * FROM public.legal_rag_lexical_search(repeat('a',64),'{}'::jsonb,'x',1);
    EXCEPTION WHEN insufficient_privilege THEN denied:=true; END;
    IF NOT denied THEN RAISE EXCEPTION 'anon lexical search was not denied'; END IF;
END $$;
RESET ROLE;
SET LOCAL ROLE authenticated;
DO $$
DECLARE denied boolean:=false;
BEGIN
    BEGIN PERFORM * FROM public.legal_rag_exact_lookup(repeat('a',64),'{}'::jsonb,NULL,'1',NULL,NULL,1);
    EXCEPTION WHEN insufficient_privilege THEN denied:=true; END;
    IF NOT denied THEN RAISE EXCEPTION 'authenticated exact lookup was not denied'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
DO $$
BEGIN
    IF EXISTS(SELECT 1 FROM public.legal_rag_namespaces WHERE namespace_id IN (repeat('a',64),repeat('9',64))) THEN
        RAISE EXCEPTION 'synthetic cleanup failed';
    END IF;
END $$;
