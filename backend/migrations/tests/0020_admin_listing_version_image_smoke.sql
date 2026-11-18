-- Fresh disposable LOCAL only (apply bootstrap, 0001-0020 as owner). Fixtures and temporary privileges roll back.
-- Never run on Supabase. Checks get_admin_listing_version_image: admin success + projection, role refusals (42501),
-- and P0002 for wrong version, draft version, other listing's media with a shared storage_path, and non-ready media.
-- Note: listing_media.storage_path is UNIQUE, so two media rows cannot share a path; the cross-listing case is an image row
-- (no FK to media) whose storage_path points at another listing's media, which m.listing_id=v.listing_id must reject.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR EXISTS(SELECT 1 FROM auth.users)
        OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_media) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
    IF to_regprocedure('public.get_admin_listing_version_image(uuid,uuid,uuid)') IS NULL THEN
        RAISE EXCEPTION '0020 is not applied'; END IF;
END $$;
CREATE FUNCTION pg_temp.expect_error(statement text, expected text) RETURNS void
LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected SQLSTATE %, command succeeded',expected;
END $$;
REVOKE ALL ON FUNCTION pg_temp.expect_error(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pg_temp.expect_error(text,text) TO service_role;

-- owners o1..o5 (landlords, one listing each), admin, tenant
INSERT INTO auth.users(id) SELECT ('a2000000-0000-4000-8000-00000000000'||n)::uuid FROM generate_series(1,7) n;
INSERT INTO public.user_roles(user_id,role) SELECT ('a2000000-0000-4000-8000-00000000000'||n)::uuid,'landlord' FROM generate_series(1,5) n;
INSERT INTO public.user_roles(user_id,role) VALUES ('a2000000-0000-4000-8000-000000000006','admin'),
    ('a2000000-0000-4000-8000-000000000007','tenant');

SET LOCAL ROLE service_role;
DO $$
DECLARE n integer; owner_id uuid; l uuid; data jsonb:='{"title":"[DEMO] admin image","address_line":"[DEMO]","province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
BEGIN
    FOR n IN 1..5 LOOP
        owner_id:=('a2000000-0000-4000-8000-00000000000'||n)::uuid;
        l:=(public.create_my_listing(owner_id,data)->>'id')::uuid;
        PERFORM public.prepare_listing_media(owner_id,l,('a2100000-0000-4000-8000-00000000000'||n)::uuid,'[DEMO].png','image/png',40);
        -- media 5 stays pending; the others become ready
        IF n<5 THEN PERFORM public.transition_listing_media(owner_id,l,('a2100000-0000-4000-8000-00000000000'||n)::uuid,'ready'); END IF;
    END LOOP;
END $$;
RESET ROLE;

-- Draft-version image rows (direct: listing_images has no FK to media). Image n -> media n, except:
--   image 3 points at media 1 (another listing's file); image 5 points at the pending media 5.
INSERT INTO public.listing_images(id,listing_version_id,storage_path,display_order,alt_text)
SELECT ('a2200000-0000-4000-8000-00000000000'||n)::uuid, v.id,
       (SELECT storage_path FROM public.listing_media WHERE id=('a2100000-0000-4000-8000-00000000000'||CASE WHEN n=3 THEN 1 ELSE n END)::uuid),
       0,'[DEMO]'
FROM generate_series(1,5) n JOIN public.listings l ON l.landlord_id=('a2000000-0000-4000-8000-00000000000'||n)::uuid
JOIN public.listing_versions v ON v.listing_id=l.id;

-- submit listings 1,2,3,5 (listing 4 stays a draft)
SET LOCAL ROLE service_role;
DO $$
DECLARE n integer; owner_id uuid; l uuid; v uuid;
BEGIN
    FOREACH n IN ARRAY ARRAY[1,2,3,5] LOOP
        owner_id:=('a2000000-0000-4000-8000-00000000000'||n)::uuid;
        SELECT x.id,y.id INTO l,v FROM public.listings x JOIN public.listing_versions y ON y.listing_id=x.id WHERE x.landlord_id=owner_id;
        PERFORM public.submit_my_listing_version(owner_id,l,v);
    END LOOP;
END $$;

DO $$
DECLARE admin_id uuid:='a2000000-0000-4000-8000-000000000006'; tenant_id uuid:='a2000000-0000-4000-8000-000000000007';
    owner1 uuid:='a2000000-0000-4000-8000-000000000001'; v1 uuid; v2 uuid; v3 uuid; v4 uuid; v5 uuid; i1 uuid:='a2200000-0000-4000-8000-000000000001';
    i2 uuid:='a2200000-0000-4000-8000-000000000002'; i3 uuid:='a2200000-0000-4000-8000-000000000003';
    i4 uuid:='a2200000-0000-4000-8000-000000000004'; i5 uuid:='a2200000-0000-4000-8000-000000000005'; r jsonb;
BEGIN
    SELECT y.id INTO v1 FROM public.listing_versions y JOIN public.listings x ON x.id=y.listing_id WHERE x.landlord_id=owner1;
    SELECT y.id INTO v2 FROM public.listing_versions y JOIN public.listings x ON x.id=y.listing_id WHERE x.landlord_id='a2000000-0000-4000-8000-000000000002';
    SELECT y.id INTO v3 FROM public.listing_versions y JOIN public.listings x ON x.id=y.listing_id WHERE x.landlord_id='a2000000-0000-4000-8000-000000000003';
    SELECT y.id INTO v4 FROM public.listing_versions y JOIN public.listings x ON x.id=y.listing_id WHERE x.landlord_id='a2000000-0000-4000-8000-000000000004';
    SELECT y.id INTO v5 FROM public.listing_versions y JOIN public.listings x ON x.id=y.listing_id WHERE x.landlord_id='a2000000-0000-4000-8000-000000000005';
    IF (SELECT status FROM public.listing_versions WHERE id=v4)<>'draft' OR (SELECT status FROM public.listing_versions WHERE id=v1)='draft' THEN
        RAISE EXCEPTION 'Fixture states wrong'; END IF;

    -- success: admin reads the ready image of a pending_review version
    r:=public.get_admin_listing_version_image(admin_id,v1,i1);
    IF r->>'file_id'<>'a2100000-0000-4000-8000-000000000001' OR r->>'owner_id'<>owner1::text
        OR r->>'upload_status'<>'ready' OR r->>'detected_content_type'<>'image/png' OR (r->>'size_bytes')::int<>40
        OR r->>'original_filename'<>'[DEMO].png' OR r->>'resource_id'<>(SELECT listing_id::text FROM public.listing_versions WHERE id=v1)
        OR r->>'storage_path'<>(SELECT storage_path FROM public.listing_media WHERE id='a2100000-0000-4000-8000-000000000001') THEN
        RAISE EXCEPTION 'Wrong admin image projection: %',r; END IF;

    -- role refusals
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',owner1,v1,i1),'42501');
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',tenant_id,v1,i1),'42501');
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(NULL,%L,%L)',v1,i1),'42501');
    -- image of version 2 requested through version 1
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',admin_id,v1,i2),'P0002');
    PERFORM public.get_admin_listing_version_image(admin_id,v2,i2);
    -- draft version
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',admin_id,v4,i4),'P0002');
    -- image whose storage_path belongs to ANOTHER listing's ready media
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',admin_id,v3,i3),'P0002');
    -- pending media
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',admin_id,v5,i5),'P0002');
    -- unknown ids
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',admin_id,gen_random_uuid(),i1),'P0002');
    PERFORM pg_temp.expect_error(format('SELECT public.get_admin_listing_version_image(%L,%L,%L)',admin_id,v1,gen_random_uuid()),'P0002');
END $$;
RESET ROLE;

DO $$ DECLARE f oid:='public.get_admin_listing_version_image(uuid,uuid,uuid)'::regprocedure; BEGIN
    IF has_function_privilege('anon',f,'EXECUTE') OR has_function_privilege('authenticated',f,'EXECUTE')
        OR NOT has_function_privilege('service_role',f,'EXECUTE') THEN RAISE EXCEPTION 'Unexpected EXECUTE grants'; END IF;
    IF NOT (SELECT prosecdef AND provolatile='s' AND proconfig=ARRAY['search_path=""'] FROM pg_proc WHERE oid=f) THEN
        RAISE EXCEPTION 'Function attributes changed'; END IF;
END $$;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_media) THEN
        RAISE EXCEPTION '0020 fixture rollback failed'; END IF;
    RAISE NOTICE '0020 admin listing version image smoke and rollback assertions passed';
END $$;
