-- Phase III-H5-B.1a: ONE read-only SELECT returning a catalog + data-integrity snapshot as a single jsonb row, for before/after
-- diffs on a disposable LOCAL restore (full-hash comparison between two snapshots of the SAME environment).
-- Reads catalog metadata, counts and aggregate hashes only: no chunk text, no vectors (only their md5), no secrets, no writes.
-- Run it through scripts/h5b1_run_snapshot.py, which forces search_path to "$user", public (see h5b1_compare_invariants.py:
-- index and constraint definitions render differently when "extensions" is on the search_path) and a read-only role.
SELECT jsonb_build_object(
  'search_path', current_setting('search_path'),
  'session', jsonb_build_object('role', current_user, 'read_only', current_setting('transaction_read_only')),
  'extensions', (SELECT jsonb_object_agg(extname, extversion) FROM pg_extension),
  'public_counts', jsonb_build_object(
      'tables',      (SELECT count(*) FROM pg_tables WHERE schemaname='public'),
      'functions',   (SELECT count(*) FROM pg_proc WHERE pronamespace='public'::regnamespace),
      'indexes',     (SELECT count(*) FROM pg_indexes WHERE schemaname='public'),
      'constraints', (SELECT count(*) FROM pg_constraint WHERE connamespace='public'::regnamespace),
      'triggers',    (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace='public'::regnamespace AND NOT t.tgisinternal),
      'policies',    (SELECT count(*) FROM pg_policies WHERE schemaname='public'),
      'views',       (SELECT count(*) FROM pg_views WHERE schemaname='public')),
  'public_schema_acl_fp', (SELECT md5(pg_get_userbyid(nspowner)||coalesce(nspacl::text,'')) FROM pg_namespace WHERE nspname='public'),
  'migrations_schema_fp', (SELECT md5(string_agg(c.relname||pg_get_userbyid(c.relowner)||coalesce(c.relacl::text,''), ',' ORDER BY c.relname))
                           FROM pg_class c WHERE c.relnamespace='supabase_migrations'::regnamespace AND c.relkind='r'),
  'migration_history_fp', (SELECT md5(string_agg(version||name||md5(array_to_string(statements, E'\n')), ',' ORDER BY version))
                           FROM supabase_migrations.schema_migrations),
  -- function bodies, signatures, owners, ACL, SECURITY mode, volatility: everything EXCEPT proconfig
  'functions_structure_fp', (SELECT md5(string_agg(p.proname||':'||pg_get_function_identity_arguments(p.oid)||':'||md5(p.prosrc)||':'||
                   coalesce(p.proacl::text,'')||':'||pg_get_userbyid(p.proowner)||':'||p.prosecdef::text||':'||p.provolatile::text||':'||p.prorettype::text,
                   E'\n' ORDER BY p.proname, p.oid)) FROM pg_proc p WHERE p.pronamespace='public'::regnamespace),
  'functions_proconfig_except_read_rpcs_fp', (SELECT md5(coalesce(string_agg(p.proname||coalesce(p.proconfig::text,''), ',' ORDER BY p.proname, p.oid), ''))
                   FROM pg_proc p WHERE p.pronamespace='public'::regnamespace
                     AND p.proname NOT IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup')),
  'legal_read_rpc_proconfig', (SELECT jsonb_object_agg(p.proname, p.proconfig) FROM pg_proc p
                   WHERE p.pronamespace='public'::regnamespace AND p.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup')),
  'legal_read_rpc_access', (SELECT jsonb_object_agg(p.proname, jsonb_build_object('anon', has_function_privilege('anon', p.oid, 'EXECUTE'),
                   'authenticated', has_function_privilege('authenticated', p.oid, 'EXECUTE'), 'service_role', has_function_privilege('service_role', p.oid, 'EXECUTE'),
                   'security_definer', p.prosecdef)) FROM pg_proc p
                   WHERE p.pronamespace='public'::regnamespace AND p.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup')),
  'tables_fp', (SELECT md5(string_agg(c.relname||pg_get_userbyid(c.relowner)||coalesce(c.relacl::text,'')||c.relrowsecurity::text||c.relforcerowsecurity::text, ',' ORDER BY c.relname))
                FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'),
  'columns_fp', (SELECT md5(string_agg(table_name||'.'||column_name||':'||data_type||':'||is_nullable||':'||coalesce(column_default,''), ',' ORDER BY table_name, ordinal_position))
                 FROM information_schema.columns WHERE table_schema='public'),
  'constraints_fp', (SELECT md5(string_agg(conrelid::regclass::text||':'||conname||':'||pg_get_constraintdef(oid), E'\n' ORDER BY conrelid::regclass::text, conname))
                     FROM pg_constraint WHERE connamespace='public'::regnamespace),
  'indexes_fp', (SELECT md5(string_agg(indexdef, E'\n' ORDER BY indexname)) FROM pg_indexes WHERE schemaname='public'),
  'invalid_indexes', (SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid WHERE c.relnamespace='public'::regnamespace AND NOT i.indisvalid),
  'default_acl_fp', (SELECT md5(string_agg(pg_get_userbyid(defaclrole)||defaclobjtype::text||coalesce(defaclacl::text,'')||defaclnamespace::text, ',' ORDER BY oid)) FROM pg_default_acl),
  'roles_fp', (SELECT md5(string_agg(rolname||':'||rolsuper::text||rolinherit::text||rolcreaterole::text||rolcreatedb::text||rolcanlogin::text||rolbypassrls::text||coalesce(rolconfig::text,''),
               E'\n' ORDER BY rolname)) FROM pg_roles WHERE rolname !~ '^pg_'),
  'role_memberships_fp', (SELECT md5(string_agg(pg_get_userbyid(roleid)||'>'||pg_get_userbyid(member), ',' ORDER BY pg_get_userbyid(roleid), pg_get_userbyid(member))) FROM pg_auth_members
                          WHERE pg_get_userbyid(roleid) !~ '^pg_' AND pg_get_userbyid(member) !~ '^pg_'),
  'event_triggers_fp', (SELECT md5(string_agg(evtname||evtevent||evtenabled::text, ',' ORDER BY evtname)) FROM pg_event_trigger),
  'corpus_counts', jsonb_build_object('ns', (SELECT count(*) FROM public.legal_rag_namespaces), 'docs', (SELECT count(*) FROM public.legal_rag_documents),
                   'ctx', (SELECT count(*) FROM public.legal_rag_contexts), 'chunks', (SELECT count(*) FROM public.legal_rag_chunks),
                   'emb', (SELECT count(*) FROM public.legal_rag_embeddings), 'items', (SELECT count(*) FROM public.legal_rag_ingestion_items),
                   'runs', (SELECT count(*) FROM public.legal_rag_ingestion_runs)),
  'rows_fp', jsonb_build_object(
      'namespaces', (SELECT md5(string_agg(namespace_id||payload::text, ',' ORDER BY namespace_id)) FROM public.legal_rag_namespaces),
      'documents',  (SELECT md5(string_agg(namespace_id||document_id||source_sha256||payload::text, ',' ORDER BY namespace_id, document_id)) FROM public.legal_rag_documents),
      'contexts',   (SELECT md5(string_agg(namespace_id||context_id||payload::text, ',' ORDER BY namespace_id, context_id)) FROM public.legal_rag_contexts),
      'chunks',     (SELECT md5(string_agg(namespace_id||chunk_id||input_sha256||payload::text, ',' ORDER BY namespace_id, chunk_id)) FROM public.legal_rag_chunks),
      'runs',       (SELECT md5(string_agg(run_id||status, ',' ORDER BY run_id)) FROM public.legal_rag_ingestion_runs)),
  'vector_fp', (SELECT md5(string_agg(chunk_id||':'||embedding::text, ',' ORDER BY chunk_id COLLATE "C")) FROM public.legal_rag_embeddings)
) AS h5b1a_snapshot;
