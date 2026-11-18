-- Rollback of 0020. Drops only public.get_admin_listing_version_image; no table, data or other function is touched.
BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
    IF to_regprocedure('public.get_admin_listing_version_image(uuid,uuid,uuid)') IS NULL THEN
        RAISE EXCEPTION '0020 is not applied' USING ERRCODE='55000'; END IF;
END $$;
DROP FUNCTION public.get_admin_listing_version_image(uuid,uuid,uuid);
COMMIT;
