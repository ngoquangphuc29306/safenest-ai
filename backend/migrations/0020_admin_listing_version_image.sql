-- 0020 (admin moderation image read). Forward-only; apply after 0007 as owner. NOT applied to any shared database by
-- this repository. Design: docs/superpowers/specs/2026-11-18-listing-visibility-moderation-design.md §B3.
-- Adds public.get_admin_listing_version_image: an admin reads the file metadata of one image of a NON-DRAFT listing version.
-- The image must belong to that version and its media must be a ready file of the same listing; anything else is P0002.
-- Archived listings (listings.deleted_at) are intentionally NOT filtered: admins may still review submitted snapshots.
-- Rollback: rollbacks/0020_admin_listing_version_image_rollback.sql (drops only this function).
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF to_regprocedure('safenest_private.require_app_role(uuid,public.app_role)') IS NULL
        OR to_regprocedure('safenest_private.listing_file_projection(public.listing_media)') IS NULL
        OR to_regclass('public.listing_images') IS NULL THEN
        RAISE EXCEPTION 'Apply 0004 and 0007 before 0020' USING ERRCODE='55000';
    END IF;
END $$;

CREATE FUNCTION public.get_admin_listing_version_image(p_actor_id uuid,p_version_id uuid,p_image_id uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE file_row public.listing_media;
BEGIN
    PERFORM safenest_private.require_app_role(p_actor_id,'admin');
    SELECT m.* INTO file_row FROM public.listing_versions v
        JOIN public.listing_images i ON i.id=p_image_id AND i.listing_version_id=v.id
        JOIN public.listing_media m ON m.storage_path=i.storage_path AND m.listing_id=v.listing_id AND m.upload_status='ready'
        WHERE v.id=p_version_id AND v.status<>'draft';
    IF file_row.id IS NULL THEN RAISE EXCEPTION 'Image unavailable' USING ERRCODE='P0002'; END IF;
    RETURN safenest_private.listing_file_projection(file_row);
END;
$$;
REVOKE ALL ON FUNCTION public.get_admin_listing_version_image(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_admin_listing_version_image(uuid,uuid,uuid) TO service_role;
COMMIT;
