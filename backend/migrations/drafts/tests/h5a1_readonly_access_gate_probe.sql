-- Phase III-H5-A.1: ONE read-only SELECT that tells whether the SQL channel itself is read-only. Touches no table.
-- Run it FIRST through the channel the owner designated; continue with h5a_cloud_readonly_preflight.sql only if it passes.
-- PASS needs: role_used is a read-only role (Supabase's built-in read-only MCP/endpoint uses supabase_read_only_user) AND
-- transaction_read_only = 'on' (or default_read_only = 'on'). Anything else (e.g. postgres with 'off') = BLOCKED_READ_ONLY_ACCESS.
SELECT current_user AS role_used, session_user AS session_role, current_database() AS db,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_setting('default_transaction_read_only') AS default_read_only,
       (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) AS is_superuser,
       (SELECT rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user) AS can_create;
