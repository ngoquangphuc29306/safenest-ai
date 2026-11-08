-- Fresh disposable LOCAL owner DB, sequential migrations 0001-0012 applied.
-- psql -X -v ON_ERROR_STOP=1 -c "SET safenest.test_environment='disposable_local'" -f <file>
-- Never hosted. Temporary functions, grants and every synthetic fixture ROLLBACK.
BEGIN;
DO $$
BEGIN
    IF current_setting('safenest.test_environment', true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user <> session_user
        OR EXISTS (SELECT 1 FROM auth.users) OR EXISTS (SELECT 1 FROM public.listings)
        OR EXISTS (SELECT 1 FROM public.listing_versions) OR EXISTS (SELECT 1 FROM public.contracts) THEN
        RAISE EXCEPTION 'Fresh named disposable local owner database required';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.listing_versions'::regclass
            AND conname = 'listing_versions_amenities_max_20' AND contype = 'c' AND convalidated) THEN
        RAISE EXCEPTION 'Apply and validate migration 0012 before this smoke test';
    END IF;
END;
$$;

CREATE FUNCTION pg_temp.expect_amenities_error(statement text, expected_state text,
    expected_constraint text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
DECLARE actual_constraint text;
BEGIN
    BEGIN
        EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN
        GET STACKED DIAGNOSTICS actual_constraint = CONSTRAINT_NAME;
        IF SQLSTATE <> expected_state THEN RAISE; END IF;
        IF expected_constraint IS NOT NULL AND actual_constraint IS DISTINCT FROM expected_constraint THEN
            RAISE EXCEPTION 'A different constraint masked the amenities assertion';
        END IF;
        RETURN;
    END;
    RAISE EXCEPTION 'Expected SQLSTATE %, but statement succeeded', expected_state;
END;
$$;
CREATE FUNCTION pg_temp.amenities_state() RETURNS jsonb LANGUAGE sql AS $$
    SELECT jsonb_build_object(
        'listings', (SELECT coalesce(jsonb_agg(to_jsonb(l) ORDER BY l.id), '[]') FROM public.listings l),
        'versions', (SELECT coalesce(jsonb_agg(to_jsonb(v) ORDER BY v.id), '[]') FROM public.listing_versions v),
        'logs', (SELECT coalesce(jsonb_agg(to_jsonb(l) ORDER BY l.id), '[]') FROM public.listing_moderation_logs l)
    );
$$;
-- Same-session temporary namespace already has implicit USAGE after SET ROLE.
GRANT EXECUTE ON FUNCTION pg_temp.expect_amenities_error(text,text,text),
    pg_temp.amenities_state() TO service_role;

INSERT INTO auth.users(id) VALUES
    ('a1200000-0000-4000-8000-000000000001'), ('a1200000-0000-4000-8000-000000000002');
INSERT INTO public.user_roles(user_id,role) VALUES
    ('a1200000-0000-4000-8000-000000000001','landlord'),
    ('a1200000-0000-4000-8000-000000000002','admin');
SET LOCAL ROLE service_role;
DO $$
DECLARE
    actor uuid := 'a1200000-0000-4000-8000-000000000001';
    admin_id uuid := 'a1200000-0000-4000-8000-000000000002';
    expected_constraint text := 'listing_versions_amenities_max_20';
    payload jsonb := '{"title":"[DEMO] amenities","address_line":"[DEMO]","province":"[DEMO]",
        "rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
    result jsonb; listing_id uuid; version_id uuid; direct_id uuid;
    values_array text[]; oversized text[]; n integer; before_state jsonb;
BEGIN
    result := public.create_my_listing(actor,payload);
    IF cardinality((SELECT amenities FROM public.listing_versions
        WHERE id=(result->'versions'->0->>'id')::uuid)) <> 0 THEN
        RAISE EXCEPTION 'Omitted amenities must default to an empty array';
    END IF;
    FOREACH n IN ARRAY ARRAY[0,1,20] LOOP
        values_array := ARRAY(SELECT 'amenity '||i FROM generate_series(1,n) i);
        result := public.create_my_listing(actor,payload||jsonb_build_object('amenities',values_array));
        listing_id := (result->>'id')::uuid;
        version_id := (result->'versions'->0->>'id')::uuid;
        IF (SELECT amenities FROM public.listing_versions WHERE id=version_id) IS DISTINCT FROM values_array THEN
            RAISE EXCEPTION 'RPC create changed valid amenities at count %',n;
        END IF;
        PERFORM public.patch_my_listing_version(actor,listing_id,version_id,
            jsonb_build_object('amenities',values_array));
        IF (SELECT amenities FROM public.listing_versions WHERE id=version_id) IS DISTINCT FROM values_array THEN
            RAISE EXCEPTION 'RPC patch changed valid amenities at count %',n;
        END IF;
        INSERT INTO public.listing_versions(listing_id,version_number,title,address_line,province,
            rent_vnd,area_m2,availability,amenities)
        VALUES(listing_id,2,'[DEMO] direct','[DEMO]','[DEMO]',3000000,20.5,'available',values_array)
        RETURNING id INTO direct_id;
        IF (SELECT amenities FROM public.listing_versions WHERE id=direct_id) IS DISTINCT FROM values_array THEN
            RAISE EXCEPTION 'Direct insert changed valid amenities at count %',n;
        END IF;
    END LOOP;
    oversized := ARRAY(SELECT 'amenity '||i FROM generate_series(1,21) i);
    before_state := pg_temp.amenities_state();
    PERFORM pg_temp.expect_amenities_error(format('SELECT public.create_my_listing(%L,%L::jsonb)',
        actor,payload||jsonb_build_object('amenities',oversized)), '23514',expected_constraint);
    IF pg_temp.amenities_state() IS DISTINCT FROM before_state THEN
        RAISE EXCEPTION 'Failed create left a listing or version behind';
    END IF;
    PERFORM pg_temp.expect_amenities_error(format('SELECT public.create_my_listing_version(%L,%L,%L::jsonb)',
        actor,listing_id,payload||jsonb_build_object('amenities',oversized)), '23514',expected_constraint);
    IF pg_temp.amenities_state() IS DISTINCT FROM before_state THEN
        RAISE EXCEPTION 'Failed new-version insert changed stored data';
    END IF;
    PERFORM pg_temp.expect_amenities_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,%L::jsonb)',
        actor,listing_id,version_id,jsonb_build_object('amenities',oversized)), '23514',expected_constraint);
    IF pg_temp.amenities_state() IS DISTINCT FROM before_state THEN
        RAISE EXCEPTION 'Failed RPC patch changed stored data';
    END IF;
    PERFORM pg_temp.expect_amenities_error(format('INSERT INTO public.listing_versions
        (listing_id,version_number,title,address_line,province,rent_vnd,area_m2,availability,amenities)
        VALUES(%L,99,''[DEMO] rejected'',''[DEMO]'',''[DEMO]'',3000000,20.5,''available'',%L::text[])',
        listing_id,oversized), '23514',expected_constraint);
    IF pg_temp.amenities_state() IS DISTINCT FROM before_state THEN
        RAISE EXCEPTION 'Failed direct insert changed stored data';
    END IF;
    PERFORM pg_temp.expect_amenities_error(format('UPDATE public.listing_versions SET amenities=%L::text[] WHERE id=%L',
        oversized,direct_id), '23514',expected_constraint);
    -- Count every element, not merely array_length(...,1), and count NULL elements too.
    PERFORM pg_temp.expect_amenities_error(format('UPDATE public.listing_versions
        SET amenities=array_fill(''wifi''::text,ARRAY[3,7]) WHERE id=%L',direct_id), '23514',expected_constraint);
    PERFORM pg_temp.expect_amenities_error(format('UPDATE public.listing_versions
        SET amenities=array_fill(NULL::text,ARRAY[21],ARRAY[0]) WHERE id=%L',direct_id), '23514',expected_constraint);
    PERFORM pg_temp.expect_amenities_error(format('UPDATE public.listing_versions SET amenities=NULL WHERE id=%L',
        direct_id), '23502');
    PERFORM pg_temp.expect_amenities_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,''{"amenities":null}''::jsonb)',
        actor,listing_id,version_id), '23502');
    IF pg_temp.amenities_state() IS DISTINCT FROM before_state THEN
        RAISE EXCEPTION 'Failed direct update or NULL write changed stored data';
    END IF;
    PERFORM public.patch_my_listing_version(actor,listing_id,version_id,'{"title":"[DEMO] retained amenities"}');
    IF (SELECT amenities FROM public.listing_versions WHERE id=version_id) IS DISTINCT FROM values_array THEN
        RAISE EXCEPTION 'Patch without amenities replaced the array';
    END IF;
    PERFORM public.submit_my_listing_version(actor,listing_id,version_id);
    PERFORM public.moderate_listing_version(version_id,admin_id,'approved');
    before_state := pg_temp.amenities_state();
    PERFORM pg_temp.expect_amenities_error(format('UPDATE public.listing_versions SET amenities=''{}'' WHERE id=%L',
        version_id), '23514');
    IF pg_temp.amenities_state() IS DISTINCT FROM before_state THEN
        RAISE EXCEPTION 'Approved snapshot was modified';
    END IF;
END;
$$;
RESET ROLE;
ROLLBACK;

BEGIN READ ONLY;
DO $$
BEGIN
    IF current_user <> session_user OR row_security_active('public.listing_versions') THEN
        RAISE EXCEPTION 'Check cleanup as owner without RLS hiding fixtures';
    END IF;
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.user_roles)
        OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_versions)
        OR EXISTS(SELECT 1 FROM public.listing_moderation_logs)
        OR to_regprocedure('pg_temp.amenities_state()') IS NOT NULL
        OR to_regprocedure('pg_temp.expect_amenities_error(text,text,text)') IS NOT NULL THEN
        RAISE EXCEPTION '0012 smoke fixtures or temporary helpers were not rolled back';
    END IF;
    RAISE NOTICE '0012 amenities RPC/direct-write/immutability and rollback assertions passed';
END;
$$;
COMMIT;
