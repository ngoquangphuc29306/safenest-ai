-- Phase 4 candidate lookup. Additive: corpus rows and vectors remain untouched.
BEGIN;

CREATE INDEX legal_rag_chunks_source_fts_idx ON public.legal_rag_chunks
USING gin (to_tsvector('simple'::regconfig, coalesce(payload #>> '{chunk,source_text}', '')))
WHERE retrieval_candidate_eligible;

CREATE INDEX legal_rag_chunks_exact_idx ON public.legal_rag_chunks
(namespace_id, article_number, clause_number, point_label)
WHERE retrieval_candidate_eligible;

CREATE INDEX legal_rag_documents_number_idx ON public.legal_rag_documents
(namespace_id, (payload->'metadata'->>'document_number'));

CREATE FUNCTION public.legal_rag_lexical_search(
    p_namespace_id text, p_namespace jsonb, p_query text, p_limit integer DEFAULT 40,
    p_document_id text DEFAULT NULL, p_scope_category text DEFAULT NULL
) RETURNS TABLE(chunk_id text, document_id text, scope_id text, score real, payload jsonb)
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE terms pg_catalog.tsquery;
BEGIN
    IF (SELECT n.payload-'namespace_id' FROM public.legal_rag_namespaces n
        WHERE n.namespace_id=p_namespace_id) IS DISTINCT FROM p_namespace
       OR p_limit NOT BETWEEN 1 AND 40 OR p_query IS NULL OR length(trim(p_query)) NOT BETWEEN 1 AND 1000 THEN
        RAISE EXCEPTION 'invalid lexical query';
    END IF;
    terms := pg_catalog.plainto_tsquery('simple'::regconfig,p_query);
    IF terms = ''::pg_catalog.tsquery THEN RETURN; END IF;
    RETURN QUERY SELECT c.chunk_id,c.document_id,c.scope_id,
        pg_catalog.ts_rank_cd(to_tsvector('simple'::regconfig,
            coalesce(c.payload #>> '{chunk,source_text}', '')),terms),c.payload
    FROM public.legal_rag_chunks c
    WHERE c.namespace_id=p_namespace_id AND c.retrieval_candidate_eligible
      AND (p_document_id IS NULL OR c.document_id=p_document_id)
      AND (p_scope_category IS NULL OR c.scope_category=p_scope_category)
      AND to_tsvector('simple'::regconfig,
          coalesce(c.payload #>> '{chunk,source_text}', '')) @@ terms
    ORDER BY 4 DESC,c.chunk_id LIMIT p_limit;
END $$;

CREATE FUNCTION public.legal_rag_exact_lookup(
    p_namespace_id text, p_namespace jsonb, p_document_number text DEFAULT NULL,
    p_article_number text DEFAULT NULL, p_clause_number text DEFAULT NULL,
    p_point_label text DEFAULT NULL, p_limit integer DEFAULT 40
) RETURNS TABLE(chunk_id text, document_id text, scope_id text, payload jsonb)
LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
    IF (SELECT n.payload-'namespace_id' FROM public.legal_rag_namespaces n
        WHERE n.namespace_id=p_namespace_id) IS DISTINCT FROM p_namespace
       OR p_limit NOT BETWEEN 1 AND 40
       OR nullif(trim(p_document_number),'') IS NULL AND nullif(trim(p_article_number),'') IS NULL
          AND nullif(trim(p_clause_number),'') IS NULL AND nullif(trim(p_point_label),'') IS NULL
       OR length(coalesce(p_document_number,''))>200 OR length(coalesce(p_article_number,''))>30
       OR length(coalesce(p_clause_number,''))>30 OR length(coalesce(p_point_label,''))>30 THEN
        RAISE EXCEPTION 'invalid exact lookup';
    END IF;
    RETURN QUERY SELECT c.chunk_id,c.document_id,c.scope_id,c.payload
    FROM public.legal_rag_chunks c
    JOIN public.legal_rag_documents d ON d.namespace_id=c.namespace_id
        AND d.document_id=c.document_id AND d.source_sha256=c.source_sha256
    WHERE c.namespace_id=p_namespace_id AND c.retrieval_candidate_eligible
      AND (p_document_number IS NULL OR d.payload->'metadata'->>'document_number'=p_document_number)
      AND (p_article_number IS NULL OR c.article_number=p_article_number)
      AND (p_clause_number IS NULL OR c.clause_number=p_clause_number)
      AND (p_point_label IS NULL OR c.point_label=p_point_label)
    ORDER BY c.document_id,c.scope_id,c.chunk_id LIMIT p_limit;
END $$;

REVOKE ALL ON FUNCTION public.legal_rag_lexical_search(text,jsonb,text,integer,text,text)
    FROM PUBLIC,anon,authenticated;
REVOKE ALL ON FUNCTION public.legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)
    FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.legal_rag_lexical_search(text,jsonb,text,integer,text,text)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)
    TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
