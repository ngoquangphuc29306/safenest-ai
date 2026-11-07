-- LOCAL disposable database ONLY (Phase III-H4.3). COMMITTED synthetic Legal RAG rows so the real RPCs can be called over
-- HTTP: namespace 'a'x64, 2000 random 768-d vectors. Remove with h43_legal_fixture_teardown.sql. Not a benchmark.
\set ON_ERROR_STOP on
begin;
insert into public.legal_rag_namespaces(namespace_id, payload, model_id, dimensions)
values (repeat('a', 64), jsonb_build_object('namespace_id', repeat('a', 64), 'storage_version', 'legal-rag-storage-v1',
        'dataset_kind', 'synthetic', 'usable_input_tokens', 7936, 'model_id', 'synthetic', 'output_dimensionality', 768),
        'synthetic', 768);
insert into public.legal_rag_documents(namespace_id, document_id, source_sha256, source_path, payload)
values (repeat('a', 64), 'H43-DOC', repeat('c', 64), 'synthetic/h43', jsonb_build_object('node_index', '{}'::jsonb));
insert into public.legal_rag_chunks(namespace_id, chunk_id, document_id, source_sha256, scope_id, scope_category, input_sha256,
       indexing_eligible, retrieval_candidate_eligible, independent_citation_eligible, requires_parent_expansion,
       requires_amendment_context, review_required, source_spans, payload)
select repeat('a', 64), md5('h43' || g::text) || md5(g::text || 'h43'), 'H43-DOC', repeat('c', 64), 'main', 'document', repeat('d', 64),
       true, true, false, false, false, false, '[]'::jsonb,
       jsonb_build_object('chunk', jsonb_build_object('source_text', 'Synthetic rental provision dat coc ' || g))
from generate_series(1, 2000) g;
insert into public.legal_rag_embeddings(namespace_id, chunk_id, input_sha256, embedding, token_count)
select c.namespace_id, c.chunk_id, c.input_sha256,
       (select array_agg(random() - 0.5) from generate_series(1, 768) s where c.chunk_id is not null)::extensions.vector(768), 10
from public.legal_rag_chunks c where c.document_id = 'H43-DOC';
commit;
analyze public.legal_rag_embeddings;
