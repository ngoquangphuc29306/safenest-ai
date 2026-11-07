-- New disposable LOCAL owner database only; migrations through 0013 applied.
-- Every synthetic fixture/helper/temporary grant rolls back, followed by owner checks.
BEGIN;
DO $$
BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR row_security_active('public.listing_versions')
        OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required';
    END IF;
    IF NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.listing_versions'::regclass
        AND tgname='listing_versions_validate_coordinates' AND tgenabled='O') THEN
        RAISE EXCEPTION 'Apply migration 0013 before this smoke test';
    END IF;
END;
$$;
CREATE FUNCTION pg_temp.expect_coordinate_error(statement text, expected_state text)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE<>expected_state THEN RAISE; END IF;
        RETURN;
    END;
    RAISE EXCEPTION 'Expected SQLSTATE %, statement succeeded',expected_state;
END;
$$;
GRANT EXECUTE ON FUNCTION pg_temp.expect_coordinate_error(text,text) TO service_role;
INSERT INTO auth.users(id) VALUES ('a1300000-0000-4000-8000-000000000001'),
    ('a1300000-0000-4000-8000-000000000002');
INSERT INTO public.user_roles(user_id,role) VALUES
    ('a1300000-0000-4000-8000-000000000001','landlord'),
    ('a1300000-0000-4000-8000-000000000002','admin');
SET LOCAL ROLE service_role;
DO $$
DECLARE actor uuid:='a1300000-0000-4000-8000-000000000001';
    payload jsonb:='{"title":"[DEMO] coordinates","address_line":"[DEMO]","province":"[DEMO]",
        "rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
    result jsonb; listing_id uuid; version_id uuid; patch jsonb; before_row jsonb;
    before_listings bigint; before_versions bigint;
BEGIN
    result:=public.create_my_listing(actor,payload);
    listing_id:=(result->>'id')::uuid; version_id:=(result->'versions'->0->>'id')::uuid;
    SELECT to_jsonb(v) INTO before_row FROM public.listing_versions v WHERE id=version_id;
    FOREACH patch IN ARRAY ARRAY['{"latitude":10}'::jsonb,'{"longitude":106}'::jsonb] LOOP
        PERFORM pg_temp.expect_coordinate_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,%L::jsonb)',
            actor,listing_id,version_id,patch),'22023');
        IF (SELECT to_jsonb(v) FROM public.listing_versions v WHERE id=version_id) IS DISTINCT FROM before_row THEN
            RAISE EXCEPTION 'Invalid partial patch changed stored data';
        END IF;
    END LOOP;
    SELECT count(*) INTO before_listings FROM public.listings;
    SELECT count(*) INTO before_versions FROM public.listing_versions;
    PERFORM pg_temp.expect_coordinate_error(format('SELECT public.create_my_listing(%L,%L::jsonb)',
        actor,payload||'{"latitude":10}'::jsonb),'22023');
    IF (SELECT count(*) FROM public.listings)<>before_listings
        OR (SELECT count(*) FROM public.listing_versions)<>before_versions THEN
        RAISE EXCEPTION 'Invalid create left partial data';
    END IF;
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"latitude":10,"longitude":106}');
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"latitude":11}');
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"longitude":107}');
    IF NOT EXISTS(SELECT 1 FROM public.listing_versions WHERE id=version_id AND latitude=11 AND longitude=107) THEN
        RAISE EXCEPTION 'One-coordinate updates failed to preserve the existing counterpart';
    END IF;
    SELECT to_jsonb(v) INTO before_row FROM public.listing_versions v WHERE id=version_id;
    FOREACH patch IN ARRAY ARRAY['{"latitude":null}'::jsonb,'{"longitude":null}'::jsonb] LOOP
        PERFORM pg_temp.expect_coordinate_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,%L::jsonb)',
            actor,listing_id,version_id,patch),'22023');
        IF (SELECT to_jsonb(v) FROM public.listing_versions v WHERE id=version_id) IS DISTINCT FROM before_row THEN
            RAISE EXCEPTION 'Invalid null patch changed stored data';
        END IF;
    END LOOP;
    PERFORM pg_temp.expect_coordinate_error(format('UPDATE public.listing_versions SET latitude=NULL WHERE id=%L',version_id),'22023');
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"title":"[DEMO] omitted coordinates"}');
    IF NOT EXISTS(SELECT 1 FROM public.listing_versions WHERE id=version_id AND latitude=11 AND longitude=107) THEN
        RAISE EXCEPTION 'Omitted coordinates were reset';
    END IF;
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"latitude":null,"longitude":null}');
    IF NOT EXISTS(SELECT 1 FROM public.listing_versions WHERE id=version_id AND latitude IS NULL AND longitude IS NULL) THEN
        RAISE EXCEPTION 'Explicit pair removal failed';
    END IF;
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"latitude":10,"longitude":106}');
    PERFORM public.submit_my_listing_version(actor,listing_id,version_id);
    PERFORM public.moderate_listing_version(version_id,'a1300000-0000-4000-8000-000000000002','approved');
    -- The immutable-snapshot guard must still take precedence, not turn into input validation.
    PERFORM pg_temp.expect_coordinate_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,''{"latitude":null}''::jsonb)',
        actor,listing_id,version_id),'23514');
END;
$$;
RESET ROLE;
ROLLBACK;
BEGIN READ ONLY;
DO $$
BEGIN
    IF current_user<>session_user OR row_security_active('public.listing_versions')
        OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.user_roles)
        OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_versions)
        OR EXISTS(SELECT 1 FROM public.listing_moderation_logs)
        OR to_regprocedure('pg_temp.expect_coordinate_error(text,text)') IS NOT NULL THEN
        RAISE EXCEPTION 'Coordinate fixture/helper rollback failed';
    END IF;
    RAISE NOTICE '0013 coordinate RPC/direct-write/immutability and rollback checks passed';
END;
$$;
COMMIT;
