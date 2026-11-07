-- LOCAL disposable database ONLY (Phase III-H4.4). COMMITTED synthetic Legal RAG rows for HTTP verification of 0018:
-- namespace 'a'x64 (1500 chunks) and namespace 'b'x64 (400 chunks), random 768-d vectors, text "NSA/NSB ... dat coc".
-- Remove with h44_legal_fixture_teardown.sql. Not a benchmark.
\set ON_ERROR_STOP on
begin;
insert into public.legal_rag_namespaces(namespace_id, payload, model_id, dimensions)
select ns, jsonb_build_object('namespace_id', ns, 'storage_version', 'legal-rag-storage-v1', 'dataset_kind', 'synthetic',
       'usable_input_tokens', 7936, 'model_id', 'synthetic', 'output_dimensionality', 768), 'synthetic', 768
from (values (repeat('a', 64)), (repeat('b', 64))) v(ns);
insert into public.legal_rag_documents(namespace_id, document_id, source_sha256, source_path, payload)
select ns, 'H44-DOC', repeat('c', 64), 'synthetic/h44', jsonb_build_object('node_index', '{}'::jsonb)
from (values (repeat('a', 64)), (repeat('b', 64))) v(ns);
insert into public.legal_rag_chunks(namespace_id, chunk_id, document_id, source_sha256, scope_id, scope_category, input_sha256,
       indexing_eligible, retrieval_candidate_eligible, independent_citation_eligible, requires_parent_expansion,
       requires_amendment_context, review_required, article_number, source_spans, payload)
select ns, md5(ns || g::text) || md5(g::text || ns), 'H44-DOC', repeat('c', 64), 'main', 'document', repeat('d', 64),
       true, true, false, false, false, false, '1', '[]'::jsonb,
       jsonb_build_object('chunk', jsonb_build_object('source_text', label || ' synthetic rental provision dat coc ' || g))
from (values (repeat('a', 64), 'NSA', 1500), (repeat('b', 64), 'NSB', 400)) v(ns, label, n), generate_series(1, n) g;
insert into public.legal_rag_embeddings(namespace_id, chunk_id, input_sha256, embedding, token_count)
select c.namespace_id, c.chunk_id, c.input_sha256,
       (select array_agg(random() - 0.5) from generate_series(1, 768) s where c.chunk_id is not null)::extensions.vector(768), 10
from public.legal_rag_chunks c where c.document_id = 'H44-DOC';
commit;
analyze public.legal_rag_embeddings; analyze public.legal_rag_chunks;
