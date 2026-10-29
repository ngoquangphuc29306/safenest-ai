-- NEW prototype after 0007. Bounded owner projections; no change to public rooms API.
BEGIN;
CREATE FUNCTION safenest_private.managed_version(p_version_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT (to_jsonb(v)-ARRAY['listing_id','reviewed_by','reviewed_at','submitted_at','created_at'])
        ||jsonb_build_object('images',coalesce((SELECT jsonb_agg(jsonb_build_object('id',i.id,
            'display_order',i.display_order,'alt_text',i.alt_text) ORDER BY i.display_order,i.id)
            FROM public.listing_images i WHERE i.listing_version_id=v.id),'[]'::jsonb),
            'costs',coalesce((SELECT jsonb_agg(to_jsonb(c)-ARRAY['id','listing_version_id'] ORDER BY c.cost_type)
            FROM public.listing_costs c WHERE c.listing_version_id=v.id),'[]'::jsonb))
        FROM public.listing_versions v WHERE v.id=p_version_id;
$$;
CREATE OR REPLACE FUNCTION safenest_private.managed_listing(p_listing_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT jsonb_build_object('id',l.id,'landlord_visibility',l.landlord_visibility,
        'current_public_version_id',l.current_public_version_id,'admin_blocked',l.admin_hidden_at IS NOT NULL,
        'created_at',l.created_at,'versions_has_more',EXISTS(SELECT 1 FROM public.listing_versions
            WHERE listing_id=l.id ORDER BY version_number DESC OFFSET 10 LIMIT 1),
        'versions',coalesce((SELECT jsonb_agg(safenest_private.managed_version(x.id) ORDER BY x.version_number DESC)
            FROM (SELECT id,version_number FROM public.listing_versions WHERE listing_id=l.id ORDER BY version_number DESC LIMIT 10) x),'[]'::jsonb))
        FROM public.listings l WHERE l.id=p_listing_id;
$$;
CREATE OR REPLACE FUNCTION public.list_my_listings(p_actor_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE='22023'; END IF;
    RETURN coalesce((SELECT jsonb_agg(to_jsonb(x) ORDER BY x.created_at DESC,x.id) FROM (
        SELECT l.id,l.landlord_visibility,l.current_public_version_id,l.admin_hidden_at IS NOT NULL AS admin_blocked,
            l.created_at,v.title,v.status AS latest_version_status FROM public.listings l
        LEFT JOIN LATERAL (SELECT title,status FROM public.listing_versions WHERE listing_id=l.id ORDER BY version_number DESC LIMIT 1) v ON true
        WHERE l.landlord_id=p_actor_id AND l.deleted_at IS NULL ORDER BY l.created_at DESC,l.id LIMIT p_limit OFFSET p_offset
    ) x),'[]'::jsonb);
END;
$$;
CREATE FUNCTION public.list_my_listing_versions(p_actor_id uuid,p_listing_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE='22023'; END IF;
    RETURN coalesce((SELECT jsonb_agg(safenest_private.managed_version(x.id) ORDER BY x.version_number DESC)
        FROM (SELECT id,version_number FROM public.listing_versions WHERE listing_id=p_listing_id
            ORDER BY version_number DESC LIMIT p_limit OFFSET p_offset) x),'[]'::jsonb);
END;
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA safenest_private FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.list_my_listing_versions(uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_my_listing_versions(uuid,uuid,integer,integer) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
