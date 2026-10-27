-- DRAFT ONLY. Requires schema/security review and local PostgreSQL + pgvector tests.
-- Do not apply to Supabase until approved; no application startup execution.
-- Proposed successor to 0002; move out of drafts only after approval.
BEGIN;

DO $$
DECLARE
    vector_schema text;
BEGIN
    IF to_regnamespace('safenest_private') IS NULL
       OR to_regclass('public.contracts') IS NULL THEN
        RAISE EXCEPTION 'Apply the approved 0001 and 0002 migrations first';
    END IF;
    IF to_regclass('public.legal_documents') IS NOT NULL
       OR to_regclass('public.legal_chunks') IS NOT NULL
       OR to_regclass('public.legal_chunk_embeddings') IS NOT NULL
       OR to_regclass('public.legal_retrieval_embeddings') IS NOT NULL THEN
        RAISE EXCEPTION 'Legal corpus objects already exist; reconcile schema before applying';
    END IF;
    SELECT n.nspname INTO vector_schema
    FROM pg_catalog.pg_extension e
    JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'vector';
    IF vector_schema IS NOT NULL AND vector_schema <> 'extensions' THEN
        RAISE EXCEPTION 'Existing vector extension is outside extensions; review manually';
    END IF;
END;
$$;

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

CREATE TABLE public.legal_documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_number text NOT NULL CHECK (btrim(document_number) <> ''),
    title text NOT NULL CHECK (btrim(title) <> ''),
    issuing_authority text NOT NULL CHECK (btrim(issuing_authority) <> ''),
    official_source_url text NOT NULL CHECK (official_source_url ~ '^https://[^[:space:]]+$'),
    source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    issued_at date,
    effective_from date,
    effective_until date,
    legal_status text NOT NULL DEFAULT 'draft' CHECK (legal_status IN
        ('draft', 'verified_active', 'amended', 'superseded', 'repealed', 'unverified')),
    corpus_version varchar(50) NOT NULL CHECK (btrim(corpus_version) <> ''),
    verified_by uuid REFERENCES auth.users(id),
    verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_number, issuing_authority, corpus_version),
    UNIQUE (id, corpus_version),
    CHECK (effective_until IS NULL OR effective_from IS NULL OR effective_until >= effective_from),
    CHECK ((verified_by IS NULL) = (verified_at IS NULL)),
    CHECK (legal_status <> 'verified_active' OR verified_by IS NOT NULL)
);

CREATE TABLE public.legal_chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    legal_document_id uuid NOT NULL,
    corpus_version varchar(50) NOT NULL,
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    article_number text CHECK (article_number IS NULL OR btrim(article_number) <> ''),
    clause_number text CHECK (clause_number IS NULL OR btrim(clause_number) <> ''),
    chunk_text text NOT NULL CHECK (btrim(chunk_text) <> ''),
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata) = 'object'),
    search_vector tsvector GENERATED ALWAYS AS
        (to_tsvector('pg_catalog.simple'::regconfig, chunk_text)) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (legal_document_id, corpus_version)
        REFERENCES public.legal_documents (id, corpus_version),
    UNIQUE (legal_document_id, chunk_index),
    UNIQUE (id, corpus_version, content_sha256)
);

CREATE TABLE public.legal_chunk_embeddings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    legal_chunk_id uuid NOT NULL,
    corpus_version varchar(50) NOT NULL,
    chunk_sha256 text NOT NULL,
    embedding extensions.vector(768) NOT NULL,
    embedding_model text NOT NULL CHECK
        (embedding_model = 'bkai-foundation-models/vietnamese-bi-encoder'),
    model_revision text NOT NULL CHECK (model_revision ~ '^[0-9a-f]{40}$'),
    preprocessing_version text NOT NULL CHECK (btrim(preprocessing_version) <> ''),
    segmenter_id text NOT NULL CHECK (btrim(segmenter_id) <> ''),
    segmenter_version text NOT NULL CHECK (btrim(segmenter_version) <> ''),
    input_token_count integer NOT NULL CHECK (input_token_count BETWEEN 1 AND 256),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (legal_chunk_id, corpus_version, chunk_sha256)
        REFERENCES public.legal_chunks (id, corpus_version, content_sha256),
    UNIQUE (legal_chunk_id, model_revision, preprocessing_version),
    -- Proposed L2 normalization policy; ingestion and query must both enforce it.
    CHECK (abs(extensions.vector_norm(embedding) - 1.0) <= 0.001)
);

CREATE INDEX legal_documents_corpus_status_idx
    ON public.legal_documents (corpus_version, legal_status);
CREATE INDEX legal_documents_verifier_idx ON public.legal_documents (verified_by)
    WHERE verified_by IS NOT NULL;
CREATE INDEX legal_chunks_article_idx
    ON public.legal_chunks (legal_document_id, article_number, clause_number);
CREATE INDEX legal_chunks_keyword_idx ON public.legal_chunks USING gin (search_vector);
CREATE INDEX legal_embeddings_pipeline_idx ON public.legal_chunk_embeddings
    (corpus_version, model_revision, preprocessing_version);
-- No ANN index yet. Exact cosine search first; benchmark before proposing partial HNSW.

CREATE FUNCTION safenest_private.guard_legal_document_snapshot() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.legal_status <> 'draft' THEN
            RAISE EXCEPTION 'Only draft legal snapshots may be deleted' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.legal_status <> 'draft' OR NEW.verified_by IS NOT NULL OR NEW.verified_at IS NOT NULL THEN
            RAISE EXCEPTION 'New legal snapshots must start as unverified drafts' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF (to_jsonb(NEW) - ARRAY['legal_status', 'verified_by', 'verified_at', 'updated_at'])
            IS DISTINCT FROM
           (to_jsonb(OLD) - ARRAY['legal_status', 'verified_by', 'verified_at', 'updated_at']) THEN
            RAISE EXCEPTION 'Legal source snapshots are immutable; create a new snapshot'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.legal_status = 'draft' AND OLD.legal_status <> 'draft' THEN
            RAISE EXCEPTION 'Published or unverified snapshots cannot return to draft'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    NEW.updated_at := pg_catalog.now();
    RETURN NEW;
END;
$$;

CREATE FUNCTION safenest_private.guard_legal_corpus_child() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    parent_id uuid;
    parent_status text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'Legal chunks and embeddings are immutable; create new snapshots'
            USING ERRCODE = '23514';
    END IF;
    IF TG_TABLE_NAME = 'legal_chunks' THEN
        IF TG_OP = 'DELETE' THEN
            parent_id := OLD.legal_document_id;
        ELSE
            parent_id := NEW.legal_document_id;
            NEW.content_sha256 := pg_catalog.encode(
                pg_catalog.sha256(pg_catalog.convert_to(NEW.chunk_text, 'UTF8')), 'hex');
        END IF;
    ELSE
        IF TG_OP = 'DELETE' THEN
            SELECT c.legal_document_id INTO STRICT parent_id
            FROM public.legal_chunks c WHERE c.id = OLD.legal_chunk_id;
        ELSE
            SELECT c.legal_document_id INTO STRICT parent_id
            FROM public.legal_chunks c WHERE c.id = NEW.legal_chunk_id;
        END IF;
    END IF;
    -- Serialize child mutations against the parent publication/status update.
    SELECT d.legal_status INTO STRICT parent_status FROM public.legal_documents d
        WHERE d.id = parent_id FOR UPDATE;
    IF parent_status <> 'draft' THEN
        RAISE EXCEPTION 'Only draft legal snapshots accept child changes' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER legal_document_snapshot_guard BEFORE INSERT OR UPDATE OR DELETE
    ON public.legal_documents FOR EACH ROW
    EXECUTE FUNCTION safenest_private.guard_legal_document_snapshot();
CREATE TRIGGER legal_chunk_snapshot_guard BEFORE INSERT OR UPDATE OR DELETE
    ON public.legal_chunks FOR EACH ROW
    EXECUTE FUNCTION safenest_private.guard_legal_corpus_child();
CREATE TRIGGER legal_embedding_snapshot_guard BEFORE INSERT OR UPDATE OR DELETE
    ON public.legal_chunk_embeddings FOR EACH ROW
    EXECUTE FUNCTION safenest_private.guard_legal_corpus_child();

ALTER TABLE public.legal_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.legal_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.legal_chunk_embeddings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.legal_documents, public.legal_chunks, public.legal_chunk_embeddings
    FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION safenest_private.guard_legal_document_snapshot(),
    safenest_private.guard_legal_corpus_child() FROM PUBLIC, anon, authenticated, service_role;

-- Owner-access view intentionally filters base tables before backend consumption.
-- Do not change to security_invoker without redesigning base grants/RLS.
CREATE VIEW public.legal_retrieval_embeddings WITH (security_barrier = true) AS
SELECT d.id AS legal_document_id, d.document_number, d.title, d.issuing_authority,
    d.official_source_url, d.source_sha256, d.issued_at, d.effective_from, d.effective_until,
    c.id AS legal_chunk_id, c.chunk_index, c.article_number, c.clause_number,
    c.chunk_text, c.content_sha256, c.search_vector,
    e.id AS embedding_id, e.corpus_version, e.embedding, e.embedding_model,
    e.model_revision, e.preprocessing_version, e.segmenter_id, e.segmenter_version,
    e.input_token_count
FROM public.legal_documents d
JOIN public.legal_chunks c ON c.legal_document_id = d.id AND c.corpus_version = d.corpus_version
JOIN public.legal_chunk_embeddings e ON e.legal_chunk_id = c.id
    AND e.corpus_version = c.corpus_version AND e.chunk_sha256 = c.content_sha256
WHERE d.legal_status = 'verified_active';

REVOKE ALL ON public.legal_retrieval_embeddings FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.legal_retrieval_embeddings TO service_role;
-- No client policies, curation role, write RPC, private-contract vectors or retrieval RPC.
NOTIFY pgrst, 'reload schema';
COMMIT;
