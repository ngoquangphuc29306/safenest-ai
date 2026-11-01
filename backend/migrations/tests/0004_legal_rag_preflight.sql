-- READ ONLY. Run against the explicitly authorized development project before migration 0004.
SELECT current_database(), current_user, version();
SELECT e.extname,e.extversion,n.nspname AS extension_schema
FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector';
SELECT n.nspname,c.relname,c.relkind,c.relrowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND (c.relname LIKE 'legal_%' OR c.relname='contract_extractions')
ORDER BY c.relname;
SELECT p.oid::regprocedure,p.prosecdef FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname LIKE 'legal_rag_%';
SELECT rolname,rolbypassrls FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role');
SELECT table_schema,table_name FROM information_schema.tables
WHERE table_schema='supabase_migrations';
