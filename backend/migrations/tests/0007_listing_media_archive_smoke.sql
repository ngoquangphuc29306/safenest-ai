-- Fresh named disposable LOCAL validation only, after 0001..0007. All fixtures rollback.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() NOT LIKE 'safenest_mvp_validation_%' OR current_user<>session_user
        OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_media) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
END $$;
CREATE FUNCTION pg_temp.expect_media_error(statement text,expected text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE=expected THEN RETURN; END IF; RAISE; END;
    RAISE EXCEPTION 'Expected SQLSTATE %',expected;
END $$;
GRANT EXECUTE ON FUNCTION pg_temp.expect_media_error(text,text) TO service_role;
INSERT INTO auth.users(id) VALUES ('97000000-0000-4000-8000-000000000001'),
    ('97000000-0000-4000-8000-000000000002'),('97000000-0000-4000-8000-000000000003');
INSERT INTO public.user_roles(user_id,role) VALUES ('97000000-0000-4000-8000-000000000001','landlord'),
    ('97000000-0000-4000-8000-000000000002','landlord'),('97000000-0000-4000-8000-000000000003','admin');
SET LOCAL ROLE service_role;
DO $$
DECLARE owner_id uuid:='97000000-0000-4000-8000-000000000001'; other_id uuid:='97000000-0000-4000-8000-000000000002';
    admin_id uuid:='97000000-0000-4000-8000-000000000003'; l uuid; v uuid; other_l uuid; image_id uuid; file_id uuid:=gen_random_uuid();
    result jsonb; data jsonb:='{"title":"[DEMO] media","address_line":"[DEMO]","province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
BEGIN
    result:=public.create_my_listing(owner_id,data); l:=(result->>'id')::uuid;v:=(result->'versions'->0->>'id')::uuid;
    result:=public.create_my_listing(other_id,data);other_l:=(result->>'id')::uuid;
    PERFORM pg_temp.expect_media_error(format('SELECT public.prepare_listing_media(%L,%L,%L,''x.jpg'',''image/jpeg'',10)',other_id,l,file_id),'P0002');
    PERFORM pg_temp.expect_media_error(format('SELECT public.prepare_listing_media(%L,%L,%L,''x.pdf'',''application/pdf'',10)',owner_id,l,file_id),'23502');
    PERFORM public.prepare_listing_media(owner_id,l,file_id,'[DEMO].png','image/png',40);
    PERFORM pg_temp.expect_media_error(format('SELECT public.get_owned_listing_media(%L,%L,%L)',owner_id,l,file_id),'P0002');
    PERFORM public.transition_listing_media(owner_id,l,file_id,'ready');
    PERFORM public.get_owned_listing_media(owner_id,l,file_id);
    PERFORM pg_temp.expect_media_error(format('SELECT public.get_owned_listing_media(%L,%L,%L)',other_id,l,file_id),'P0002');
    PERFORM public.patch_my_listing_version(owner_id,l,v,jsonb_build_object('images',jsonb_build_array(jsonb_build_object('media_id',file_id,'display_order',0,'alt_text','[DEMO]'))));
    PERFORM pg_temp.expect_media_error(format('SELECT public.transition_listing_media(%L,%L,%L,''cleanup_required'')',owner_id,l,file_id),'23514');
    PERFORM pg_temp.expect_media_error(format('SELECT public.list_public_room_images(%L)',l),'P0002');
    PERFORM public.submit_my_listing_version(owner_id,l,v);PERFORM public.moderate_listing_version(v,admin_id,'approved');
    PERFORM public.set_my_listing_visibility(owner_id,l,true);
    result:=public.list_public_room_images(l);
    IF jsonb_array_length(result)<>1 OR result->0 ? 'storage_path' THEN RAISE EXCEPTION 'Unsafe image projection'; END IF;
    image_id:=(result->0->>'image_id')::uuid;
    IF public.get_public_room_image(l,image_id)->>'file_id'<>file_id::text THEN RAISE EXCEPTION 'Wrong image asset'; END IF;
    PERFORM pg_temp.expect_media_error(format('SELECT public.get_public_room_image(%L,%L)',other_l,image_id),'P0002');
    PERFORM public.set_listing_admin_block(l,admin_id,true,'[DEMO] private');
    PERFORM pg_temp.expect_media_error(format('SELECT public.get_public_room_image(%L,%L)',l,image_id),'P0002');
    PERFORM public.set_listing_admin_block(l,admin_id,false,'[DEMO] unblocked');
    PERFORM pg_temp.expect_media_error(format('SELECT public.archive_my_listing(%L,%L)',other_id,l),'P0002');
    PERFORM public.archive_my_listing(owner_id,l);PERFORM public.archive_my_listing(owner_id,l);
    PERFORM pg_temp.expect_media_error(format('SELECT public.get_my_listing(%L,%L)',owner_id,l),'P0002');
    PERFORM pg_temp.expect_media_error(format('SELECT public.set_my_listing_visibility(%L,%L,true)',owner_id,l),'P0002');
    PERFORM pg_temp.expect_media_error(format('SELECT public.list_public_room_images(%L)',l),'P0002');
    IF public.list_my_listings(owner_id,21,0)<>'[]'::jsonb OR EXISTS(SELECT 1 FROM public.public_room_versions WHERE listing_id=l) THEN
        RAISE EXCEPTION 'Archive still exposed'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN
    IF (SELECT count(*) FROM public.audit_logs WHERE action='listing_archived')<>1 THEN RAISE EXCEPTION 'Archive audit idempotency failed'; END IF;
    IF NOT EXISTS(SELECT 1 FROM public.listings WHERE deleted_at IS NOT NULL) THEN RAISE EXCEPTION 'Archive marker missing'; END IF;
    IF EXISTS(SELECT 1 FROM public.listing_versions v JOIN public.listings l ON l.id=v.listing_id
        WHERE l.deleted_at IS NOT NULL AND v.status IN ('approved','pending_review')) THEN RAISE EXCEPTION 'Published snapshot not withdrawn'; END IF;
    PERFORM pg_temp.expect_media_error('UPDATE public.listings SET deleted_at=NULL WHERE deleted_at IS NOT NULL','23514');
END $$;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_media)
        OR EXISTS(SELECT 1 FROM public.audit_logs) THEN RAISE EXCEPTION 'Media/archive fixture rollback failed'; END IF;
    RAISE NOTICE '0007 media/archive smoke and rollback assertions passed';
END $$;
