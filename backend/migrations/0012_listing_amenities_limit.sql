-- Apply ONCE after 0011, as database owner; never run at application startup.
-- No content rewrite, ACL/RLS change or RPC replacement.
-- ACCESS EXCLUSIVE is held through preflight + validation + COMMIT: reads/writes
-- may wait. Use a maintenance window; lock acquisition fails after 5 seconds.
-- Existing data is scanned twice. Review table size before scheduling deployment.
-- Any failure rolls back this whole migration, including its DDL and local settings.
-- After COMMIT, reversal requires a separately approved forward migration dropping
-- this constraint (reopening the integrity gap), never editing snapshots/old SQL.
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF to_regprocedure('public.claim_review_job_v2(uuid,integer)') IS NULL
        OR to_regprocedure('public.list_my_listing_media(uuid,uuid,integer,integer)') IS NULL THEN
        RAISE EXCEPTION 'Apply sequential migrations through 0011 before 0012'
            USING ERRCODE = '55000';
    END IF;
END;
$$;

-- Prevent a writer adding an oversized array between preflight and ADD CONSTRAINT.
LOCK TABLE public.listing_versions IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_attribute
        WHERE attrelid = 'public.listing_versions'::regclass AND attname = 'amenities'
            AND atttypid = 'text[]'::regtype AND attnotnull AND NOT attisdropped
    ) THEN
        RAISE EXCEPTION 'Expected listing_versions.amenities text[] NOT NULL; review schema drift'
            USING ERRCODE = '55000';
    END IF;
    IF EXISTS (SELECT 1 FROM public.listing_versions WHERE cardinality(amenities) > 20) THEN
        RAISE EXCEPTION 'Migration 0012 refused: existing listing versions exceed 20 amenities'
            USING ERRCODE = '23514',
                CONSTRAINT = 'listing_versions_amenities_max_20',
                HINT = 'No rows were changed. Review oversized snapshots with the team; do not truncate or rewrite history automatically.';
    END IF;
END;
$$;

-- Immediate validation; no NOT VALID state is left behind. NOT NULL remains in force.
-- cardinality counts ALL elements, including NULL elements and nonstandard bounds.
ALTER TABLE public.listing_versions
    ADD CONSTRAINT listing_versions_amenities_max_20 CHECK (cardinality(amenities) <= 20);
COMMIT;
