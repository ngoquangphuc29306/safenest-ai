-- LOCAL disposable database ONLY. Deletes only the synthetic rows created by h44_legal_fixture_setup.sql.
\set ON_ERROR_STOP on
begin;
delete from public.legal_rag_embeddings where chunk_id in (select chunk_id from public.legal_rag_chunks where document_id = 'H44-DOC' and namespace_id in (repeat('a', 64), repeat('b', 64)));
delete from public.legal_rag_chunks where document_id = 'H44-DOC' and namespace_id in (repeat('a', 64), repeat('b', 64));
delete from public.legal_rag_documents where document_id = 'H44-DOC' and namespace_id in (repeat('a', 64), repeat('b', 64));
delete from public.legal_rag_namespaces where model_id = 'synthetic' and namespace_id in (repeat('a', 64), repeat('b', 64));
commit;
