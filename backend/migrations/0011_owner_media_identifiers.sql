-- Additive owner DTO: snapshot id remains; media_id is reusable only by the verified owner.
BEGIN;
CREATE OR REPLACE FUNCTION safenest_private.managed_version(p_version_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT (to_jsonb(v)-ARRAY['listing_id','reviewed_by','reviewed_at','submitted_at','created_at'])
        ||jsonb_build_object('images',coalesce((SELECT jsonb_agg(jsonb_build_object('id',i.id,
            'media_id',m.id,'display_order',i.display_order,'alt_text',i.alt_text) ORDER BY i.display_order,i.id)
            FROM public.listing_images i JOIN public.listings l ON l.id=v.listing_id
            LEFT JOIN public.listing_media m ON m.storage_path=i.storage_path AND m.listing_id=v.listing_id
                AND m.owner_id=l.landlord_id AND m.upload_status='ready' WHERE i.listing_version_id=v.id),'[]'::jsonb),
            'costs',coalesce((SELECT jsonb_agg(to_jsonb(c)-ARRAY['id','listing_version_id'] ORDER BY c.cost_type)
            FROM public.listing_costs c WHERE c.listing_version_id=v.id),'[]'::jsonb))
        FROM public.listing_versions v WHERE v.id=p_version_id;
$$;
CREATE FUNCTION public.list_my_listing_media(p_actor_id uuid,p_listing_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE='22023'; END IF;
    RETURN coalesce((SELECT jsonb_agg(safenest_private.listing_file_projection(m)-ARRAY['storage_path','owner_id','resource_id'] ORDER BY m.created_at,m.id)
        FROM (SELECT * FROM public.listing_media WHERE listing_id=p_listing_id AND owner_id=p_actor_id AND upload_status='ready'
        ORDER BY created_at,id LIMIT p_limit OFFSET p_offset) m),'[]'::jsonb);
END $$;
REVOKE ALL ON FUNCTION public.list_my_listing_media(uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_my_listing_media(uuid,uuid,integer,integer) TO service_role;
REVOKE ALL ON FUNCTION safenest_private.managed_version(uuid) FROM PUBLIC,anon,authenticated,service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
