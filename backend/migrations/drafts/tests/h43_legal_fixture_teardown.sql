-- LOCAL disposable database ONLY. Deletes only the synthetic H43 rows created by h43_legal_fixture_setup.sql.
\set ON_ERROR_STOP on
begin;
delete from public.legal_rag_embeddings where namespace_id = repeat('a', 64) and chunk_id in (select chunk_id from public.legal_rag_chunks where document_id = 'H43-DOC');
delete from public.legal_rag_chunks where namespace_id = repeat('a', 64) and document_id = 'H43-DOC';
delete from public.legal_rag_documents where namespace_id = repeat('a', 64) and document_id = 'H43-DOC';
delete from public.legal_rag_namespaces where namespace_id = repeat('a', 64) and model_id = 'synthetic';
commit;
