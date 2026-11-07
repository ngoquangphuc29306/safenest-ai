-- Phase 3C. Apply once only after target/schema preflight. No corpus data is inserted.
-- Independent of the historical BKAI draft; existing application objects are untouched.
BEGIN;
CREATE SCHEMA IF NOT EXISTS extensions;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
               WHERE e.extname='vector' AND n.nspname <> 'extensions') THEN
        RAISE EXCEPTION 'vector extension schema mismatch';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='public' AND c.relname LIKE 'legal_rag_%') THEN
        RAISE EXCEPTION 'legal_rag objects already exist; inspect migration history';
    END IF;
END $$;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
DO $$
DECLARE v text;
BEGIN
    SELECT extversion INTO v FROM pg_extension WHERE extname='vector';
    IF string_to_array(v, '.')::int[] < ARRAY[0,8,0] THEN
        RAISE EXCEPTION 'pgvector >= 0.8.0 required; extension upgrade needs separate approval';
    END IF;
END $$;

CREATE TABLE public.legal_rag_namespaces (
    namespace_id text PRIMARY KEY CHECK (namespace_id ~ '^[a-f0-9]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
    model_id text NOT NULL,
    dimensions integer NOT NULL CHECK (dimensions=768),
    lease_worker uuid,
    lease_run_id text,
    lease_until timestamptz,
    lease_seconds integer NOT NULL DEFAULT 900 CHECK (lease_seconds BETWEEN 300 AND 3600),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (payload->>'storage_version'='legal-rag-storage-v1'),
    CHECK (payload->>'dataset_kind' IN ('corpus','synthetic')),
    CHECK ((payload->>'usable_input_tokens')::integer BETWEEN 1 AND 8192)
);
CREATE TABLE public.legal_rag_documents (
    namespace_id text NOT NULL REFERENCES public.legal_rag_namespaces(namespace_id),
    document_id text NOT NULL,
    source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[a-f0-9]{64}$'),
    source_path text NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload->'node_index')='object'),
    PRIMARY KEY (namespace_id, document_id, source_sha256)
);
CREATE TABLE public.legal_rag_contexts (
    namespace_id text NOT NULL,
    context_id text NOT NULL,
    document_id text NOT NULL,
    source_sha256 text NOT NULL,
    scope_id text NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (namespace_id, context_id),
    UNIQUE (namespace_id, context_id, document_id, source_sha256, scope_id),
    FOREIGN KEY (namespace_id, document_id, source_sha256)
        REFERENCES public.legal_rag_documents(namespace_id, document_id, source_sha256)
);
CREATE TABLE public.legal_rag_chunks (
    namespace_id text NOT NULL,
    chunk_id text NOT NULL CHECK (chunk_id ~ '^[a-f0-9]{64}$'),
    document_id text NOT NULL,
    source_sha256 text NOT NULL,
    scope_id text NOT NULL,
    scope_category text NOT NULL,
    parent_context_id text,
    article_number text,
    clause_number text,
    point_label text,
    input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[a-f0-9]{64}$'),
    indexing_eligible boolean NOT NULL,
    retrieval_candidate_eligible boolean NOT NULL,
    independent_citation_eligible boolean NOT NULL,
    requires_parent_expansion boolean NOT NULL,
    requires_amendment_context boolean NOT NULL,
    review_required boolean NOT NULL,
    source_spans jsonb NOT NULL CHECK (jsonb_typeof(source_spans)='array'),
    payload jsonb NOT NULL,
    PRIMARY KEY (namespace_id, chunk_id),
    UNIQUE (namespace_id, chunk_id, input_sha256),
    FOREIGN KEY (namespace_id, document_id, source_sha256)
        REFERENCES public.legal_rag_documents(namespace_id, document_id, source_sha256),
    FOREIGN KEY (namespace_id, parent_context_id, document_id, source_sha256, scope_id)
        REFERENCES public.legal_rag_contexts(namespace_id, context_id, document_id, source_sha256, scope_id),
    CHECK (NOT requires_parent_expansion OR parent_context_id IS NOT NULL),
    CHECK (NOT independent_citation_eligible OR
           (NOT requires_parent_expansion AND NOT requires_amendment_context AND NOT review_required))
);
CREATE INDEX legal_rag_chunks_filter_idx
    ON public.legal_rag_chunks(namespace_id, document_id, scope_category)
    WHERE retrieval_candidate_eligible;
CREATE INDEX legal_rag_chunks_parent_idx ON public.legal_rag_chunks(namespace_id, parent_context_id)
    WHERE parent_context_id IS NOT NULL;
CREATE TABLE public.legal_rag_embeddings (
    namespace_id text NOT NULL,
    chunk_id text NOT NULL,
    input_sha256 text NOT NULL,
    embedding extensions.vector(768) NOT NULL CHECK (extensions.vector_norm(embedding)>0),
    token_count integer NOT NULL CHECK (token_count BETWEEN 0 AND 8192),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (namespace_id, chunk_id, input_sha256),
    FOREIGN KEY (namespace_id, chunk_id, input_sha256)
        REFERENCES public.legal_rag_chunks(namespace_id, chunk_id, input_sha256)
);
CREATE INDEX legal_rag_embeddings_cosine_hnsw ON public.legal_rag_embeddings
    USING hnsw (embedding extensions.vector_cosine_ops);
CREATE TABLE public.legal_rag_ingestion_runs (
    run_id text PRIMARY KEY CHECK (run_id ~ '^[a-f0-9]{64}$'),
    namespace_id text NOT NULL REFERENCES public.legal_rag_namespaces(namespace_id),
    manifest jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('running','completed','partial','cancelled')),
    summary jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, namespace_id)
);
CREATE INDEX legal_rag_runs_namespace_idx ON public.legal_rag_ingestion_runs(namespace_id, status);
CREATE TABLE public.legal_rag_ingestion_items (
    run_id text NOT NULL,
    namespace_id text NOT NULL,
    chunk_id text NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','token_counted','embedded','skipped','failed','blocked')),
    token_count integer CHECK (token_count>=0),
    error_code text CHECK (error_code ~ '^[A-Z0-9_]{1,100}$'),
    request_events jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, chunk_id),
    FOREIGN KEY (run_id, namespace_id) REFERENCES public.legal_rag_ingestion_runs(run_id, namespace_id),
    FOREIGN KEY (namespace_id, chunk_id) REFERENCES public.legal_rag_chunks(namespace_id, chunk_id)
);
CREATE INDEX legal_rag_items_chunk_idx ON public.legal_rag_ingestion_items(namespace_id, chunk_id);

CREATE FUNCTION public.legal_rag_storage_info() RETURNS jsonb
LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$
    SELECT jsonb_build_object('storage_version','legal-rag-storage-v1',
        'vector_version',(SELECT extversion FROM pg_extension WHERE extname='vector'),
        'dimensions',768);
$$;

CREATE FUNCTION public.legal_rag_assert_lease(p_run_id text, p_worker_id uuid) RETURNS text
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE ns text;
BEGIN
    UPDATE public.legal_rag_namespaces SET
        lease_until=clock_timestamp()+make_interval(secs=>lease_seconds)
    WHERE lease_run_id=p_run_id AND lease_worker=p_worker_id AND lease_until>clock_timestamp()
    RETURNING namespace_id INTO ns;
    IF ns IS NULL THEN RAISE EXCEPTION 'lease lost' USING ERRCODE='55000'; END IF;
    RETURN ns;
END $$;

CREATE FUNCTION public.legal_rag_begin_run(
    p_namespace jsonb, p_manifest jsonb, p_run_id text, p_worker_id uuid, p_lease_seconds integer
) RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE ns text:=p_namespace->>'namespace_id'; existing public.legal_rag_namespaces;
BEGIN
    IF p_namespace-'namespace_id' IS DISTINCT FROM p_manifest->'namespace'
       OR ns IS DISTINCT FROM p_manifest->>'namespace_id'
       OR jsonb_array_length(p_manifest->'items') < 1
       OR p_lease_seconds NOT BETWEEN 300 AND 3600 THEN
        RAISE EXCEPTION 'invalid namespace manifest';
    END IF;
    INSERT INTO public.legal_rag_namespaces(namespace_id,payload,model_id,dimensions)
    VALUES(ns,p_namespace,p_namespace->>'model_id',(p_namespace->>'output_dimensionality')::integer)
    ON CONFLICT DO NOTHING;
    SELECT * INTO existing FROM public.legal_rag_namespaces WHERE namespace_id=ns FOR UPDATE;
    IF existing.payload IS DISTINCT FROM p_namespace THEN RAISE EXCEPTION 'immutable namespace mismatch'; END IF;
    IF existing.lease_until>clock_timestamp() AND
       (existing.lease_worker IS DISTINCT FROM p_worker_id OR existing.lease_run_id IS DISTINCT FROM p_run_id) THEN
        RAISE EXCEPTION 'namespace busy' USING ERRCODE='55000';
    END IF;
    INSERT INTO public.legal_rag_ingestion_runs(run_id,namespace_id,manifest,status)
    VALUES(p_run_id,ns,p_manifest,'running') ON CONFLICT DO NOTHING;
    IF (SELECT manifest FROM public.legal_rag_ingestion_runs WHERE run_id=p_run_id) IS DISTINCT FROM p_manifest THEN
        RAISE EXCEPTION 'immutable manifest mismatch';
    END IF;
    UPDATE public.legal_rag_ingestion_runs SET status='running',summary=NULL,updated_at=now() WHERE run_id=p_run_id;
    UPDATE public.legal_rag_namespaces SET lease_worker=p_worker_id,lease_run_id=p_run_id,
        lease_seconds=p_lease_seconds,lease_until=clock_timestamp()+make_interval(secs=>p_lease_seconds)
    WHERE namespace_id=ns;
END $$;

CREATE FUNCTION public.legal_rag_stage_batch(
    p_run_id text,p_worker_id uuid,p_documents jsonb,p_contexts jsonb,p_items jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE ns text; d jsonb; ctx jsonb; item jsonb; c jsonb; r jsonb; a jsonb;
        node_id text; source_doc jsonb; expected jsonb; answer jsonb:='{}'; state jsonb; config jsonb;
BEGIN
    ns:=public.legal_rag_assert_lease(p_run_id,p_worker_id);
    SELECT payload INTO config FROM public.legal_rag_namespaces WHERE namespace_id=ns;
    IF jsonb_array_length(p_items) NOT BETWEEN 1 AND 20 THEN RAISE EXCEPTION 'invalid batch size'; END IF;
    FOR d IN SELECT value FROM jsonb_array_elements(p_documents) LOOP
        INSERT INTO public.legal_rag_documents VALUES(ns,d->>'document_id',d->>'source_sha256',d->>'source_path',d)
        ON CONFLICT DO NOTHING;
        IF (SELECT payload FROM public.legal_rag_documents WHERE namespace_id=ns
            AND document_id=d->>'document_id' AND source_sha256=d->>'source_sha256') IS DISTINCT FROM d THEN
            RAISE EXCEPTION 'immutable document mismatch';
        END IF;
    END LOOP;
    FOR ctx IN SELECT value FROM jsonb_array_elements(p_contexts) LOOP
        INSERT INTO public.legal_rag_contexts VALUES(ns,ctx->>'parent_context_id',ctx->>'document_id',
            ctx->>'source_sha256',ctx->>'scope_id',ctx) ON CONFLICT DO NOTHING;
        IF (SELECT payload FROM public.legal_rag_contexts WHERE namespace_id=ns
            AND context_id=ctx->>'parent_context_id') IS DISTINCT FROM ctx THEN
            RAISE EXCEPTION 'immutable context mismatch';
        END IF;
    END LOOP;
    FOR item IN SELECT value FROM jsonb_array_elements(p_items) LOOP
        c:=item->'chunk'; r:=item->'request'; a:=r->'activation_decision';
        SELECT value INTO expected FROM public.legal_rag_ingestion_runs run,
            LATERAL jsonb_array_elements(run.manifest->'items')
            WHERE run.run_id=p_run_id AND value->>'chunk_id'=c->>'chunk_id';
        IF expected IS NULL OR expected->>'embedding_text_sha256' IS DISTINCT FROM r->>'embedding_text_sha256'
           OR r->>'model_id' IS DISTINCT FROM config->>'model_id'
           OR r->>'model_revision' IS DISTINCT FROM config->>'model_revision'
           OR r->>'output_dimensionality' IS DISTINCT FROM config->>'output_dimensionality'
           OR r->>'input_policy_version' IS DISTINCT FROM config->>'input_policy_version'
           OR a->>'policy_version' IS DISTINCT FROM config->>'eligibility_policy_version'
           OR a->>'approval_sha256' IS DISTINCT FROM config->>'approval_sha256'
           OR expected->>'chunk_payload_sha256' IS DISTINCT FROM a->>'chunk_payload_sha256'
           OR expected->>'context_sha256' IS DISTINCT FROM a->>'context_sha256'
           OR (a->>'indexing_eligible')::boolean IS DISTINCT FROM true
           OR a->>'chunk_id' IS DISTINCT FROM c->>'chunk_id'
           OR c->>'source_sha256' IS DISTINCT FROM r->>'source_sha256'
           OR c->>'document_id' IS DISTINCT FROM r->>'document_id'
           OR c->>'scope_id' IS DISTINCT FROM r->>'scope_id'
           OR c->'source_spans' IS DISTINCT FROM r->'source_spans'
           OR c->>'source_text' IS DISTINCT FROM r->>'source_text'
           OR encode(sha256(convert_to(r->>'embedding_text','UTF8')),'hex') IS DISTINCT FROM r->>'embedding_text_sha256'
           OR encode(sha256(convert_to(c->>'source_text','UTF8')),'hex') IS DISTINCT FROM a->>'source_text_sha256' THEN
            RAISE EXCEPTION 'source or manifest evidence mismatch';
        END IF;
        SELECT payload INTO source_doc FROM public.legal_rag_documents
            WHERE namespace_id=ns AND document_id=c->>'document_id' AND source_sha256=c->>'source_sha256';
        IF source_doc IS NULL OR NOT (source_doc->'scope_ids' ? (c->>'scope_id')) THEN
            RAISE EXCEPTION 'missing document scope';
        END IF;
        FOR node_id IN SELECT jsonb_array_elements_text(c->'source_node_ids') LOOP
            IF source_doc->'node_index'->node_id->>'scope_id' IS DISTINCT FROM c->>'scope_id' THEN
                RAISE EXCEPTION 'invalid source node';
            END IF;
        END LOOP;
        FOR node_id IN SELECT jsonb_array_elements_text((c->'context_parent_ids')||(c->'amendment_context_node_ids')) LOOP
            IF NOT (source_doc->'node_index' ? node_id) THEN RAISE EXCEPTION 'invalid context node'; END IF;
        END LOOP;
        INSERT INTO public.legal_rag_chunks VALUES (
            ns,c->>'chunk_id',c->>'document_id',c->>'source_sha256',c->>'scope_id',c->>'scope_category',
            c->>'parent_context_id',c->>'article_number',c->>'clause_number',c->>'point_label',r->>'embedding_text_sha256',
            (a->>'indexing_eligible')::boolean,(a->>'retrieval_candidate_eligible')::boolean,
            (a->>'independent_citation_eligible')::boolean,(a->>'requires_parent_expansion')::boolean,
            (a->>'requires_amendment_context')::boolean,(a->>'review_required')::boolean,c->'source_spans',item
        ) ON CONFLICT DO NOTHING;
        IF (SELECT payload FROM public.legal_rag_chunks WHERE namespace_id=ns AND chunk_id=c->>'chunk_id') IS DISTINCT FROM item THEN
            RAISE EXCEPTION 'immutable chunk mismatch; create a new input namespace';
        END IF;
        INSERT INTO public.legal_rag_ingestion_items(run_id,namespace_id,chunk_id)
            VALUES(p_run_id,ns,c->>'chunk_id') ON CONFLICT DO NOTHING;
        IF EXISTS (SELECT 1 FROM public.legal_rag_embeddings WHERE namespace_id=ns
                   AND chunk_id=c->>'chunk_id' AND input_sha256=r->>'embedding_text_sha256') THEN
            UPDATE public.legal_rag_ingestion_items SET status='skipped',updated_at=now()
            WHERE run_id=p_run_id AND chunk_id=c->>'chunk_id' AND status<>'embedded';
        END IF;
        SELECT jsonb_build_object('status',status,'token_count',token_count) INTO state
            FROM public.legal_rag_ingestion_items WHERE run_id=p_run_id AND chunk_id=c->>'chunk_id';
        answer:=answer||jsonb_build_object(c->>'chunk_id',state);
    END LOOP;
    RETURN answer;
END $$;

CREATE FUNCTION public.legal_rag_record_progress(p_run_id text,p_worker_id uuid,p_chunk_id text,p_update jsonb)
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE ns text; item public.legal_rag_ingestion_items; event jsonb; attempts bigint; tokens bigint; manifest jsonb;
BEGIN
    ns:=public.legal_rag_assert_lease(p_run_id,p_worker_id);
    SELECT * INTO STRICT item FROM public.legal_rag_ingestion_items WHERE run_id=p_run_id AND chunk_id=p_chunk_id FOR UPDATE;
    IF p_update ? 'event_id' THEN
        event:=p_update-'event_id';
        IF p_update->>'operation' NOT IN ('count_tokens','embedding')
           OR (p_update->>'embedding_tokens_upper_bound')::bigint<0 THEN RAISE EXCEPTION 'invalid request event'; END IF;
        IF item.request_events ? (p_update->>'event_id') THEN
            IF item.request_events->(p_update->>'event_id') IS DISTINCT FROM event THEN RAISE EXCEPTION 'event conflict'; END IF;
            RETURN;
        END IF;
        IF p_update->>'operation'='embedding' AND (item.token_count IS NULL
            OR item.token_count IS DISTINCT FROM (p_update->>'embedding_tokens_upper_bound')::integer) THEN
            RAISE EXCEPTION 'verified token checkpoint required';
        END IF;
        SELECT count(*),coalesce(sum((e.value->>'embedding_tokens_upper_bound')::bigint),0) INTO attempts,tokens
        FROM public.legal_rag_ingestion_items i CROSS JOIN LATERAL jsonb_each(i.request_events) e WHERE i.run_id=p_run_id;
        SELECT r.manifest INTO manifest FROM public.legal_rag_ingestion_runs r WHERE r.run_id=p_run_id;
        IF attempts+1>(manifest->>'max_api_requests')::bigint OR
           tokens+(p_update->>'embedding_tokens_upper_bound')::bigint>(manifest->>'max_embedding_tokens')::bigint THEN
            RAISE EXCEPTION 'request budget exhausted' USING ERRCODE='54000';
        END IF;
        UPDATE public.legal_rag_ingestion_items SET request_events=request_events||jsonb_build_object(p_update->>'event_id',event),updated_at=now()
            WHERE run_id=p_run_id AND chunk_id=p_chunk_id;
    ELSE
        IF p_update->>'status' NOT IN ('token_counted','failed','blocked') THEN RAISE EXCEPTION 'invalid progress status'; END IF;
        IF item.token_count IS NOT NULL AND p_update ? 'token_count'
           AND item.token_count IS DISTINCT FROM (p_update->>'token_count')::integer THEN
            RAISE EXCEPTION 'token count checkpoint conflict';
        END IF;
        UPDATE public.legal_rag_ingestion_items SET status=p_update->>'status',
            token_count=coalesce((p_update->>'token_count')::integer,token_count),
            error_code=p_update->>'error_code',updated_at=now() WHERE run_id=p_run_id AND chunk_id=p_chunk_id;
    END IF;
END $$;

CREATE FUNCTION public.legal_rag_complete_item(p_run_id text,p_worker_id uuid,p_chunk_id text,
    p_input_sha256 text,p_token_count integer,p_vector double precision[])
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE ns text; budget integer; checkpoint integer; v extensions.vector(768);
BEGIN
    ns:=public.legal_rag_assert_lease(p_run_id,p_worker_id);
    SELECT (payload->>'usable_input_tokens')::integer INTO budget FROM public.legal_rag_namespaces WHERE namespace_id=ns;
    SELECT token_count INTO checkpoint FROM public.legal_rag_ingestion_items WHERE run_id=p_run_id AND chunk_id=p_chunk_id;
    IF checkpoint IS DISTINCT FROM p_token_count OR p_token_count IS NULL OR p_token_count NOT BETWEEN 0 AND budget
       OR array_length(p_vector,1) IS DISTINCT FROM 768 THEN RAISE EXCEPTION 'invalid embedding checkpoint'; END IF;
    v:=p_vector::extensions.vector(768);
    INSERT INTO public.legal_rag_embeddings VALUES(ns,p_chunk_id,p_input_sha256,v,p_token_count,now()) ON CONFLICT DO NOTHING;
    UPDATE public.legal_rag_ingestion_items SET status='embedded',error_code=NULL,updated_at=now()
        WHERE run_id=p_run_id AND chunk_id=p_chunk_id;
END $$;

CREATE FUNCTION public.legal_rag_finish_run(p_run_id text,p_worker_id uuid,p_cancelled boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE ns text; answer jsonb; total integer; completed integer; final_status text; previous jsonb;
BEGIN
    SELECT summary INTO previous FROM public.legal_rag_ingestion_runs WHERE run_id=p_run_id;
    IF previous IS NOT NULL THEN RETURN previous; END IF;
    ns:=public.legal_rag_assert_lease(p_run_id,p_worker_id);
    SELECT jsonb_array_length(manifest->'items') INTO total FROM public.legal_rag_ingestion_runs WHERE run_id=p_run_id;
    SELECT count(*) FILTER (WHERE status IN ('embedded','skipped')) INTO completed
        FROM public.legal_rag_ingestion_items WHERE run_id=p_run_id;
    final_status:=CASE WHEN p_cancelled THEN 'cancelled' WHEN completed=total THEN 'completed' ELSE 'partial' END;
    SELECT jsonb_build_object('run_id',p_run_id,'namespace_id',ns,'status',final_status,'selected',total,
        'completed',completed,'blocked',count(*) FILTER (WHERE status='blocked'),
        'failed',count(*) FILTER (WHERE status='failed')) INTO answer
        FROM public.legal_rag_ingestion_items WHERE run_id=p_run_id;
    SELECT answer||jsonb_build_object('request_attempt_reservations',count(*),
        'embedding_tokens_upper_bound',coalesce(sum((e.value->>'embedding_tokens_upper_bound')::bigint),0)) INTO answer
        FROM public.legal_rag_ingestion_items i CROSS JOIN LATERAL jsonb_each(i.request_events) e WHERE i.run_id=p_run_id;
    UPDATE public.legal_rag_ingestion_runs SET status=final_status,summary=answer,updated_at=now() WHERE run_id=p_run_id;
    UPDATE public.legal_rag_namespaces SET lease_worker=NULL,lease_run_id=NULL,lease_until=NULL WHERE namespace_id=ns;
    RETURN answer;
END $$;

CREATE FUNCTION public.legal_rag_search(p_namespace_id text,p_namespace jsonb,p_query double precision[],
    p_limit integer DEFAULT 10,p_document_id text DEFAULT NULL,p_scope_category text DEFAULT NULL,p_approximate boolean DEFAULT false)
RETURNS TABLE(chunk_id text,document_id text,scope_id text,distance double precision,payload jsonb)
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE q extensions.vector(768);
BEGIN
    IF (SELECT n.payload-'namespace_id' FROM public.legal_rag_namespaces n WHERE n.namespace_id=p_namespace_id)
        IS DISTINCT FROM p_namespace OR array_length(p_query,1) IS DISTINCT FROM 768 OR p_limit NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'query namespace or dimension mismatch';
    END IF;
    q:=p_query::extensions.vector(768);
    IF extensions.vector_norm(q)=0 THEN RAISE EXCEPTION 'zero query vector'; END IF;
    IF p_approximate THEN
        PERFORM set_config('hnsw.iterative_scan','strict_order',true);
        RETURN QUERY SELECT c.chunk_id,c.document_id,c.scope_id,
            e.embedding OPERATOR(extensions.<=>) q,c.payload
        FROM public.legal_rag_embeddings e JOIN public.legal_rag_chunks c USING(namespace_id,chunk_id)
        WHERE e.namespace_id=p_namespace_id AND c.retrieval_candidate_eligible
            AND (p_document_id IS NULL OR c.document_id=p_document_id)
            AND (p_scope_category IS NULL OR c.scope_category=p_scope_category)
        ORDER BY e.embedding OPERATOR(extensions.<=>) q LIMIT p_limit;
    ELSE
        -- Materialize namespace/filter matches first: exact search cannot lose candidates to ANN filtering.
        RETURN QUERY WITH candidates AS MATERIALIZED (
            SELECT c.chunk_id,c.document_id,c.scope_id,e.embedding,c.payload
            FROM public.legal_rag_embeddings e JOIN public.legal_rag_chunks c USING(namespace_id,chunk_id)
            WHERE e.namespace_id=p_namespace_id AND c.retrieval_candidate_eligible
              AND (p_document_id IS NULL OR c.document_id=p_document_id)
              AND (p_scope_category IS NULL OR c.scope_category=p_scope_category)
        ) SELECT x.chunk_id,x.document_id,x.scope_id,x.embedding OPERATOR(extensions.<=>) q,x.payload
          FROM candidates x ORDER BY x.embedding OPERATOR(extensions.<=>) q,x.chunk_id LIMIT p_limit;
    END IF;
END $$;

-- No browser grants or policies. service_role is trusted backend infrastructure, never a user session.
DO $$
DECLARE obj record;
BEGIN
    FOR obj IN SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'legal_rag_%' LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',obj.tablename);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,anon,authenticated',obj.tablename);
        EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON public.%I TO service_role',obj.tablename);
    END LOOP;
    FOR obj IN SELECT p.oid::regprocedure AS signature FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
               WHERE n.nspname='public' AND p.proname LIKE 'legal_rag_%' LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC,anon,authenticated',obj.signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO service_role',obj.signature);
    END LOOP;
END $$;
NOTIFY pgrst,'reload schema';
COMMIT;
