-- Synthetic fixtures only; fresh disposable LOCAL database; ON_ERROR_STOP=1.
BEGIN;
DO $$ BEGIN
 IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
 OR current_database() NOT LIKE 'safenest_mvp_validation_%' OR current_user<>session_user
 OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.contracts)
 OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.review_executions) THEN
 RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
END $$;

INSERT INTO auth.users(id) VALUES('a2000000-0000-4000-8000-000000000001'),('a2000000-0000-4000-8000-000000000002');
INSERT INTO public.user_roles(user_id,role) SELECT id,'landlord' FROM auth.users;
SET LOCAL ROLE service_role;
DO $$ DECLARE owner_id uuid:='a2000000-0000-4000-8000-000000000001'; other_id uuid:='a2000000-0000-4000-8000-000000000002';
 l uuid; v uuid; fid uuid:=gen_random_uuid(); snapshot_id uuid; result jsonb; rows jsonb;
 data jsonb:='{"title":"[DEMO] reusable media","address_line":"[DEMO]","province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
BEGIN
 result:=public.create_my_listing(owner_id,data);l:=(result->>'id')::uuid;v:=(result->'versions'->0->>'id')::uuid;
 PERFORM public.prepare_listing_media(owner_id,l,fid,'[DEMO].png','image/png',40);
 IF public.list_my_listing_media(owner_id,l,21,0)<>'[]'::jsonb THEN RAISE EXCEPTION 'Pending asset exposed'; END IF;
 PERFORM public.transition_listing_media(owner_id,l,fid,'ready');
 rows:=public.list_my_listing_media(owner_id,l,21,0);
 IF jsonb_array_length(rows)<>1 OR rows->0->>'file_id'<>fid::text OR rows->0 ?| ARRAY['storage_path','owner_id','resource_id'] THEN RAISE EXCEPTION 'Unsafe reload projection'; END IF;
 BEGIN PERFORM public.list_my_listing_media(other_id,l,21,0); RAISE EXCEPTION 'Cross-owner media leak'; EXCEPTION WHEN SQLSTATE 'P0002' THEN NULL; END;
 BEGIN PERFORM public.list_my_listing_media(owner_id,l,0,0); RAISE EXCEPTION 'Invalid pagination accepted'; EXCEPTION WHEN SQLSTATE '22023' THEN NULL; END;
 result:=public.patch_my_listing_version(owner_id,l,v,jsonb_build_object('images',jsonb_build_array(jsonb_build_object('media_id',fid,'display_order',0))));
 result:=public.get_my_listing(owner_id,l);
 IF result->'versions'->0->'images'->0->>'media_id'<>fid::text OR result->'versions'->0->'images'->0 ? 'storage_path' THEN RAISE EXCEPTION 'Missing owner mapping'; END IF;
 snapshot_id:=(result->'versions'->0->'images'->0->>'id')::uuid;
 result:=public.create_my_listing_version(owner_id,l,data||jsonb_build_object('images',jsonb_build_array(jsonb_build_object('media_id',fid,'display_order',0))));
 IF result->'versions'->0->'images'->0->>'media_id'<>fid::text OR (result->'versions'->0->'images'->0->>'id')::uuid=snapshot_id THEN RAISE EXCEPTION 'Reattach did not preserve asset/new snapshot identity'; END IF;
 IF public.list_my_listing_media(owner_id,l,1,1)<>'[]'::jsonb THEN RAISE EXCEPTION 'Offset ignored'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings) OR EXISTS(SELECT 1 FROM public.listing_media) THEN RAISE EXCEPTION 'Owner media fixture rollback failed'; END IF;
 RAISE NOTICE '0011 owner media reload/reattach and rollback assertions passed';
END $$;
