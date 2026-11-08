-- Phase III-H5-B.0: ONE read-only SELECT returning the Legal RAG corpus + schema invariants as a single jsonb row.
-- Run it BEFORE and AFTER every H5-B.1 stage through the read-only channel and diff the two rows; every key except the
-- ones listed in the runbook as "expected to change" must be identical. Reads counts, key columns and catalog metadata only:
-- no chunk text, no vectors, no secrets. Writes nothing; needs no BEGIN. Baseline values were observed 2026-11-05 (H5-B.0).
-- Baseline: ns=1 docs=20 ctx=1688 chunks=5548 emb=5548 items=5664 runs=3 bad_dim=0 orphan_emb=0 chunks_without_emb=0
--   emb_key_fp=bb5c960d30a6ea3897319811ef73b877 doc_fp=aa4d96ac164c15b969e88123ac0aa085 run_fp=f1c36bb71d0a3b439add2f3a0c6e2b56
--   idx(18)=8e2f1507a4d2377e431b939caddbb712 cols(60)=59aaf9d6e65d4604c6b6445a573e60be constraints(39)=da36fe113fa6dee278236e393aa15ed1
--   rls(7)=1d83c46ca440f4f4eb7aa1d0668e2e6d policies=0; the column/constraint/index fingerprints cover ALL of schema public
--   and WILL change once backend migrations add tables (expected); legal_rag_* fingerprints below must not change.
SELECT jsonb_build_object(
  'ns',     (SELECT count(*) FROM public.legal_rag_namespaces),
  'docs',   (SELECT count(*) FROM public.legal_rag_documents),
  'ctx',    (SELECT count(*) FROM public.legal_rag_contexts),
  'chunks', (SELECT count(*) FROM public.legal_rag_chunks),
  'emb',    (SELECT count(*) FROM public.legal_rag_embeddings),
  'items',  (SELECT count(*) FROM public.legal_rag_ingestion_items),
  'runs',   (SELECT count(*) FROM public.legal_rag_ingestion_runs),
  'run_status', (SELECT jsonb_object_agg(status, n) FROM (SELECT status, count(*) n FROM public.legal_rag_ingestion_runs GROUP BY 1) s),
  'bad_dim', (SELECT count(*) FROM public.legal_rag_embeddings WHERE extensions.vector_dims(embedding) <> 768),
  'orphan_emb', (SELECT count(*) FROM public.legal_rag_embeddings e LEFT JOIN public.legal_rag_chunks c
                 ON c.namespace_id=e.namespace_id AND c.chunk_id=e.chunk_id WHERE c.chunk_id IS NULL),
  'chunks_without_emb', (SELECT count(*) FROM public.legal_rag_chunks c LEFT JOIN public.legal_rag_embeddings e
                 ON c.namespace_id=e.namespace_id AND c.chunk_id=e.chunk_id WHERE e.chunk_id IS NULL),
  'namespace_ids', (SELECT jsonb_agg(namespace_id ORDER BY namespace_id) FROM public.legal_rag_namespaces),
  'emb_key_fp', (SELECT md5(string_agg(chunk_id||':'||input_sha256, ',' ORDER BY chunk_id)) FROM public.legal_rag_embeddings),
  'doc_fp',     (SELECT md5(string_agg(document_id, ',' ORDER BY document_id)) FROM public.legal_rag_documents),
  'run_fp',     (SELECT md5(string_agg(run_id||':'||status, ',' ORDER BY run_id)) FROM public.legal_rag_ingestion_runs),
  'legal_idx_fp', (SELECT md5(string_agg(indexdef, E'\n' ORDER BY indexname)) FROM pg_indexes
                   WHERE schemaname='public' AND tablename LIKE 'legal\_rag\_%'),
  'legal_cols_fp', (SELECT md5(string_agg(table_name||'.'||column_name||':'||data_type||':'||is_nullable, ',' ORDER BY table_name, ordinal_position))
                    FROM information_schema.columns WHERE table_schema='public' AND table_name LIKE 'legal\_rag\_%'),
  'legal_constraints_fp', (SELECT md5(string_agg(conrelid::regclass::text||':'||conname||':'||pg_get_constraintdef(oid), E'\n'
                    ORDER BY conrelid::regclass::text, conname)) FROM pg_constraint
                    WHERE connamespace='public'::regnamespace AND conrelid::regclass::text LIKE 'legal\_rag\_%'),
  'legal_rls_acl_fp', (SELECT md5(string_agg(c.relname||c.relrowsecurity::text||coalesce(c.relacl::text,'')||
                    has_table_privilege('anon',c.oid,'SELECT')::text||has_table_privilege('authenticated',c.oid,'SELECT')::text, ',' ORDER BY c.relname))
                    FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind='r' AND c.relname LIKE 'legal\_rag\_%'),
  'legal_func_fp', (SELECT md5(string_agg(p.proname||':'||pg_get_function_identity_arguments(p.oid)||':'||md5(p.prosrc)||':'||
                    coalesce(p.proacl::text,'')||':'||p.prosecdef::text, E'\n' ORDER BY p.proname))
                    FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.proname LIKE 'legal\_rag\_%'),
  -- Expected to change ONLY at Stage 4 (0018): proconfig of exactly the three read RPCs.
  'legal_read_rpc_proconfig', (SELECT jsonb_object_agg(p.proname, p.proconfig) FROM pg_proc p
                    WHERE p.pronamespace='public'::regnamespace AND p.proname IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup')),
  'legal_other_func_proconfig_fp', (SELECT md5(string_agg(p.proname||coalesce(p.proconfig::text,''), ',' ORDER BY p.proname)) FROM pg_proc p
                    WHERE p.pronamespace='public'::regnamespace AND p.proname LIKE 'legal\_rag\_%'
                      AND p.proname NOT IN ('legal_rag_search','legal_rag_lexical_search','legal_rag_exact_lookup')),
  'role_cfg_fp', (SELECT md5(string_agg(rolname||coalesce(rolconfig::text,''), ',' ORDER BY rolname)) FROM pg_roles
                    WHERE rolname IN ('anon','authenticated','authenticator','service_role','postgres')),
  'migration_history', (SELECT jsonb_agg(jsonb_build_object('version',version,'name',name,'md5',md5(array_to_string(statements,E'\n'))) ORDER BY version)
                    FROM supabase_migrations.schema_migrations),
  'vector_ext', (SELECT extversion FROM pg_extension WHERE extname='vector'),
  'session', jsonb_build_object('role', current_user, 'read_only', current_setting('transaction_read_only'))
) AS h5b_invariants;
