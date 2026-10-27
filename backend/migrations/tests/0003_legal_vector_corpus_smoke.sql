-- ONLY disposable LOCAL Supabase/PostgreSQL with 0001, 0002 and draft 0003 applied.
-- Never use on hosted dev/production. Synthetic auth identity; ALL fixtures roll back.
-- Requires empty application/Auth tables, database owner with CREATEROLE, no parallel runs.
-- Run the WHOLE file, in a fresh psql session, without --single-transaction:
-- psql -X --set ON_ERROR_STOP=1 --dbname <LOCAL_CONNECTION> \
--   --command "SET safenest.test_environment = 'disposable_local';" --file <this file>
-- The opt-in is operator confirmation, NOT automatic detection of a local server.
-- ACL denial, RLS row filtering and view filtering are tested independently below.
BEGIN;

DO $$
DECLARE
    relation_name text;
BEGIN
    IF current_setting('safenest.test_environment', true) IS DISTINCT FROM 'disposable_local' THEN
        RAISE EXCEPTION 'Explicit disposable_local opt-in is required';
    END IF;
    IF current_user <> session_user OR NOT EXISTS (SELECT 1 FROM pg_roles
        WHERE rolname = current_user AND (rolcreaterole OR rolsuper)) THEN
        RAISE EXCEPTION 'Use a fresh owner connection with CREATEROLE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'safenest_vector_rls_probe') THEN
        RAISE EXCEPTION 'Probe role already exists; do not reuse or modify it';
    END IF;
    FOREACH relation_name IN ARRAY ARRAY[
        'public.legal_documents', 'public.legal_chunks', 'public.legal_chunk_embeddings']
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_class
            WHERE oid = relation_name::regclass AND relkind = 'r'
                AND relowner = current_user::regrole AND relrowsecurity) THEN
            RAISE EXCEPTION 'Expected owner-controlled table with RLS: %', relation_name;
        END IF;
        IF EXISTS (SELECT 1 FROM pg_policy WHERE polrelid = relation_name::regclass) THEN
            RAISE EXCEPTION 'Expected default-deny RLS without policies: %', relation_name;
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM auth.users)
        OR EXISTS (SELECT 1 FROM public.contracts) OR EXISTS (SELECT 1 FROM public.listings)
        OR EXISTS (SELECT 1 FROM public.legal_documents) OR EXISTS (SELECT 1 FROM public.legal_chunks)
        OR EXISTS (SELECT 1 FROM public.legal_chunk_embeddings) THEN
        RAISE EXCEPTION 'Requires a fresh disposable database; existing data must not be touched';
    END IF;
END;
$$;

CREATE FUNCTION pg_temp.expect_legal_error(statement text, expected_state text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE = expected_state THEN RETURN; END IF;
        RAISE;
    END;
    RAISE EXCEPTION 'Expected SQLSTATE %, statement succeeded', expected_state;
END;
$$;
-- The current session's temp namespace has implicit USAGE even after SET ROLE.
-- Its bootstrap-superuser owner does not imply this owner/CREATEROLE runner can GRANT on it.
-- Avoid that unnecessary schema GRANT (which can warn); retain explicit helper EXECUTE.
GRANT EXECUTE ON FUNCTION pg_temp.expect_legal_error(text, text) TO service_role, anon, authenticated;

-- ACL checks: permission denial is distinct from RLS returning zero rows.
DO $$
DECLARE
    role_name text;
    relation_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
        IF NOT has_schema_privilege(role_name, pg_my_temp_schema(), 'USAGE')
            OR NOT has_function_privilege(role_name,
                'pg_temp.expect_legal_error(text,text)', 'EXECUTE') THEN
            RAISE EXCEPTION 'Assertion helper must remain accessible to %', role_name;
        END IF;
        FOREACH relation_name IN ARRAY ARRAY[
            'public.legal_documents', 'public.legal_chunks', 'public.legal_chunk_embeddings']
        LOOP
            IF has_table_privilege(role_name, relation_name,
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                OR has_any_column_privilege(role_name, relation_name, 'SELECT,INSERT,UPDATE,REFERENCES') THEN
                RAISE EXCEPTION 'Unexpected base-table ACL for % on %', role_name, relation_name;
            END IF;
        END LOOP;
        IF has_table_privilege(role_name, 'public.legal_retrieval_embeddings', 'SELECT')
            IS DISTINCT FROM (role_name = 'service_role') THEN
            RAISE EXCEPTION 'Unexpected retrieval view SELECT privilege for %', role_name;
        END IF;
        IF has_table_privilege(role_name, 'public.legal_retrieval_embeddings',
            'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN
            RAISE EXCEPTION 'Retrieval view must be read-only for %', role_name;
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
        WHERE c.oid IN ('public.legal_documents'::regclass, 'public.legal_chunks'::regclass,
            'public.legal_chunk_embeddings'::regclass, 'public.legal_retrieval_embeddings'::regclass)
            AND a.grantee = 0) THEN
        RAISE EXCEPTION 'PUBLIC must not have legal table/view privileges';
    END IF;
END;
$$;

-- Column ACLs are independent of RLS/view row filtering: even an empty SELECT needs permission.
-- PUBLIC is a pseudo-role: inspect grantee OID 0, never SET ROLE PUBLIC.
DO $$
DECLARE
    column_row record;
    role_name text;
    view_oid oid := 'public.legal_retrieval_embeddings'::regclass;
BEGIN
    FOR column_row IN SELECT attnum, attname, attacl FROM pg_attribute
        WHERE attrelid = view_oid AND attnum > 0 AND NOT attisdropped
        ORDER BY attnum
    LOOP
        IF EXISTS (SELECT 1 FROM aclexplode(column_row.attacl) acl
            WHERE acl.grantee = 0 AND acl.privilege_type = 'SELECT') THEN
            RAISE EXCEPTION 'PUBLIC must not read retrieval column %', column_row.attname;
        END IF;
        FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
            -- Explicit column grants to the role or a currently inherited role must not bypass the ban.
            -- USAGE follows effective inheritance, rather than mere SET ROLE membership.
            IF role_name <> 'service_role' AND EXISTS (
                SELECT 1 FROM aclexplode(column_row.attacl) acl
                WHERE acl.privilege_type = 'SELECT' AND CASE
                    WHEN acl.grantee = 0 THEN true
                    ELSE pg_has_role(role_name, acl.grantee, 'USAGE') END
            ) THEN
                RAISE EXCEPTION 'Direct/inherited column grant exposes % to %',
                    column_row.attname, role_name;
            END IF;
            -- Includes direct/PUBLIC/inherited column grants AND whole-view SELECT privileges.
            IF has_column_privilege(role_name, view_oid, column_row.attnum, 'SELECT')
                IS DISTINCT FROM (role_name = 'service_role') THEN
                RAISE EXCEPTION 'Unexpected effective SELECT on column % for %',
                    column_row.attname, role_name;
            END IF;
        END LOOP;
    END LOOP;
END;
$$;

INSERT INTO auth.users (id) VALUES ('92000000-0000-0000-0000-000000000001');
INSERT INTO public.legal_documents
    (id, document_number, title, issuing_authority, official_source_url, source_sha256, corpus_version)
VALUES
    ('92000000-0000-0000-0000-000000000002', 'SYNTHETIC-001', 'Synthetic law - not a real source',
     'Synthetic authority', 'https://example.invalid/law', repeat('a', 64), 'local-smoke-v1'),
    ('92000000-0000-0000-0000-000000000003', 'SYNTHETIC-002', 'Unverified synthetic law',
     'Synthetic authority', 'https://example.invalid/draft', repeat('b', 64), 'local-smoke-v1');
INSERT INTO public.legal_chunks (id, legal_document_id, corpus_version, chunk_index, chunk_text)
VALUES
    ('92000000-0000-0000-0000-000000000004', '92000000-0000-0000-0000-000000000002',
     'local-smoke-v1', 0, 'Văn bản giả lập, không có giá trị pháp lý.'),
    ('92000000-0000-0000-0000-000000000005', '92000000-0000-0000-0000-000000000003',
     'local-smoke-v1', 0, 'Văn bản giả lập chưa xác minh.'),
    ('92000000-0000-0000-0000-000000000006', '92000000-0000-0000-0000-000000000002',
     'local-smoke-v1', 1, 'Vector giả lập gần truy vấn.'),
    ('92000000-0000-0000-0000-000000000007', '92000000-0000-0000-0000-000000000002',
     'local-smoke-v1', 2, 'Vector giả lập vuông góc truy vấn.'),
    ('92000000-0000-0000-0000-000000000008', '92000000-0000-0000-0000-000000000002',
     'local-smoke-v1', 3, 'Vector giả lập ngược hướng truy vấn.'),
    ('92000000-0000-0000-0000-000000000009', '92000000-0000-0000-0000-000000000002',
     'local-smoke-v1', 4, 'Vector giả lập bằng điểm, khác chunk.');

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM public.legal_chunks WHERE content_sha256 <>
        encode(sha256(convert_to(chunk_text, 'UTF8')), 'hex')) THEN
        RAISE EXCEPTION 'Chunk hash was not computed from source text';
    END IF;
END; $$;

-- Synthetic unit vectors only, NOT actual model embeddings/revisions.
-- Query = e1. Cosine similarities: e1=1, (0.8,0.6,...)=0.8, e2=0, -e1=-1.
INSERT INTO public.legal_chunk_embeddings
    (legal_chunk_id, corpus_version, chunk_sha256, embedding, embedding_model,
     model_revision, preprocessing_version, segmenter_id, segmenter_version, input_token_count)
SELECT id, corpus_version, content_sha256,
    (CASE chunk_index
        WHEN 1 THEN '[0.8,0.6,' || repeat('0,', 765) || '0]'
        WHEN 2 THEN '[0,1,' || repeat('0,', 765) || '0]'
        WHEN 3 THEN '[-1,' || repeat('0,', 766) || '0]'
        ELSE '[1,' || repeat('0,', 766) || '0]'
    END)::extensions.vector(768),
    'bkai-foundation-models/vietnamese-bi-encoder', repeat('a', 40),
    'synthetic-test-only', 'synthetic', 'test', 16
FROM public.legal_chunks WHERE corpus_version = 'local-smoke-v1';

DO $$ BEGIN
    IF (SELECT count(*) FROM public.legal_documents WHERE corpus_version = 'local-smoke-v1') <> 2
        OR (SELECT count(*) FROM public.legal_chunks WHERE corpus_version = 'local-smoke-v1') <> 6
        OR (SELECT count(*) FROM public.legal_chunk_embeddings WHERE corpus_version = 'local-smoke-v1') <> 6 THEN
        RAISE EXCEPTION 'Expected complete document/chunk/embedding fixtures as owner';
    END IF;
    IF EXISTS (SELECT 1 FROM public.legal_chunk_embeddings
        WHERE corpus_version = 'local-smoke-v1' AND extensions.vector_dims(embedding) <> 768) THEN
        RAISE EXCEPTION 'Synthetic fixtures must have 768 dimensions';
    END IF;
END; $$;

-- Keep index 99 unused so this tests the corpus FK, not document/index uniqueness.
SELECT pg_temp.expect_legal_error($s$INSERT INTO public.legal_chunks
    (legal_document_id, corpus_version, chunk_index, chunk_text)
    VALUES ('92000000-0000-0000-0000-000000000002', 'wrong-corpus', 99, 'Synthetic')$s$, '23503');
SELECT pg_temp.expect_legal_error($s$INSERT INTO public.legal_chunks
    (legal_document_id, corpus_version, chunk_index, chunk_text)
    VALUES ('92000000-0000-0000-0000-000000000002', 'local-smoke-v1', 0, 'Duplicate')$s$, '23505');
SELECT pg_temp.expect_legal_error($s$INSERT INTO public.legal_chunk_embeddings
    (legal_chunk_id, corpus_version, chunk_sha256, embedding, embedding_model, model_revision,
     preprocessing_version, segmenter_id, segmenter_version, input_token_count)
    SELECT id, corpus_version, repeat('f', 64),
        ('[1,' || repeat('0,', 766) || '0]')::extensions.vector,
        'bkai-foundation-models/vietnamese-bi-encoder', repeat('b', 40),
        'synthetic-test-only', 'synthetic', 'test', 16
    FROM public.legal_chunks WHERE id = '92000000-0000-0000-0000-000000000004'$s$, '23503');
SELECT pg_temp.expect_legal_error($s$INSERT INTO public.legal_chunk_embeddings
    (legal_chunk_id, corpus_version, chunk_sha256, embedding, embedding_model, model_revision,
     preprocessing_version, segmenter_id, segmenter_version, input_token_count)
    SELECT id, corpus_version, content_sha256, '[1,0]'::extensions.vector,
        'bkai-foundation-models/vietnamese-bi-encoder', repeat('b', 40),
        'synthetic-test-only', 'synthetic', 'test', 16
    FROM public.legal_chunks WHERE id = '92000000-0000-0000-0000-000000000004'$s$, '22000');
SELECT pg_temp.expect_legal_error($s$INSERT INTO public.legal_chunk_embeddings
    (legal_chunk_id, corpus_version, chunk_sha256, embedding, embedding_model, model_revision,
     preprocessing_version, segmenter_id, segmenter_version, input_token_count)
    SELECT id, corpus_version, content_sha256,
        ('[0,' || repeat('0,', 766) || '0]')::extensions.vector,
        'bkai-foundation-models/vietnamese-bi-encoder', repeat('b', 40),
        'synthetic-test-only', 'synthetic', 'test', 16
    FROM public.legal_chunks WHERE id = '92000000-0000-0000-0000-000000000004'$s$, '23514');
SELECT pg_temp.expect_legal_error($s$UPDATE public.legal_documents SET legal_status = 'verified_active'
    WHERE id = '92000000-0000-0000-0000-000000000002'$s$, '23514');

SET LOCAL ROLE service_role;
DO $$ BEGIN
    IF (SELECT count(*) FROM public.legal_retrieval_embeddings WHERE corpus_version = 'local-smoke-v1') <> 0
        THEN RAISE EXCEPTION 'Draft corpus leaked through view'; END IF;
END; $$;
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_documents', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_chunks', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_chunk_embeddings', '42501');
SELECT pg_temp.expect_legal_error($s$DELETE FROM public.legal_documents
    WHERE id = '92000000-0000-0000-0000-000000000002'$s$, '42501');
RESET ROLE;

UPDATE public.legal_documents SET legal_status = 'verified_active',
    verified_by = '92000000-0000-0000-0000-000000000001', verified_at = now()
WHERE id = '92000000-0000-0000-0000-000000000002';
SELECT pg_temp.expect_legal_error($s$UPDATE public.legal_chunks SET chunk_text = 'Changed'
    WHERE id = '92000000-0000-0000-0000-000000000004'$s$, '23514');
SELECT pg_temp.expect_legal_error($s$DELETE FROM public.legal_chunk_embeddings
    WHERE legal_chunk_id = '92000000-0000-0000-0000-000000000004'$s$, '23514');
SELECT pg_temp.expect_legal_error($s$INSERT INTO public.legal_chunks
    (legal_document_id, corpus_version, chunk_index, chunk_text)
    VALUES ('92000000-0000-0000-0000-000000000002', 'local-smoke-v1', 5, 'Late chunk')$s$, '23514');
SELECT pg_temp.expect_legal_error($s$UPDATE public.legal_documents SET legal_status = 'draft'
    WHERE id = '92000000-0000-0000-0000-000000000002'$s$, '23514');

SET LOCAL ROLE service_role;
DO $$
DECLARE
    column_name text;
BEGIN
    IF (SELECT count(*) FROM public.legal_retrieval_embeddings WHERE corpus_version = 'local-smoke-v1') <> 5
        OR EXISTS (SELECT 1 FROM public.legal_retrieval_embeddings WHERE corpus_version = 'local-smoke-v1'
            AND legal_document_id <> '92000000-0000-0000-0000-000000000002') THEN
        RAISE EXCEPTION 'Expected five chunks of only the verified source; draft must stay hidden';
    END IF;
    IF EXISTS (SELECT 1 FROM public.legal_retrieval_embeddings v
        WHERE corpus_version = 'local-smoke-v1'
            AND to_jsonb(v) ?| ARRAY['verified_by', 'verified_at', 'metadata']) THEN
        RAISE EXCEPTION 'View exposed internal reviewer or arbitrary metadata fields';
    END IF;
    FOR column_name IN SELECT attname FROM pg_attribute
        WHERE attrelid = 'public.legal_retrieval_embeddings'::regclass
            AND attnum > 0 AND NOT attisdropped
    LOOP
        EXECUTE format('SELECT %I FROM public.legal_retrieval_embeddings LIMIT 1', column_name);
    END LOOP;
END; $$;

-- Force exact evaluation, even if an ANN index is added to a disposable database later.
SET LOCAL enable_seqscan = on;
SET LOCAL enable_indexscan = off;
SET LOCAL enable_indexonlyscan = off;
SET LOCAL enable_bitmapscan = off;
DO $$
DECLARE
    query_vector extensions.vector(768) := ('[1,' || repeat('0,', 766) || '0]')::extensions.vector(768);
    result_row record;
    actual_ids uuid[] := ARRAY[]::uuid[];
    expected_similarity double precision;
    expected_ids uuid[] := ARRAY[
        '92000000-0000-0000-0000-000000000004',
        '92000000-0000-0000-0000-000000000009',
        '92000000-0000-0000-0000-000000000006',
        '92000000-0000-0000-0000-000000000007',
        '92000000-0000-0000-0000-000000000008']::uuid[];
BEGIN
    FOR result_row IN
        SELECT legal_chunk_id, chunk_index,
            embedding OPERATOR(extensions.<=>) query_vector AS distance,
            1 - (embedding OPERATOR(extensions.<=>) query_vector) AS similarity
        FROM public.legal_retrieval_embeddings
        WHERE corpus_version = 'local-smoke-v1'
            AND embedding_model = 'bkai-foundation-models/vietnamese-bi-encoder'
            AND model_revision = repeat('a', 40) AND preprocessing_version = 'synthetic-test-only'
            AND segmenter_id = 'synthetic' AND segmenter_version = 'test'
        ORDER BY distance, chunk_index, legal_chunk_id
    LOOP
        expected_similarity := CASE result_row.chunk_index
            WHEN 0 THEN 1.0 WHEN 1 THEN 0.8 WHEN 2 THEN 0.0 WHEN 3 THEN -1.0 ELSE 1.0 END;
        IF result_row.similarity IS NULL OR result_row.distance IS NULL
            OR abs(result_row.similarity - expected_similarity) > 0.000001
            OR abs(result_row.distance - (1 - expected_similarity)) > 0.000001 THEN
            RAISE EXCEPTION 'Unexpected cosine value for synthetic chunk %', result_row.chunk_index;
        END IF;
        actual_ids := array_append(actual_ids, result_row.legal_chunk_id);
    END LOOP;
    IF actual_ids IS DISTINCT FROM expected_ids THEN
        RAISE EXCEPTION 'Exact cosine ranking or deterministic tie-break is incorrect';
    END IF;
END;
$$;
RESET ROLE;

-- Independent RLS probe over BOTH verified and draft fixtures.
-- Do NOT alter anon/authenticated/service_role base grants or add permissive policies.
-- This NOLOGIN role exists only inside the rolled-back transaction; it is not a schema change.
CREATE ROLE safenest_vector_rls_probe NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
GRANT safenest_vector_rls_probe TO CURRENT_USER;
GRANT USAGE ON SCHEMA public TO safenest_vector_rls_probe;
GRANT SELECT ON public.legal_documents, public.legal_chunks, public.legal_chunk_embeddings
    TO safenest_vector_rls_probe;
SET LOCAL ROLE safenest_vector_rls_probe;
DO $$
DECLARE
    relation_name text;
    visible_count bigint;
BEGIN
    FOREACH relation_name IN ARRAY ARRAY[
        'public.legal_documents', 'public.legal_chunks', 'public.legal_chunk_embeddings']
    LOOP
        IF NOT has_table_privilege(current_user, relation_name, 'SELECT')
            OR NOT row_security_active(relation_name) THEN
            RAISE EXCEPTION 'Probe must have SELECT with active RLS on %', relation_name;
        END IF;
        EXECUTE format('SELECT count(*) FROM %s WHERE corpus_version = $1', relation_name::regclass)
            INTO visible_count USING 'local-smoke-v1';
        IF visible_count <> 0 THEN
            RAISE EXCEPTION 'Default-deny RLS leaked rows on %', relation_name;
        END IF;
    END LOOP;
END;
$$;
RESET ROLE;
SET LOCAL ROLE anon;
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_documents', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_chunks', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_chunk_embeddings', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_retrieval_embeddings', '42501');
DO $$
DECLARE
    column_name text;
BEGIN
    FOR column_name IN SELECT attname FROM pg_attribute
        WHERE attrelid = 'public.legal_retrieval_embeddings'::regclass
            AND attnum > 0 AND NOT attisdropped
    LOOP
        PERFORM pg_temp.expect_legal_error(
            format('SELECT %I FROM public.legal_retrieval_embeddings LIMIT 1', column_name), '42501');
    END LOOP;
END;
$$;
RESET ROLE;
SET LOCAL ROLE authenticated;
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_documents', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_chunks', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_chunk_embeddings', '42501');
SELECT pg_temp.expect_legal_error('SELECT * FROM public.legal_retrieval_embeddings', '42501');
DO $$
DECLARE
    column_name text;
BEGIN
    FOR column_name IN SELECT attname FROM pg_attribute
        WHERE attrelid = 'public.legal_retrieval_embeddings'::regclass
            AND attnum > 0 AND NOT attisdropped
    LOOP
        PERFORM pg_temp.expect_legal_error(
            format('SELECT %I FROM public.legal_retrieval_embeddings LIMIT 1', column_name), '42501');
    END LOOP;
END;
$$;
RESET ROLE;

UPDATE public.legal_documents SET legal_status = 'repealed'
WHERE id = '92000000-0000-0000-0000-000000000002';
SET LOCAL ROLE service_role;
DO $$ BEGIN
    IF (SELECT count(*) FROM public.legal_retrieval_embeddings WHERE corpus_version = 'local-smoke-v1') <> 0
        THEN RAISE EXCEPTION 'Repealed source still exposed'; END IF;
END; $$;
RESET ROLE;
ROLLBACK;

-- A separate READ ONLY transaction proves fixture cleanup after the actual rollback.
-- All three legal tables were empty at preflight; never DELETE to make this assertion pass.
BEGIN READ ONLY;
DO $$ BEGIN
    IF current_user <> session_user OR row_security_active('public.legal_documents')
        OR row_security_active('public.legal_chunks') OR row_security_active('public.legal_chunk_embeddings') THEN
        RAISE EXCEPTION 'Cleanup must be checked as owner, without RLS hiding leftover rows';
    END IF;
    IF EXISTS (SELECT 1 FROM auth.users WHERE id = '92000000-0000-0000-0000-000000000001')
        OR EXISTS (SELECT 1 FROM public.legal_documents)
        OR EXISTS (SELECT 1 FROM public.legal_chunks)
        OR EXISTS (SELECT 1 FROM public.legal_chunk_embeddings)
        OR EXISTS (SELECT 1 FROM public.legal_retrieval_embeddings)
        OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'safenest_vector_rls_probe') THEN
        RAISE EXCEPTION 'Rollback failed to remove synthetic rows or the probe role';
    END IF;
    RAISE NOTICE 'Legal vector smoke assertions and post-rollback cleanup assertions passed';
END; $$;
COMMIT;
