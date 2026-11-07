-- Phase III-H5-A: READ-ONLY preflight for a Supabase TEST project. NOT RUN against any hosted project by the author.
-- Run ONLY after the owner (1) names the project ref/hostname, (2) states it is TEST/STAGING with no real user data, and
-- (3) designates the read-only access channel. Never run against production. Writes nothing, creates nothing, reads no row
-- contents (counts/estimates and catalog metadata only), uses no pg_sleep and no EXPLAIN ANALYZE.
-- Output may be pasted into the H5-A report; it contains no secrets (no keys, no connection strings, no function bodies).
-- Expected values below were measured on the disposable LOCAL stack (PostgreSQL 17.11, pgvector 0.8.2) with 0001-0018 applied;
-- a mismatch on Cloud means DIVERGENT or MISSING, never "fix it by running the migration" without owner approval.
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='2s';

-- 1. Identity and role actually used (the role should be a read-only one).
SELECT current_database() AS database, current_user AS role_used, session_user AS session_role,
       current_setting('server_version') AS postgres_version, current_setting('server_version_num') AS version_num;

-- 2. Extensions and schemas.
SELECT e.extname, e.extversion, n.nspname AS schema FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace ORDER BY 1;
SELECT nspname FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname<>'information_schema' ORDER BY 1;

-- 3. Platform timeouts per role (local: anon 3s, authenticated 8s, authenticator 8s, service_role none).
SELECT rolname, rolconfig FROM pg_roles
WHERE rolname IN ('anon','authenticated','authenticator','service_role','postgres','supabase_auth_admin','supabase_storage_admin')
ORDER BY 1;

-- 4. Does the project look like it holds real data? Planner ESTIMATES only (no table scans, no contents).
SELECT schemaname, relname, n_live_tup AS estimated_rows FROM pg_stat_all_tables
WHERE (schemaname='public') OR (schemaname='auth' AND relname='users') OR (schemaname='storage' AND relname IN ('objects','buckets'))
ORDER BY 1,2;

-- 5. Migration history (names/versions only). Format varies (timestamps vs 0001..). to_regclass is NULL when absent.
SELECT to_regclass('supabase_migrations.schema_migrations') AS history_table;

-- 6. Legal RAG tables, RLS, grants.
SELECT c.relname, c.relrowsecurity AS rls, c.relforcerowsecurity AS rls_forced,
       has_table_privilege('anon',c.oid,'SELECT') AS anon_select, has_table_privilege('authenticated',c.oid,'SELECT') AS auth_select,
       has_table_privilege('service_role',c.oid,'SELECT') AS service_select, has_table_privilege('service_role',c.oid,'INSERT') AS service_insert
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind='r' AND c.relname LIKE 'legal\_rag\_%' ORDER BY 1;
-- expected: 7 tables, rls=true, anon/authenticated false, service_role true.

-- 7. Vector column and indexes (expected: vector(768); legal_rag_embeddings_cosine_hnsw with vector_cosine_ops; GIN source_fts_idx).
SELECT format_type(a.atttypid,a.atttypmod) AS embedding_type FROM pg_attribute a
WHERE a.attrelid=to_regclass('public.legal_rag_embeddings') AND a.attname='embedding';
SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public' AND tablename LIKE 'legal\_rag\_%' AND indexname NOT LIKE '%pkey' ORDER BY 1;

-- 8. Function fingerprints vs the repository (VERIFIED_LOCAL md5 of prosrc), settings, security mode and ACL.
WITH expected(proname, body_md5) AS (VALUES
  ('claim_review_job_v2','62672cbe7c84b23e729064f25ffc48e9'),
  ('finish_review_job','38e743af3907a730369b84c1ffce743a'),
  ('legal_rag_assert_lease','0868fff35709f45a505e07d335cc2240'),
  ('legal_rag_begin_run','d514e5729464d4a336cb38cc047bdf5e'),
  ('legal_rag_complete_item','0416def004653b3dcb77e6fc153aee10'),
  ('legal_rag_exact_lookup','b54302aec374739894c947161acc3dce'),
  ('legal_rag_finish_run','388c63e287ecc6213e3e2fc9d86470f3'),
  ('legal_rag_lexical_search','bff9968b4c8f5cacfc3b52b231e6862f'),
  ('legal_rag_record_progress','4a6e452c61ea7e348595f09e85d9c3de'),
  ('legal_rag_search','aebd6bc3029802698c5b38a120ae122d'),
  ('legal_rag_stage_batch','9498968c41c27190c000a03a09f2910e'),
  ('legal_rag_storage_info','9ef1fe09828359de377f3c0d109cfb69'),
  ('record_review_component_event','51f03fda8b90df3b2ee731af9e4595c7'),
  ('review_execution_is_current','0fd354ef7daba0ff3a36f3bedaee2bc7'))
SELECT e.proname,
       CASE WHEN p.oid IS NULL THEN 'MISSING' WHEN md5(p.prosrc)=e.body_md5 THEN 'MATCH' ELSE 'DIVERGENT' END AS body_vs_repo,
       p.prosecdef AS security_definer, p.proconfig,
       has_function_privilege('anon',p.oid,'EXECUTE') AS anon_exec, has_function_privilege('authenticated',p.oid,'EXECUTE') AS auth_exec,
       has_function_privilege('service_role',p.oid,'EXECUTE') AS service_exec
FROM expected e LEFT JOIN pg_proc p ON p.proname=e.proname AND p.pronamespace='public'::regnamespace ORDER BY 1;
-- expected: all MATCH; legal_rag_* SECURITY INVOKER with search_path="" and anon/authenticated false, service true;
-- statement_timeout=3s only on legal_rag_search/lexical_search/exact_lookup AFTER 0018 (before 0018: search_path only).

-- 9. Signatures of the three read RPCs.
SELECT p.proname, pg_get_function_identity_arguments(p.oid) AS arguments FROM pg_proc p
WHERE p.pronamespace='public'::regnamespace AND p.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup') ORDER BY 1;

-- 10. Namespace / corpus metadata (no chunk text): ids, kind, model, dimensions and row counts per namespace.
SELECT n.namespace_id, n.payload->>'dataset_kind' AS dataset_kind, n.model_id, n.dimensions,
       (SELECT count(*) FROM public.legal_rag_chunks c WHERE c.namespace_id=n.namespace_id) AS chunks,
       (SELECT count(*) FROM public.legal_rag_embeddings e WHERE e.namespace_id=n.namespace_id) AS embeddings
FROM public.legal_rag_namespaces n ORDER BY 1;

-- 11. Is a PostgREST pre-request hook configured? (0018 must not depend on one; expected: no row.)
SELECT rolname, rolconfig FROM pg_roles WHERE rolconfig::text LIKE '%pgrst.%';
ROLLBACK;
-- 12. Run last, only if section 5 returned a non-NULL table (it errors otherwise, which is harmless in a read-only session):
--     SELECT version, name FROM supabase_migrations.schema_migrations ORDER BY version;
