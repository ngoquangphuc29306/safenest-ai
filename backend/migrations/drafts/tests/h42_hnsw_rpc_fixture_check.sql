-- LOCAL disposable database ONLY (never a hosted project). Result summary in docs/backend/AI_INTEGRATION_PHASE3H4_2_LOCAL_DB_VALIDATION.md
-- Phase III-H4.2 HNSW check. SYNTHETIC random vectors on a disposable LOCAL database. Everything rolls back.
-- Not a benchmark: random vectors are not representative of real embeddings and no speed claim is drawn.
\set ON_ERROR_STOP on
\pset pager off
begin;
set local maintenance_work_mem = '512MB';

insert into public.legal_rag_namespaces(namespace_id, payload, model_id, dimensions)
select ns, jsonb_build_object('namespace_id', ns, 'storage_version', 'legal-rag-storage-v1', 'dataset_kind', 'synthetic',
       'usable_input_tokens', 7936, 'model_id', 'synthetic', 'output_dimensionality', 768), 'synthetic', 768
from (values (repeat('a', 64)), (repeat('b', 64))) v(ns);

insert into public.legal_rag_documents(namespace_id, document_id, source_sha256, source_path, payload)
select ns, 'DOC', repeat('c', 64), 'synthetic/h42', jsonb_build_object('node_index', '{}'::jsonb)
from (values (repeat('a', 64)), (repeat('b', 64))) v(ns);

-- Namespace A is the small one (2000 rows, ~6% of the table), B dilutes it (30000 rows). 70% of rows are eligible.
insert into public.legal_rag_chunks(namespace_id, chunk_id, document_id, source_sha256, scope_id, scope_category,
       input_sha256, indexing_eligible, retrieval_candidate_eligible, independent_citation_eligible,
       requires_parent_expansion, requires_amendment_context, review_required, source_spans, payload)
select ns, md5(ns || g::text) || md5(g::text || ns), 'DOC', repeat('c', 64), 'main', 'document', repeat('d', 64),
       true, (g % 10) >= 3, false, false, false, false, '[]'::jsonb, '{}'::jsonb
from (values (repeat('a', 64), 2000), (repeat('b', 64), 30000)) v(ns, n), generate_series(1, n) g;

\echo H42 inserting embeddings (incremental HNSW build)
select clock_timestamp() as t0 \gset
insert into public.legal_rag_embeddings(namespace_id, chunk_id, input_sha256, embedding, token_count)
select c.namespace_id, c.chunk_id, c.input_sha256,
       (select array_agg(random() - 0.5) from generate_series(1, 768) s where c.chunk_id is not null)::extensions.vector(768), 10
from public.legal_rag_chunks c;
select round(extract(epoch from clock_timestamp() - :'t0'::timestamptz)::numeric, 1) as embedding_insert_seconds;
analyze public.legal_rag_embeddings;
analyze public.legal_rag_chunks;

create temp table q as
select g as qid, (select array_agg(random() - 0.5) from generate_series(1, 768) s where g is not null)::extensions.vector(768) as v
from generate_series(1, 10) g;

select 'H42 corpus' k, (select count(*) from public.legal_rag_embeddings where namespace_id = repeat('a', 64)) rows_a,
       (select count(*) from public.legal_rag_embeddings where namespace_id = repeat('b', 64)) rows_b,
       (select count(*) from public.legal_rag_chunks where namespace_id = repeat('a', 64) and retrieval_candidate_eligible) eligible_a,
       (select pg_size_pretty(pg_relation_size('public.legal_rag_embeddings_cosine_hnsw')) ) hnsw_size;

do $$
declare
    ns text := repeat('a', 64); cfg jsonb; qr record; exact_ids text[]; got text[]; k int := 40;
    t timestamptz; ms_exact numeric := 0; ms_rpc numeric := 0; n_exact int := 0; n_rpc int := 0;
    rec_rpc numeric := 0; mode text; ef int; n_dir int; rec_dir numeric; plan text; line text; uses boolean;
begin
    select payload - 'namespace_id' into cfg from public.legal_rag_namespaces where namespace_id = ns;
    -- warm-up
    for qr in select * from q loop
        perform count(*) from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], k, null, null, false);
        perform count(*) from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], k, null, null, true);
    end loop;
    for qr in select * from q order by qid loop
        t := clock_timestamp();
        select array_agg(chunk_id order by distance, chunk_id) into exact_ids
          from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], k, null, null, false);
        ms_exact := ms_exact + extract(epoch from clock_timestamp() - t) * 1000;
        n_exact := n_exact + coalesce(array_length(exact_ids, 1), 0);
        t := clock_timestamp();
        select array_agg(chunk_id) into got from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], k, null, null, true);
        ms_rpc := ms_rpc + extract(epoch from clock_timestamp() - t) * 1000;
        n_rpc := n_rpc + coalesce(array_length(got, 1), 0);
        rec_rpc := rec_rpc + (select count(*) from unnest(coalesce(got, '{}')) x where x = any(exact_ids))::numeric / greatest(array_length(exact_ids, 1), 1);
    end loop;
    raise notice 'H42 RPC exact : avg_results=% avg_ms=% (10 queries, k=%)', round(n_exact / 10.0, 1), round(ms_exact / 10, 2), k;
    raise notice 'H42 RPC hnsw  : avg_results=% avg_ms=% mean_recall=% (iterative_scan=strict_order pinned by the function, ef_search default %)',
        round(n_rpc / 10.0, 1), round(ms_rpc / 10, 2), round(rec_rpc / 10, 3), current_setting('hnsw.ef_search');

    foreach mode in array array['off', 'strict_order', 'relaxed_order'] loop
        foreach ef in array array[40, 200] loop
            n_dir := 0; rec_dir := 0;
            perform set_config('hnsw.iterative_scan', mode, true);
            perform set_config('hnsw.ef_search', ef::text, true);
            for qr in select * from q order by qid loop
                select array_agg(chunk_id order by distance, chunk_id) into exact_ids
                  from public.legal_rag_search(ns, cfg, qr.v::real[]::double precision[], k, null, null, false);
                perform set_config('hnsw.iterative_scan', mode, true);   -- the RPC pins strict_order when approximate
                execute 'select array_agg(chunk_id) from (select c.chunk_id from public.legal_rag_embeddings e join public.legal_rag_chunks c using (namespace_id, chunk_id) where e.namespace_id = $1 and c.retrieval_candidate_eligible order by e.embedding operator(extensions.<=>) $2 limit $3) s'
                    into got using ns, qr.v, k;
                n_dir := n_dir + coalesce(array_length(got, 1), 0);
                rec_dir := rec_dir + (select count(*) from unnest(coalesce(got, '{}')) x where x = any(exact_ids))::numeric / greatest(array_length(exact_ids, 1), 1);
            end loop;
            uses := false;
            for line in execute 'explain (analyze, buffers, costs off, timing off, summary off) select c.chunk_id from public.legal_rag_embeddings e join public.legal_rag_chunks c using (namespace_id, chunk_id) where e.namespace_id = '
                || quote_literal(ns) || ' and c.retrieval_candidate_eligible order by e.embedding operator(extensions.<=>) ' || quote_literal((select v from q where qid = 1)::text) || '::extensions.vector(768) limit 40' loop
                if line like '%legal_rag_embeddings_cosine_hnsw%' then uses := true; end if;
            end loop;
            raise notice 'H42 direct iterative_scan=% ef_search=% : avg_results=% mean_recall=% plan_uses_hnsw_index=%', mode, ef, round(n_dir / 10.0, 1), round(rec_dir / 10, 3), uses;
        end loop;
    end loop;
end $$;

\echo H42 --- exact path plan (MATERIALIZED twin of legal_rag_search exact branch)
select set_config('hnsw.iterative_scan', 'off', true) \gset
explain (analyze, buffers, costs off, timing off, summary on)
with candidates as materialized (
  select c.chunk_id, e.embedding from public.legal_rag_embeddings e join public.legal_rag_chunks c using (namespace_id, chunk_id)
  where e.namespace_id = repeat('a', 64) and c.retrieval_candidate_eligible)
select chunk_id from candidates order by embedding operator(extensions.<=>) (select v from q where qid = 1), chunk_id limit 40;

\echo H42 --- hnsw direct plan, iterative_scan=strict_order ef_search=40
set local hnsw.iterative_scan = 'strict_order';
set local hnsw.ef_search = 40;
explain (analyze, buffers, costs off, timing off, summary on)
select c.chunk_id from public.legal_rag_embeddings e join public.legal_rag_chunks c using (namespace_id, chunk_id)
where e.namespace_id = repeat('a', 64) and c.retrieval_candidate_eligible
order by e.embedding operator(extensions.<=>) (select v from q where qid = 1) limit 40;

\echo H42 --- same query with seq scan disabled (shows whether the index CAN serve it)
set local enable_seqscan = off;
explain (analyze, buffers, costs off, timing off, summary on)
select c.chunk_id from public.legal_rag_embeddings e join public.legal_rag_chunks c using (namespace_id, chunk_id)
where e.namespace_id = repeat('a', 64) and c.retrieval_candidate_eligible
order by e.embedding operator(extensions.<=>) (select v from q where qid = 1) limit 40;
rollback;
