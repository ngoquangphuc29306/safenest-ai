-- TEST SETUP ONLY. Fresh named local validation DB, never any hosted project.
-- This is not an application migration and not a full Supabase Auth implementation.
-- Roles already exist in the local Supabase cluster. auth.users only models the ID FK.
-- USAGE on extensions mirrors read-only metadata observed on local Supabase postgres.
BEGIN;
DO $$
BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[a-z0-9_]+$'
        OR current_user<>session_user THEN
        RAISE EXCEPTION 'Fresh named disposable local owner connection required';
    END IF;
    IF to_regnamespace('auth') IS NOT NULL OR to_regnamespace('safenest_private') IS NOT NULL
        OR to_regnamespace('extensions') IS NOT NULL THEN
        RAISE EXCEPTION 'Bootstrap requires an empty validation database; do not reuse';
    END IF;
END;
$$;
CREATE SCHEMA auth;
CREATE TABLE auth.users(id uuid PRIMARY KEY);
CREATE SCHEMA extensions;
GRANT USAGE ON SCHEMA extensions TO anon,authenticated,service_role;
COMMIT;
