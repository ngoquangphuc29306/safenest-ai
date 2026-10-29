-- NEW, prepared only. Apply after 0002; does not depend on the reserved DRAFT 0003.
-- Review exact HTTP/activation/media choices in docs/backend/MVP_IMPLEMENTATION.md first.
-- Never run at application startup. Existing 0001/0002/0003 are unchanged.
BEGIN;

CREATE FUNCTION public.update_my_profile(p_actor_id uuid, p_patch jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE full_name_value text; phone_value text; consent_at timestamptz;
BEGIN
    IF p_actor_id IS NULL OR NOT EXISTS (SELECT 1 FROM auth.users WHERE id = p_actor_id) THEN
        RAISE EXCEPTION 'Actor required' USING ERRCODE = '42501';
    END IF;
    IF jsonb_typeof(p_patch) IS DISTINCT FROM 'object'
       OR p_patch - ARRAY['full_name', 'phone', 'phone_sharing_consent'] <> '{}'::jsonb THEN
        RAISE EXCEPTION 'Invalid profile fields' USING ERRCODE = '22023';
    END IF;
    INSERT INTO public.profiles (user_id) VALUES (p_actor_id) ON CONFLICT DO NOTHING;
    SELECT full_name,phone,phone_sharing_consent_at INTO STRICT full_name_value,phone_value,consent_at
        FROM public.profiles WHERE user_id = p_actor_id FOR UPDATE;
    IF p_patch ? 'full_name' THEN
        IF jsonb_typeof(p_patch->'full_name') NOT IN ('string', 'null') THEN
            RAISE EXCEPTION 'Invalid name' USING ERRCODE = '22023';
        END IF;
        full_name_value := nullif(btrim(p_patch->>'full_name'), '');
        IF length(full_name_value) > 200 THEN
            RAISE EXCEPTION 'Invalid name' USING ERRCODE = '22023';
        END IF;
    END IF;
    IF p_patch ? 'phone' THEN
        IF jsonb_typeof(p_patch->'phone') NOT IN ('string', 'null') THEN
            RAISE EXCEPTION 'Invalid phone' USING ERRCODE = '22023';
        END IF;
        IF phone_value IS DISTINCT FROM p_patch->>'phone' THEN consent_at := NULL; END IF;
        phone_value := p_patch->>'phone';
        IF phone_value IS NOT NULL AND phone_value !~ '^\+?[0-9]{8,15}$' THEN
            RAISE EXCEPTION 'Invalid phone' USING ERRCODE = '22023';
        END IF;
    END IF;
    IF p_patch ? 'phone_sharing_consent' THEN
        IF jsonb_typeof(p_patch->'phone_sharing_consent') IS DISTINCT FROM 'boolean' THEN
            RAISE EXCEPTION 'Invalid consent' USING ERRCODE = '22023';
        END IF;
        IF (p_patch->>'phone_sharing_consent')::boolean AND phone_value IS NULL THEN
            RAISE EXCEPTION 'Phone required for consent' USING ERRCODE = '22023';
        END IF;
        consent_at := CASE WHEN (p_patch->>'phone_sharing_consent')::boolean THEN now() END;
    END IF;
    UPDATE public.profiles SET full_name = full_name_value, phone = phone_value,
        phone_sharing_consent_at = consent_at WHERE user_id = p_actor_id;
END;
$$;

CREATE FUNCTION public.activate_my_role(p_actor_id uuid, p_role text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF p_actor_id IS NULL OR p_role IS NULL OR p_role NOT IN ('tenant', 'landlord')
       OR NOT EXISTS (SELECT 1 FROM auth.users WHERE id = p_actor_id) THEN
        RAISE EXCEPTION 'Non-admin role required' USING ERRCODE = '42501';
    END IF;
    -- Prototype activation policy: explicitly requested tenant/landlord only, never admin.
    INSERT INTO public.user_roles (user_id, role, granted_by)
        VALUES (p_actor_id, p_role::public.app_role, p_actor_id) ON CONFLICT DO NOTHING;
END;
$$;

CREATE FUNCTION safenest_private.require_app_role(p_actor_id uuid, p_role public.app_role)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF p_actor_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM public.user_roles WHERE user_id = p_actor_id AND role = p_role
    ) THEN RAISE EXCEPTION 'Role required' USING ERRCODE = '42501'; END IF;
END;
$$;

CREATE FUNCTION safenest_private.lock_owned_listing(p_actor_id uuid, p_listing_id uuid)
RETURNS public.listings LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE l public.listings;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id, 'landlord');
    SELECT * INTO l FROM public.listings WHERE id = p_listing_id AND landlord_id = p_actor_id FOR UPDATE;
    IF l.id IS NULL THEN RAISE EXCEPTION 'Listing unavailable' USING ERRCODE = 'P0002'; END IF;
    RETURN l;
END;
$$;

-- Managed projection contains no storage paths, actor IDs or credentials.
CREATE FUNCTION safenest_private.managed_listing(p_listing_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT jsonb_build_object('id', l.id, 'landlord_visibility', l.landlord_visibility,
        'current_public_version_id', l.current_public_version_id,
        'admin_blocked', l.admin_hidden_at IS NOT NULL, 'created_at', l.created_at,
        'versions', coalesce((SELECT jsonb_agg(
            (to_jsonb(v) - ARRAY['listing_id','reviewed_by','reviewed_at','submitted_at','created_at'])
            || jsonb_build_object(
                'images', coalesce((SELECT jsonb_agg(jsonb_build_object('id', i.id,
                    'display_order', i.display_order, 'alt_text', i.alt_text) ORDER BY i.display_order)
                    FROM public.listing_images i WHERE i.listing_version_id = v.id), '[]'::jsonb),
                'costs', coalesce((SELECT jsonb_agg(to_jsonb(c) - ARRAY['id','listing_version_id'] ORDER BY c.cost_type)
                    FROM public.listing_costs c WHERE c.listing_version_id = v.id), '[]'::jsonb))
            ORDER BY v.version_number DESC)
            FROM public.listing_versions v WHERE v.listing_id = l.id), '[]'::jsonb))
    FROM public.listings l WHERE l.id = p_listing_id;
$$;

-- Unpublished images also remain private. Bucket provisioning is a separate approved action.
ALTER TABLE public.listings ADD CONSTRAINT listings_id_landlord_unique UNIQUE (id, landlord_id);
CREATE TABLE public.listing_media (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id uuid NOT NULL,
    owner_id uuid NOT NULL REFERENCES auth.users(id),
    storage_path text NOT NULL UNIQUE,
    content_type text NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png')),
    size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 5242880),
    upload_status text NOT NULL DEFAULT 'pending' CHECK (upload_status IN ('pending','ready','cleanup_required')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (listing_id, owner_id) REFERENCES public.listings(id, landlord_id),
    CHECK (storage_path = owner_id::text || '/' || listing_id::text || '/' || id::text || '/source.' ||
        CASE content_type WHEN 'image/jpeg' THEN 'jpg' ELSE 'png' END)
);
ALTER TABLE public.listing_media ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.listing_media FROM PUBLIC, anon, authenticated, service_role;
-- Only backend metadata reads; writes go through owner-checked RPCs.
GRANT SELECT ON public.listing_media TO service_role;

CREATE FUNCTION safenest_private.write_draft(p_version_id uuid, p_content jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE v public.listing_versions; item jsonb; media public.listing_media;
BEGIN
    IF jsonb_typeof(p_content) IS DISTINCT FROM 'object' OR p_content - ARRAY[
        'title','description','address_line','province','district','ward','latitude','longitude',
        'rent_vnd','deposit_vnd','area_m2','availability','available_from','amenities','images','costs'
    ] <> '{}'::jsonb THEN RAISE EXCEPTION 'Invalid snapshot fields' USING ERRCODE = '22023'; END IF;
    SELECT * INTO v FROM public.listing_versions WHERE id = p_version_id FOR UPDATE;
    IF v.id IS NULL THEN RAISE EXCEPTION 'Version unavailable' USING ERRCODE = 'P0002'; END IF;
    IF v.status <> 'draft' THEN RAISE EXCEPTION 'Draft required' USING ERRCODE = '23514'; END IF;
    v := jsonb_populate_record(v, p_content - ARRAY['images','costs']);
    UPDATE public.listing_versions SET title=v.title, description=v.description,
        address_line=v.address_line, province=v.province, district=v.district, ward=v.ward,
        latitude=v.latitude, longitude=v.longitude, rent_vnd=v.rent_vnd, deposit_vnd=v.deposit_vnd,
        area_m2=v.area_m2, availability=v.availability, available_from=v.available_from,
        amenities=v.amenities WHERE id=p_version_id;
    IF p_content ? 'costs' THEN
        IF jsonb_typeof(p_content->'costs') IS DISTINCT FROM 'array' THEN
            RAISE EXCEPTION 'Costs must be an array' USING ERRCODE = '22023';
        END IF;
        DELETE FROM public.listing_costs WHERE listing_version_id=p_version_id;
        FOR item IN SELECT value FROM jsonb_array_elements(p_content->'costs') LOOP
            IF jsonb_typeof(item) IS DISTINCT FROM 'object' OR item - ARRAY[
                'cost_type','disclosure_status','amount_vnd','billing_period','notes'] <> '{}'::jsonb THEN
                RAISE EXCEPTION 'Invalid cost fields' USING ERRCODE = '22023';
            END IF;
            INSERT INTO public.listing_costs (listing_version_id,cost_type,disclosure_status,amount_vnd,billing_period,notes)
                VALUES (p_version_id,item->>'cost_type',(item->>'disclosure_status')::public.cost_disclosure_status,
                    (item->>'amount_vnd')::bigint,item->>'billing_period',item->>'notes');
        END LOOP;
    END IF;
    IF p_content ? 'images' THEN
        IF jsonb_typeof(p_content->'images') IS DISTINCT FROM 'array' THEN
            RAISE EXCEPTION 'Images must be an array' USING ERRCODE = '22023';
        END IF;
        DELETE FROM public.listing_images WHERE listing_version_id=p_version_id;
        FOR item IN SELECT value FROM jsonb_array_elements(p_content->'images') LOOP
            IF jsonb_typeof(item) IS DISTINCT FROM 'object'
                OR item - ARRAY['media_id','display_order','alt_text'] <> '{}'::jsonb THEN
                RAISE EXCEPTION 'Invalid image fields' USING ERRCODE = '22023';
            END IF;
            SELECT * INTO media FROM public.listing_media
                WHERE id=(item->>'media_id')::uuid AND listing_id=v.listing_id AND upload_status='ready';
            IF media.id IS NULL THEN RAISE EXCEPTION 'Image unavailable' USING ERRCODE = 'P0002'; END IF;
            INSERT INTO public.listing_images (listing_version_id,storage_path,display_order,alt_text)
                VALUES (p_version_id,media.storage_path,(item->>'display_order')::integer,item->>'alt_text');
        END LOOP;
    END IF;
END;
$$;

CREATE FUNCTION safenest_private.insert_draft(p_listing_id uuid, p_content jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE v public.listing_versions; version_id uuid; number integer;
BEGIN
    -- Caller holds the listing lock: max+1 is serialized across all API writers.
    v := jsonb_populate_record(NULL::public.listing_versions, p_content - ARRAY['images','costs']);
    SELECT coalesce(max(version_number),0)+1 INTO number FROM public.listing_versions WHERE listing_id=p_listing_id;
    INSERT INTO public.listing_versions (listing_id,version_number,title,description,address_line,
        province,district,ward,latitude,longitude,rent_vnd,deposit_vnd,area_m2,availability,available_from,amenities)
    VALUES (p_listing_id,number,v.title,coalesce(v.description,''),v.address_line,v.province,v.district,v.ward,
        v.latitude,v.longitude,v.rent_vnd,v.deposit_vnd,v.area_m2,v.availability,v.available_from,coalesce(v.amenities,'{}'))
    RETURNING id INTO version_id;
    PERFORM safenest_private.write_draft(version_id,p_content);
    RETURN version_id;
END;
$$;

CREATE FUNCTION public.get_my_listing(p_actor_id uuid, p_listing_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    RETURN safenest_private.managed_listing(p_listing_id);
END;
$$;

CREATE FUNCTION public.list_my_listings(p_actor_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE = '22023';
    END IF;
    RETURN coalesce((SELECT jsonb_agg(safenest_private.managed_listing(x.id) ORDER BY x.created_at DESC,x.id)
        FROM (SELECT id,created_at FROM public.listings WHERE landlord_id=p_actor_id
              ORDER BY created_at DESC,id LIMIT p_limit OFFSET p_offset) x),'[]'::jsonb);
END;
$$;

CREATE FUNCTION public.create_my_listing(p_actor_id uuid,p_content jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE listing_id uuid;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    INSERT INTO public.listings (landlord_id) VALUES (p_actor_id) RETURNING id INTO listing_id;
    PERFORM safenest_private.insert_draft(listing_id,p_content);
    RETURN safenest_private.managed_listing(listing_id);
END;
$$;

CREATE FUNCTION public.create_my_listing_version(p_actor_id uuid,p_listing_id uuid,p_content jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    PERFORM safenest_private.insert_draft(p_listing_id,p_content);
    RETURN safenest_private.managed_listing(p_listing_id);
END;
$$;

CREATE FUNCTION public.patch_my_listing_version(p_actor_id uuid,p_listing_id uuid,p_version_id uuid,p_patch jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    IF NOT EXISTS (SELECT 1 FROM public.listing_versions WHERE id=p_version_id AND listing_id=p_listing_id) THEN
        RAISE EXCEPTION 'Version unavailable' USING ERRCODE = 'P0002';
    END IF;
    PERFORM safenest_private.write_draft(p_version_id,p_patch);
    RETURN safenest_private.managed_listing(p_listing_id);
END;
$$;

CREATE FUNCTION public.submit_my_listing_version(p_actor_id uuid,p_listing_id uuid,p_version_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    IF NOT EXISTS (SELECT 1 FROM public.listing_versions WHERE id=p_version_id AND listing_id=p_listing_id) THEN
        RAISE EXCEPTION 'Version unavailable' USING ERRCODE = 'P0002';
    END IF;
    PERFORM public.submit_listing_version(p_version_id,p_actor_id);
    RETURN safenest_private.managed_listing(p_listing_id);
END;
$$;

CREATE FUNCTION public.set_my_listing_visibility(p_actor_id uuid,p_listing_id uuid,p_visible boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    IF p_visible IS NULL THEN RAISE EXCEPTION 'Visibility required' USING ERRCODE = '22023'; END IF;
    UPDATE public.listings SET landlord_visibility=CASE WHEN p_visible THEN 'visible'::public.landlord_visibility
        ELSE 'hidden'::public.landlord_visibility END WHERE id=p_listing_id;
    -- Deliberately never changes any admin_hidden_* field or public pointer.
    RETURN safenest_private.managed_listing(p_listing_id);
END;
$$;

-- needs_more_info is a moderation DECISION, not a new listing-version status.
-- The immutable rejected snapshot and reason remain; landlord submits a new version.
ALTER TABLE public.listing_moderation_logs DROP CONSTRAINT listing_moderation_logs_action_check;
ALTER TABLE public.listing_moderation_logs ADD CONSTRAINT listing_moderation_logs_action_check
    CHECK (action IN ('submitted','approved','rejected','needs_more_info','withdrawn','emergency_hidden','emergency_unhidden'));
CREATE OR REPLACE FUNCTION public.moderate_listing_version(
    p_version_id uuid,p_actor_id uuid,p_decision text,p_reason text DEFAULT NULL
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE v public.listing_versions; parent_id uuid;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'admin');
    IF p_decision IS NULL OR p_decision NOT IN ('approved','rejected','needs_more_info')
       OR (p_decision<>'approved' AND nullif(btrim(p_reason),'') IS NULL) THEN
        RAISE EXCEPTION 'Invalid decision or reason' USING ERRCODE = '22023';
    END IF;
    SELECT listing_id INTO parent_id FROM public.listing_versions WHERE id=p_version_id;
    IF parent_id IS NULL THEN RAISE EXCEPTION 'Version unavailable' USING ERRCODE = 'P0002'; END IF;
    PERFORM 1 FROM public.listings WHERE id=parent_id FOR UPDATE;
    SELECT * INTO v FROM public.listing_versions WHERE id=p_version_id FOR UPDATE;
    IF v.status<>'pending_review' THEN RAISE EXCEPTION 'Pending version required' USING ERRCODE = '23514'; END IF;
    UPDATE public.listing_versions SET status=CASE WHEN p_decision='approved' THEN 'approved'::public.listing_version_status
        ELSE 'rejected'::public.listing_version_status END, reviewed_at=now(),reviewed_by=p_actor_id,
        rejection_reason=CASE WHEN p_decision<>'approved' THEN p_reason END WHERE id=p_version_id;
    IF p_decision='approved' THEN
        UPDATE public.listings SET current_public_version_id=p_version_id WHERE id=v.listing_id;
    END IF;
    INSERT INTO public.listing_moderation_logs (listing_id,listing_version_id,actor_id,action,reason)
        VALUES (v.listing_id,p_version_id,p_actor_id,p_decision,p_reason);
END;
$$;

CREATE FUNCTION public.get_listing_moderation_queue(p_actor_id uuid,p_status text,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'admin');
    IF p_status IS NULL OR p_status NOT IN ('pending_review','approved','rejected')
        OR p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid queue filters' USING ERRCODE = '22023';
    END IF;
    RETURN coalesce((SELECT jsonb_agg(to_jsonb(x) ORDER BY x.submitted_at,x.id) FROM (
        SELECT id,listing_id,version_number,status,title,submitted_at FROM public.listing_versions
        WHERE status::text=p_status ORDER BY submitted_at,id LIMIT p_limit OFFSET p_offset
    ) x),'[]'::jsonb);
END;
$$;

REVOKE ALL ON FUNCTION public.update_my_profile(uuid,jsonb),public.activate_my_role(uuid,text),
    public.get_my_listing(uuid,uuid),public.list_my_listings(uuid,integer,integer),
    public.create_my_listing(uuid,jsonb),public.create_my_listing_version(uuid,uuid,jsonb),
    public.patch_my_listing_version(uuid,uuid,uuid,jsonb),public.submit_my_listing_version(uuid,uuid,uuid),
    public.set_my_listing_visibility(uuid,uuid,boolean),
    public.get_listing_moderation_queue(uuid,text,integer,integer)
    FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.update_my_profile(uuid,jsonb),public.activate_my_role(uuid,text),
    public.get_my_listing(uuid,uuid),public.list_my_listings(uuid,integer,integer),
    public.create_my_listing(uuid,jsonb),public.create_my_listing_version(uuid,uuid,jsonb),
    public.patch_my_listing_version(uuid,uuid,uuid,jsonb),public.submit_my_listing_version(uuid,uuid,uuid),
    public.set_my_listing_visibility(uuid,uuid,boolean),
    public.get_listing_moderation_queue(uuid,text,integer,integer) TO service_role;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA safenest_private FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_listing_moderation_version(p_actor_id uuid,p_version_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE response jsonb;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'admin');
    SELECT (to_jsonb(v)-ARRAY['listing_id','reviewed_by','reviewed_at','submitted_at','created_at'])
        || jsonb_build_object('images',coalesce((SELECT jsonb_agg(jsonb_build_object(
            'id',i.id,'display_order',i.display_order,'alt_text',i.alt_text) ORDER BY i.display_order)
            FROM public.listing_images i WHERE i.listing_version_id=v.id),'[]'::jsonb),
            'costs',coalesce((SELECT jsonb_agg(to_jsonb(c)-ARRAY['id','listing_version_id'] ORDER BY c.cost_type)
            FROM public.listing_costs c WHERE c.listing_version_id=v.id),'[]'::jsonb)) INTO response
        FROM public.listing_versions v WHERE v.id=p_version_id;
    IF response IS NULL THEN RAISE EXCEPTION 'Version unavailable' USING ERRCODE='P0002'; END IF;
    RETURN response;
END;
$$;
REVOKE ALL ON FUNCTION public.get_listing_moderation_version(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_listing_moderation_version(uuid,uuid) TO service_role;
CREATE FUNCTION public.get_listing_contact(p_actor_id uuid,p_listing_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE phone_value text;
BEGIN
    IF p_actor_id IS NULL OR NOT EXISTS (SELECT 1 FROM auth.users WHERE id=p_actor_id) THEN
        RAISE EXCEPTION 'Authenticated actor required' USING ERRCODE='42501';
    END IF;
    SELECT p.phone INTO phone_value FROM public.listings l
        JOIN public.listing_versions v ON v.id=l.current_public_version_id AND v.listing_id=l.id
        JOIN public.profiles p ON p.user_id=l.landlord_id
        WHERE l.id=p_listing_id AND l.landlord_visibility='visible' AND l.admin_hidden_at IS NULL
        AND v.status='approved' AND p.phone IS NOT NULL AND p.phone_sharing_consent_at IS NOT NULL
        FOR SHARE OF l,v,p;
    IF phone_value IS NULL THEN RAISE EXCEPTION 'Contact unavailable' USING ERRCODE='P0002'; END IF;
    RETURN jsonb_build_object('listing_id',p_listing_id,'phone',phone_value);
END;
$$;
REVOKE ALL ON FUNCTION public.get_listing_contact(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_listing_contact(uuid,uuid) TO service_role;
-- CREATE OR REPLACE preserves 0001's restricted moderation RPC ACL.
NOTIFY pgrst,'reload schema';
COMMIT;
