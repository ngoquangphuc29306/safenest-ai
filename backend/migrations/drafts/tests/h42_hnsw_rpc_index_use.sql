-- LOCAL disposable database ONLY (never a hosted project). Result summary in docs/backend/AI_INTEGRATION_PHASE3H4_2_LOCAL_DB_VALIDATION.md
-- H4.2 follow-up: does the RPC's approximate branch ever use the HNSW index, and does namespace filtering starve Top-K?
-- SYNTHETIC random vectors, LOCAL disposable database, everything rolls back. Not a benchmark.
\set ON_ERROR_STOP on
\pset pager off
begin;
insert into public.legal_rag_namespaces(namespace_id, payload, model_id, dimensions)
select ns, jsonb_build_object('namespace_id', ns, 'storage_version', 'legal-rag-storage-v1', 'dataset_kind', 'synthetic',
       'usable_input_tokens', 7936, 'model_id', 'synthetic', 'output_dimensionality', 768), 'synthetic', 768
from (values (repeat('a', 64)), (repeat('b', 64))) v(ns);
insert into public.legal_rag_documents(namespace_id, document_id, source_sha256, source_path, payload)
select ns, 'DOC', repeat('c', 64), 'synthetic/h42', jsonb_build_object('node_index', '{}'::jsonb)
from (values (repeat('a', 64)), (repeat('b', 64))) v(ns);
insert into public.legal_rag_chunks(namespace_id, chunk_id, document_id, source_sha256, scope_id, scope_category,
       input_sha256, indexing_eligible, retrieval_candidate_eligible, independent_citation_eligible,
       requires_parent_expansion, requires_amendment_context, review_required, source_spans, payload)
select ns, md5(ns || g::text) || md5(g::text || ns), 'DOC', repeat('c', 64), 'main', 'document', repeat('d', 64),
       true, true, false, false, false, false, '[]'::jsonb, '{}'::jsonb
from (values (repeat('a', 64), 1000), (repeat('b', 64), 9000)) v(ns, n), generate_series(1, n) g;
insert into public.legal_rag_embeddings(namespace_id, chunk_id, input_sha256, embedding, token_count)
select c.namespace_id, c.chunk_id, c.input_sha256,
       (select array_agg(random() - 0.5) from generate_series(1, 768) s where c.chunk_id is not null)::extensions.vector(768), 10
from public.legal_rag_chunks c;
analyze public.legal_rag_embeddings; analyze public.legal_rag_chunks;
create temp table q as select g as qid,
  (select array_agg(random() - 0.5) from generate_series(1, 768) s where g is not null)::extensions.vector(768) as v
from generate_series(1, 5) g;

do $$
declare ns text := repeat('a', 64); cfg jsonb; qr record; scans0 bigint; scans1 bigint; n int;
begin
    select payload - 'namespace_id' into cfg from public.legal_rag_namespaces where namespace_id = ns;
    scans0 := coalesce(pg_stat_get_xact_numscans('public.legal_rag_embeddings_cosine_hnsw'::regclass), 0);
    for qr in select * from q loop
        perform count(*) from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], 40, null, null, true);
    end loop;
    scans1 := coalesce(pg_stat_get_xact_numscans('public.legal_rag_embeddings_cosine_hnsw'::regclass), 0);
    raise notice 'H42 RPC approximate=true x5 queries: HNSW index scans used = %', scans1 - scans0;
    scans0 := scans1;
    for qr in select * from q loop
        perform count(*) from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], 40, null, null, false);
    end loop;
    raise notice 'H42 RPC approximate=false x5 queries: HNSW index scans used = %',
        coalesce(pg_stat_get_xact_numscans('public.legal_rag_embeddings_cosine_hnsw'::regclass), 0) - scans0;
    -- With the index forced and NO join (embedding table only), count what survives the namespace filter (A = 10% of rows).
    perform set_config('enable_seqscan', 'off', true);
    perform set_config('enable_bitmapscan', 'off', true);
    perform set_config('enable_indexscan', 'on', true);
    for n in select unnest(array[40, 200]) loop
      declare mode text; got int; tot int := 0; used bigint;
      begin
        foreach mode in array array['off', 'strict_order', 'relaxed_order'] loop
            perform set_config('hnsw.iterative_scan', mode, true);
            perform set_config('hnsw.ef_search', n::text, true);
            tot := 0;
            used := coalesce(pg_stat_get_xact_numscans('public.legal_rag_embeddings_cosine_hnsw'::regclass), 0);
            for qr in select * from q loop
                execute 'select count(*) from (select 1 from public.legal_rag_embeddings where namespace_id = $1 order by embedding operator(extensions.<=>) $2 limit 40) s' into got using ns, qr.v;
                tot := tot + got;
            end loop;
            raise notice 'H42 no-join, namespace A = 10%% of rows, index forced: iterative_scan=% ef_search=% -> avg results per query = % (want 40); hnsw scans = %',
                mode, n, round(tot / 5.0, 1), coalesce(pg_stat_get_xact_numscans('public.legal_rag_embeddings_cosine_hnsw'::regclass), 0) - used;
        end loop;
      end;
    end loop;
end $$;
rollback;
