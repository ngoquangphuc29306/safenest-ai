-- Fresh named disposable LOCAL database only, owner connection, ON_ERROR_STOP=1.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() NOT LIKE 'safenest_mvp_validation_%' OR current_user<>session_user
        OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.upload_recovery_jobs)
        OR EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.listings)
        OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname='safenest_recovery_probe') THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required';
    END IF;
END $$;
CREATE FUNCTION pg_temp.expect_recovery_error(statement text,expected text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE=expected THEN RETURN; END IF; RAISE; END;
    RAISE EXCEPTION 'Expected SQLSTATE %',expected;
END $$;
INSERT INTO auth.users(id) VALUES ('99000000-0000-4000-8000-000000000001');
INSERT INTO public.user_roles(user_id,role) VALUES ('99000000-0000-4000-8000-000000000001','landlord');
INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes,created_at)
SELECT ('99000000-0000-4000-8000-'||lpad(n::text,12,'0'))::uuid,'99000000-0000-4000-8000-000000000001',
    '99000000-0000-4000-8000-000000000001/99000000-0000-4000-8000-'||lpad(n::text,12,'0')||'/source.png',
    '[DEMO].png','image/png',10,CASE WHEN n=8 THEN now() ELSE now()-interval '3 hours' END
FROM generate_series(2,8) n;
UPDATE public.contracts SET upload_status='ready' WHERE id='99000000-0000-4000-8000-000000000003';
UPDATE public.contracts SET upload_status='cleanup_required' WHERE id='99000000-0000-4000-8000-000000000004';
SET LOCAL ROLE service_role;
DO $$
DECLARE owner_id uuid:='99000000-0000-4000-8000-000000000001'; file_id uuid:='99000000-0000-4000-8000-000000000002';
    result jsonb; claim jsonb; listing_id uuid; case_id uuid; media_id uuid:=gen_random_uuid(); doc_id uuid:=gen_random_uuid();
BEGIN
    PERFORM pg_temp.expect_recovery_error('SELECT public.list_upload_recovery_candidates(101)','22023');
    PERFORM pg_temp.expect_recovery_error(format('SELECT public.claim_upload_recovery(''unknown'',%L)',file_id),'22023');
    IF jsonb_array_length(public.list_upload_recovery_candidates(100))<>4 THEN RAISE EXCEPTION 'Preview includes ready, unknown cleanup or fresh upload'; END IF;
    IF public.claim_upload_recovery('contract','99000000-0000-4000-8000-000000000003') IS NOT NULL
        OR public.claim_upload_recovery('contract','99000000-0000-4000-8000-000000000004') IS NOT NULL
        OR public.claim_upload_recovery('contract','99000000-0000-4000-8000-000000000008') IS NOT NULL THEN
        RAISE EXCEPTION 'Unsafe recovery adoption'; END IF;
    claim:=public.claim_upload_recovery('contract',file_id);
    IF claim IS NULL OR claim->>'storage_path'<>owner_id::text||'/'||file_id::text||'/source.png'
        OR public.claim_upload_recovery('contract',file_id) IS NOT NULL THEN RAISE EXCEPTION 'Claim identity/exclusion failed'; END IF;
    PERFORM pg_temp.expect_recovery_error(format('UPDATE public.contracts SET upload_status=''ready'' WHERE id=%L',file_id),'23514');
    IF public.finish_upload_recovery('contract',file_id,gen_random_uuid(),true) THEN RAISE EXCEPTION 'Wrong token accepted'; END IF;
    IF NOT public.finish_upload_recovery('contract',file_id,(claim->>'lease_token')::uuid,false) THEN RAISE EXCEPTION 'Retry rejected'; END IF;
    result:=public.claim_upload_recovery('contract',file_id);
    IF result IS NULL OR result->>'lease_token'=claim->>'lease_token' THEN RAISE EXCEPTION 'Retry token not rotated'; END IF;
    IF public.finish_upload_recovery('contract',file_id,(claim->>'lease_token')::uuid,true) THEN RAISE EXCEPTION 'Stale worker accepted'; END IF;
    IF NOT public.finish_upload_recovery('contract',file_id,(result->>'lease_token')::uuid,true)
        OR public.finish_upload_recovery('contract',file_id,(result->>'lease_token')::uuid,true)
        OR public.claim_upload_recovery('contract',file_id) IS NOT NULL THEN RAISE EXCEPTION 'Completion/replay failed'; END IF;
    -- Existing RPC creates the same relationships used by HTTP, not raw unlinked child fixtures.
    result:=public.create_my_listing(owner_id,'{"title":"[DEMO] recovery","address_line":"[DEMO]","province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}');
    listing_id:=(result->>'id')::uuid;
    PERFORM public.prepare_listing_media(owner_id,listing_id,media_id,'[DEMO].png','image/png',10);
    result:=public.verification_case_command(owner_id,'identity','create',NULL,NULL,NULL,NULL);
    case_id:=(result->>'id')::uuid;
    PERFORM public.prepare_verification_document(owner_id,'identity',case_id,NULL,doc_id,'[DEMO].png','image/png',10);
END $$;
RESET ROLE;
UPDATE public.listing_media SET created_at=now()-interval '3 hours';
UPDATE public.verification_documents SET created_at=now()-interval '3 hours';
SET LOCAL ROLE service_role;
DO $$
DECLARE item jsonb; claim jsonb;
BEGIN
    FOR item IN SELECT value FROM jsonb_array_elements(public.list_upload_recovery_candidates(100)) LOOP
        IF item->>'kind'='contract' THEN CONTINUE; END IF;
        claim:=public.claim_upload_recovery(item->>'kind',(item->>'file_id')::uuid);
        IF claim IS NULL OR NOT public.finish_upload_recovery(item->>'kind',(item->>'file_id')::uuid,(claim->>'lease_token')::uuid,true) THEN
            RAISE EXCEPTION 'Private media/proof recovery failed'; END IF;
    END LOOP;
    PERFORM public.claim_upload_recovery('contract','99000000-0000-4000-8000-000000000005');
END $$;
RESET ROLE;
-- Expiry is advanced explicitly, never wait/sleep for a lease in a test.
UPDATE public.upload_recovery_jobs SET lease_expires_at=clock_timestamp()-interval '1 second'
    WHERE file_id='99000000-0000-4000-8000-000000000005';
SET LOCAL ROLE service_role;
DO $$
DECLARE file_id uuid:='99000000-0000-4000-8000-000000000005'; claim jsonb;
BEGIN
    claim:=public.claim_upload_recovery('contract',file_id);
    IF claim IS NULL OR NOT public.finish_upload_recovery('contract',file_id,(claim->>'lease_token')::uuid,false) THEN RAISE EXCEPTION 'Expired lease not recovered'; END IF;
    claim:=public.claim_upload_recovery('contract',file_id);
    IF NOT public.finish_upload_recovery('contract',file_id,(claim->>'lease_token')::uuid,false)
        OR public.claim_upload_recovery('contract',file_id) IS NOT NULL THEN RAISE EXCEPTION 'Retry bound failed'; END IF;
END $$;
RESET ROLE;
DO $$
DECLARE role_name text; col record;
BEGIN
    IF (SELECT status FROM public.upload_recovery_jobs WHERE file_id='99000000-0000-4000-8000-000000000005')<>'failed'
        OR EXISTS(SELECT 1 FROM public.contracts WHERE id='99000000-0000-4000-8000-000000000002')
        OR EXISTS(SELECT 1 FROM public.verification_documents) OR EXISTS(SELECT 1 FROM public.listing_media) THEN RAISE EXCEPTION 'Durable state incorrect'; END IF;
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
        IF has_table_privilege(role_name,'public.upload_recovery_jobs','SELECT,INSERT,UPDATE,DELETE') THEN RAISE EXCEPTION 'Base table ACL leak'; END IF;
        FOR col IN SELECT attname FROM pg_attribute WHERE attrelid='public.upload_recovery_jobs'::regclass AND attnum>0 AND NOT attisdropped LOOP
            IF has_column_privilege(role_name,'public.upload_recovery_jobs',col.attname,'SELECT,INSERT,UPDATE,REFERENCES') THEN RAISE EXCEPTION 'Column ACL leak'; END IF;
        END LOOP;
        IF has_function_privilege(role_name,'public.claim_upload_recovery(text,uuid)','EXECUTE') IS DISTINCT FROM (role_name='service_role') THEN RAISE EXCEPTION 'RPC ACL incorrect'; END IF;
    END LOOP;
END $$;
CREATE ROLE safenest_recovery_probe NOLOGIN NOBYPASSRLS;
-- Supabase's postgres is not necessarily a superuser. Test membership also rolls back.
DO $$ BEGIN EXECUTE format('GRANT safenest_recovery_probe TO %I',current_user); END $$;
GRANT USAGE ON SCHEMA public TO safenest_recovery_probe;
GRANT SELECT ON public.upload_recovery_jobs TO safenest_recovery_probe;
SET LOCAL ROLE safenest_recovery_probe;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM public.upload_recovery_jobs) THEN RAISE EXCEPTION 'RLS row filtering failed'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.listings)
        OR EXISTS(SELECT 1 FROM public.upload_recovery_jobs) OR EXISTS(SELECT 1 FROM public.verification_documents)
        OR EXISTS(SELECT 1 FROM public.listing_media) OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname='safenest_recovery_probe') THEN
        RAISE EXCEPTION 'Recovery fixture rollback failed'; END IF;
    RAISE NOTICE '0009 recovery smoke, ACL, RLS and rollback passed';
END $$;
