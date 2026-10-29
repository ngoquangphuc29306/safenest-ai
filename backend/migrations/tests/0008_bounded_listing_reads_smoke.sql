-- Fresh disposable LOCAL validation only, all fixtures rollback.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() NOT LIKE 'safenest_mvp_validation_%' OR current_user<>session_user
        OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
END $$;
INSERT INTO auth.users(id) VALUES ('98000000-0000-4000-8000-000000000001'),('98000000-0000-4000-8000-000000000002');
INSERT INTO public.user_roles(user_id,role) VALUES ('98000000-0000-4000-8000-000000000001','landlord'),('98000000-0000-4000-8000-000000000002','landlord');
SET LOCAL ROLE service_role;
DO $$
DECLARE actor uuid:='98000000-0000-4000-8000-000000000001'; l uuid; result jsonb; i integer;
    payload jsonb:='{"title":"[DEMO] bounded","address_line":"[DEMO]","province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
BEGIN
    result:=public.create_my_listing(actor,payload);l:=(result->>'id')::uuid;
    FOR i IN 2..12 LOOP PERFORM public.create_my_listing_version(actor,l,payload); END LOOP;
    result:=public.get_my_listing(actor,l);
    IF jsonb_array_length(result->'versions')<>10 OR result->>'versions_has_more'<>'true'
        OR result->'versions'->0->>'version_number'<>'12' THEN RAISE EXCEPTION 'Unbounded/unstable detail'; END IF;
    result:=public.list_my_listings(actor,21,0);
    IF jsonb_array_length(result)<>1 OR result->0 ? 'versions' OR result->0->>'title'<>'[DEMO] bounded' THEN
        RAISE EXCEPTION 'Owner list must be cards, not full histories'; END IF;
    result:=public.list_my_listing_versions(actor,l,3,10);
    IF jsonb_array_length(result)<>2 OR result->0->>'version_number'<>'2' OR result->1->>'version_number'<>'1' THEN
        RAISE EXCEPTION 'Version pagination mismatch'; END IF;
    BEGIN
        PERFORM public.list_my_listing_versions('98000000-0000-4000-8000-000000000002',l,21,0);
        RAISE EXCEPTION 'Cross-owner history leaked';
    EXCEPTION WHEN SQLSTATE 'P0002' THEN NULL; END;
    BEGIN
        PERFORM public.list_my_listing_versions(actor,l,102,0);
        RAISE EXCEPTION 'Invalid pagination allowed';
    EXCEPTION WHEN SQLSTATE '22023' THEN NULL; END;
END $$;
RESET ROLE;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) THEN RAISE EXCEPTION 'Version fixtures remain'; END IF;
    RAISE NOTICE '0008 bounded listing smoke and rollback assertions passed';
END $$;
