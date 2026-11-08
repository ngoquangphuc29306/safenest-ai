-- Apply once after 0012 as database owner, after review. No data rewrite or RLS/ACL changes.
-- Validate the merged NEW row inside the write transaction, not a stale API snapshot.
-- Keep the existing coordinate CHECK as defense in depth; map input errors to 22023/422.
-- Existing listing_versions_guard sorts first, preserving immutable-snapshot errors.
-- DDL takes a table lock; choose a maintenance window. Abort if lock wait exceeds 5s.
-- Failure before COMMIT rolls back all DDL. Reversal after COMMIT needs a separately
-- approved forward migration dropping this trigger/function; the original CHECK remains.
BEGIN;
SET LOCAL lock_timeout = '5s';
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint
        WHERE conrelid='public.listing_versions'::regclass
            AND conname='listing_versions_amenities_max_20' AND convalidated) THEN
        RAISE EXCEPTION 'Apply validated migration 0012 before 0013' USING ERRCODE='55000';
    END IF;
END;
$$;

CREATE FUNCTION safenest_private.validate_listing_coordinates() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF (NEW.latitude IS NULL) <> (NEW.longitude IS NULL) THEN
        RAISE EXCEPTION 'Latitude and longitude must both be set or both be null'
            USING ERRCODE='22023';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER listing_versions_validate_coordinates
    BEFORE INSERT OR UPDATE OF latitude,longitude ON public.listing_versions
    FOR EACH ROW EXECUTE FUNCTION safenest_private.validate_listing_coordinates();
REVOKE ALL ON FUNCTION safenest_private.validate_listing_coordinates()
    FROM PUBLIC, anon, authenticated, service_role;
COMMIT;
