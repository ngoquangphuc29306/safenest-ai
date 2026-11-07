-- NEW prototype after 0006. Media bucket/limits and soft-delete DTO require team review.
BEGIN;
ALTER TABLE public.listings ADD COLUMN deleted_at timestamptz;
ALTER TABLE public.listings ADD CONSTRAINT archived_listing_not_public CHECK
    (deleted_at IS NULL OR (landlord_visibility='hidden' AND current_public_version_id IS NULL));
CREATE FUNCTION safenest_private.guard_listing_archive() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$
BEGIN
    IF OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at THEN
        RAISE EXCEPTION 'Archived listing cannot be restored' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER listing_archive_guard BEFORE UPDATE ON public.listings
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_listing_archive();
CREATE OR REPLACE FUNCTION safenest_private.lock_owned_listing(p_actor_id uuid,p_listing_id uuid)
RETURNS public.listings LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE l public.listings;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    SELECT * INTO l FROM public.listings WHERE id=p_listing_id AND landlord_id=p_actor_id AND deleted_at IS NULL FOR UPDATE;
    IF l.id IS NULL THEN RAISE EXCEPTION 'Listing unavailable' USING ERRCODE='P0002'; END IF;
    RETURN l;
END;
$$;
CREATE OR REPLACE FUNCTION public.list_my_listings(p_actor_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE='22023'; END IF;
    RETURN coalesce((SELECT jsonb_agg(safenest_private.managed_listing(x.id) ORDER BY x.created_at DESC,x.id)
        FROM (SELECT id,created_at FROM public.listings WHERE landlord_id=p_actor_id AND deleted_at IS NULL
        ORDER BY created_at DESC,id LIMIT p_limit OFFSET p_offset) x),'[]'::jsonb);
END;
$$;
CREATE FUNCTION public.archive_my_listing(p_actor_id uuid,p_listing_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE l public.listings; version_id uuid;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    SELECT * INTO l FROM public.listings WHERE id=p_listing_id AND landlord_id=p_actor_id FOR UPDATE;
    IF l.id IS NULL THEN RAISE EXCEPTION 'Listing unavailable' USING ERRCODE='P0002'; END IF;
    IF l.deleted_at IS NOT NULL THEN RETURN; END IF;
    UPDATE public.listings SET landlord_visibility='hidden',current_public_version_id=NULL,deleted_at=now() WHERE id=p_listing_id;
    FOR version_id IN UPDATE public.listing_versions SET status='withdrawn'
        WHERE listing_id=p_listing_id AND status IN ('pending_review','approved') RETURNING id LOOP
        INSERT INTO public.listing_moderation_logs(listing_id,listing_version_id,actor_id,action,reason)
            VALUES(p_listing_id,version_id,p_actor_id,'withdrawn','Owner archived listing');
    END LOOP;
    INSERT INTO public.audit_logs(actor_id,action,resource_type,resource_id)
        VALUES(p_actor_id,'listing_archived','listing',p_listing_id);
END;
$$;
ALTER TABLE public.listing_media ADD COLUMN original_filename text NOT NULL DEFAULT 'image'
    CHECK(length(original_filename) BETWEEN 1 AND 240);
CREATE INDEX listing_media_reconcile_idx ON public.listing_media(created_at) WHERE upload_status<>'ready';
CREATE FUNCTION safenest_private.listing_file_projection(p_row public.listing_media) RETURNS jsonb
LANGUAGE sql IMMUTABLE SET search_path='' AS $$
    SELECT jsonb_build_object('file_id',p_row.id,'owner_id',p_row.owner_id,'resource_id',p_row.listing_id,
        'original_filename',p_row.original_filename,'detected_content_type',p_row.content_type,
        'size_bytes',p_row.size_bytes,'upload_status',p_row.upload_status,'storage_path',p_row.storage_path,'created_at',p_row.created_at);
$$;
CREATE FUNCTION public.prepare_listing_media(p_actor_id uuid,p_listing_id uuid,p_file_id uuid,
    p_original_filename text,p_content_type text,p_size_bytes bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE m public.listing_media; extension text;
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    IF (SELECT count(*) FROM public.listing_media WHERE listing_id=p_listing_id)>=30 THEN
        RAISE EXCEPTION 'Listing media capacity reached' USING ERRCODE='23514'; END IF;
    extension:=CASE p_content_type WHEN 'image/jpeg' THEN 'jpg' WHEN 'image/png' THEN 'png' END;
    INSERT INTO public.listing_media(id,listing_id,owner_id,storage_path,original_filename,content_type,size_bytes)
        VALUES(p_file_id,p_listing_id,p_actor_id,p_actor_id::text||'/'||p_listing_id::text||'/'||p_file_id::text||'/source.'||extension,
        p_original_filename,p_content_type,p_size_bytes) RETURNING * INTO m;
    RETURN safenest_private.listing_file_projection(m);
END;
$$;
CREATE FUNCTION public.transition_listing_media(p_actor_id uuid,p_listing_id uuid,p_file_id uuid,p_status text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE m public.listing_media;
BEGIN
    -- Cleanup can still run after archive; it may never remove an attached immutable snapshot asset.
    PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
    PERFORM 1 FROM public.listings WHERE id=p_listing_id AND landlord_id=p_actor_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Listing unavailable' USING ERRCODE='P0002'; END IF;
    SELECT * INTO m FROM public.listing_media WHERE id=p_file_id AND listing_id=p_listing_id AND owner_id=p_actor_id FOR UPDATE;
    IF m.id IS NULL THEN RAISE EXCEPTION 'Media unavailable' USING ERRCODE='P0002'; END IF;
    IF p_status='ready' THEN
        PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
        IF m.upload_status<>'pending' THEN RAISE EXCEPTION 'Pending upload required' USING ERRCODE='23514'; END IF;
    ELSIF p_status IN ('cleanup_required','discard') THEN
        IF EXISTS(SELECT 1 FROM public.listing_images WHERE storage_path=m.storage_path)
            OR (p_status='discard' AND m.upload_status<>'cleanup_required') THEN
            RAISE EXCEPTION 'Referenced media cannot be discarded' USING ERRCODE='23514'; END IF;
    ELSE RAISE EXCEPTION 'Invalid transition' USING ERRCODE='22023'; END IF;
    IF p_status='discard' THEN DELETE FROM public.listing_media WHERE id=p_file_id; RETURN NULL; END IF;
    UPDATE public.listing_media SET upload_status=p_status WHERE id=p_file_id RETURNING * INTO m;
    RETURN safenest_private.listing_file_projection(m);
END;
$$;
CREATE FUNCTION public.list_public_room_images(p_listing_id uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE version_id uuid;
BEGIN
    SELECT listing_version_id INTO version_id FROM public.public_room_versions WHERE listing_id=p_listing_id;
    IF version_id IS NULL THEN RAISE EXCEPTION 'Room unavailable' USING ERRCODE='P0002'; END IF;
    RETURN coalesce((SELECT jsonb_agg(jsonb_build_object('image_id',i.id,'display_order',i.display_order,'alt_text',i.alt_text)
        ORDER BY i.display_order,i.id) FROM public.listing_images i JOIN public.listing_media m ON m.storage_path=i.storage_path
        AND m.listing_id=p_listing_id AND m.upload_status='ready' WHERE i.listing_version_id=version_id),'[]'::jsonb);
END;
$$;
CREATE FUNCTION public.get_public_room_image(p_listing_id uuid,p_image_id uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE m public.listing_media;
BEGIN
    SELECT media.* INTO m FROM public.public_room_versions p JOIN public.listing_images i ON i.listing_version_id=p.listing_version_id
        JOIN public.listing_media media ON media.storage_path=i.storage_path AND media.listing_id=p.listing_id AND media.upload_status='ready'
        WHERE p.listing_id=p_listing_id AND i.id=p_image_id;
    IF m.id IS NULL THEN RAISE EXCEPTION 'Image unavailable' USING ERRCODE='P0002'; END IF;
    RETURN safenest_private.listing_file_projection(m);
END;
$$;
CREATE FUNCTION public.get_owned_listing_media(p_actor_id uuid,p_listing_id uuid,p_file_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE m public.listing_media;
BEGIN
    PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
    SELECT * INTO m FROM public.listing_media WHERE id=p_file_id AND listing_id=p_listing_id AND owner_id=p_actor_id AND upload_status='ready';
    IF m.id IS NULL THEN RAISE EXCEPTION 'Image unavailable' USING ERRCODE='P0002'; END IF;
    RETURN safenest_private.listing_file_projection(m);
END;
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA safenest_private FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.archive_my_listing(uuid,uuid),public.prepare_listing_media(uuid,uuid,uuid,text,text,bigint),
    public.transition_listing_media(uuid,uuid,uuid,text),public.list_public_room_images(uuid),public.get_public_room_image(uuid,uuid),
    public.get_owned_listing_media(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.archive_my_listing(uuid,uuid),public.prepare_listing_media(uuid,uuid,uuid,text,text,bigint),
    public.transition_listing_media(uuid,uuid,uuid,text),public.list_public_room_images(uuid),public.get_public_room_image(uuid,uuid),
    public.get_owned_listing_media(uuid,uuid,uuid) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
