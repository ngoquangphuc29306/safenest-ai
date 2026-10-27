-- DEVELOPMENT ONLY. Not a migration. Never executed automatically.
-- Read seeds/README.md. Create NEW tagged demo Auth users first; no auth.users INSERT here.
-- Edit ONLY the three configuration values below in your local copy / SQL Editor.
-- This single DO statement is atomic; no external temp-table statements are needed.
DO $$
DECLARE
    cfg record;
    spec record;
    existing boolean;
    marker constant text := '[DEMO] safenest-rooms-v1 - synthetic room data only';
    block_reason constant text := '[DEMO] safenest-rooms-v1 emergency block';
BEGIN
    CREATE TEMP TABLE rooms_demo_config (
        environment_name text, landlord_id uuid, admin_id uuid
    ) ON COMMIT DROP;
    INSERT INTO rooms_demo_config VALUES
        ('REPLACE_WITH_safenest-ai-dev', NULL, NULL);

    -- Serialize reruns of this seed. Does not lock or modify unrelated application data.
    PERFORM pg_advisory_xact_lock(hashtext('safenest-rooms-v1'));

    CREATE TEMP TABLE rooms_demo_spec (
        listing_id uuid, version_id uuid, title text, rent_vnd bigint, deposit_vnd bigint,
        area_m2 numeric(10,2), version_status text, visibility text, blocked boolean
    ) ON COMMIT DROP;
    INSERT INTO rooms_demo_spec VALUES
        ('de000000-0000-4000-8000-000000000001', 'de000000-0000-4000-8000-000000000101',
            '[DEMO] Public room', 3000000, NULL, 20.50, 'approved', 'visible', false),
        ('de000000-0000-4000-8000-000000000002', 'de000000-0000-4000-8000-000000000102',
            '[DEMO] Draft room', 1000000, 0, 15.00, 'draft', 'visible', false),
        ('de000000-0000-4000-8000-000000000003', 'de000000-0000-4000-8000-000000000103',
            '[DEMO] Landlord hidden room', 2000000, 2000000, 25.00, 'approved', 'hidden', false),
        ('de000000-0000-4000-8000-000000000004', 'de000000-0000-4000-8000-000000000104',
            '[DEMO] Admin blocked room', 4000000, 4000000, 30.00, 'approved', 'visible', true);

    CREATE TEMP TABLE rooms_demo_images (
        id uuid, listing_version_id uuid, storage_path text, display_order integer, alt_text text
    ) ON COMMIT DROP;
    INSERT INTO rooms_demo_images VALUES
        ('de000000-0000-4000-8000-000000000201', 'de000000-0000-4000-8000-000000000101',
            'demo-metadata-only/safenest-rooms-v1/public-0.jpg', 0, '[DEMO] Public image 0 - no file uploaded'),
        ('de000000-0000-4000-8000-000000000202', 'de000000-0000-4000-8000-000000000101',
            'demo-metadata-only/safenest-rooms-v1/public-1.jpg', 1, '[DEMO] Public image 1 - no file uploaded'),
        ('de000000-0000-4000-8000-000000000203', 'de000000-0000-4000-8000-000000000102',
            'demo-metadata-only/safenest-rooms-v1/draft.jpg', 0, '[DEMO] Draft image MUST NOT appear publicly');

    CREATE TEMP TABLE rooms_demo_costs (
        id uuid, listing_version_id uuid, cost_type text, disclosure_status text,
        amount_vnd bigint, billing_period text, notes text
    ) ON COMMIT DROP;
    INSERT INTO rooms_demo_costs VALUES
        ('de000000-0000-4000-8000-000000000301', 'de000000-0000-4000-8000-000000000101',
            'electricity', 'specified', 3500, 'kwh', '[DEMO] Synthetic electricity cost'),
        ('de000000-0000-4000-8000-000000000302', 'de000000-0000-4000-8000-000000000101',
            'water', 'unknown', NULL, 'month', '[DEMO] Unknown is not zero'),
        ('de000000-0000-4000-8000-000000000303', 'de000000-0000-4000-8000-000000000101',
            'parking', 'not_applicable', NULL, NULL, '[DEMO] No parking charge applies'),
        ('de000000-0000-4000-8000-000000000304', 'de000000-0000-4000-8000-000000000102',
            'draft_only', 'specified', 999, 'month', '[DEMO] Draft cost MUST NOT appear publicly');

    SELECT * INTO STRICT cfg FROM rooms_demo_config;
    IF cfg.environment_name IS DISTINCT FROM 'safenest-ai-dev' OR cfg.landlord_id IS NULL
        OR cfg.admin_id IS NULL OR cfg.landlord_id = cfg.admin_id THEN
        RAISE EXCEPTION 'Configure development environment and two distinct NEW demo Auth UUIDs';
    END IF;
    -- These tags must be set by Auth Admin create_user, NOT by user-editable user_metadata.
    IF NOT EXISTS (SELECT 1 FROM auth.users WHERE id = cfg.landlord_id
        AND raw_app_meta_data ->> 'safenest_demo_set' = 'safenest-rooms-v1'
        AND raw_app_meta_data ->> 'safenest_demo_role' = 'landlord')
        OR NOT EXISTS (SELECT 1 FROM auth.users WHERE id = cfg.admin_id
        AND raw_app_meta_data ->> 'safenest_demo_set' = 'safenest-rooms-v1'
        AND raw_app_meta_data ->> 'safenest_demo_role' = 'admin') THEN
        RAISE EXCEPTION 'Only dedicated Auth accounts created with matching admin-controlled demo tags are accepted';
    END IF;
    IF EXISTS (SELECT 1 FROM public.profiles WHERE user_id IN (cfg.landlord_id, cfg.admin_id))
        OR EXISTS (SELECT 1 FROM public.user_roles WHERE
            (user_id = cfg.landlord_id AND role <> 'landlord')
            OR (user_id = cfg.admin_id AND role <> 'admin'))
        OR EXISTS (SELECT 1 FROM public.listings WHERE landlord_id IN (cfg.landlord_id, cfg.admin_id)
            AND id NOT IN (SELECT listing_id FROM rooms_demo_spec))
        OR EXISTS (SELECT 1 FROM public.listing_versions WHERE reviewed_by IN (cfg.landlord_id, cfg.admin_id)
            AND id NOT IN (SELECT version_id FROM rooms_demo_spec))
        OR EXISTS (SELECT 1 FROM public.listing_moderation_logs WHERE actor_id IN (cfg.landlord_id, cfg.admin_id)
            AND listing_id NOT IN (SELECT listing_id FROM rooms_demo_spec)) THEN
        RAISE EXCEPTION 'Demo accounts have unexpected roles or application activity; no account will be upgraded';
    END IF;

    existing := EXISTS (SELECT 1 FROM public.listings WHERE id IN (SELECT listing_id FROM rooms_demo_spec))
        OR EXISTS (SELECT 1 FROM public.listing_versions WHERE id IN (SELECT version_id FROM rooms_demo_spec))
        OR EXISTS (SELECT 1 FROM public.listing_images WHERE id IN (SELECT id FROM rooms_demo_images))
        OR EXISTS (SELECT 1 FROM public.listing_costs WHERE id IN (SELECT id FROM rooms_demo_costs));

    IF existing THEN
        -- All-or-nothing rerun: exact marker, ownership, content and final state must match.
        -- No ON CONFLICT UPDATE, repair, deletion, re-approval or unaudited block clearing.
        IF (SELECT count(*) FROM public.listings WHERE id IN (SELECT listing_id FROM rooms_demo_spec)) <> 4
            OR (SELECT count(*) FROM public.listing_versions WHERE listing_id IN
                (SELECT listing_id FROM rooms_demo_spec) OR id IN (SELECT version_id FROM rooms_demo_spec)) <> 4
            OR NOT EXISTS (SELECT 1 FROM public.user_roles WHERE user_id = cfg.landlord_id AND role = 'landlord')
            OR NOT EXISTS (SELECT 1 FROM public.user_roles WHERE user_id = cfg.admin_id AND role = 'admin')
            OR EXISTS (
                SELECT 1 FROM rooms_demo_spec s
                LEFT JOIN public.listings l ON l.id = s.listing_id
                LEFT JOIN public.listing_versions v ON v.id = s.version_id
                WHERE l.landlord_id IS DISTINCT FROM cfg.landlord_id
                    OR l.landlord_visibility::text IS DISTINCT FROM s.visibility
                    OR l.current_public_version_id IS DISTINCT FROM
                        CASE WHEN s.version_status = 'approved' THEN s.version_id END
                    OR (l.admin_hidden_at IS NOT NULL) IS DISTINCT FROM s.blocked
                    OR l.admin_hidden_by IS DISTINCT FROM CASE WHEN s.blocked THEN cfg.admin_id END
                    OR l.admin_hide_reason IS DISTINCT FROM CASE WHEN s.blocked THEN block_reason END
                    OR v.listing_id IS DISTINCT FROM s.listing_id OR v.version_number IS DISTINCT FROM 1
                    OR v.status::text IS DISTINCT FROM s.version_status
                    OR v.title IS DISTINCT FROM s.title OR v.description IS DISTINCT FROM marker
                    OR v.address_line IS DISTINCT FROM '[DEMO] Synthetic address - not a real property'
                    OR v.province IS DISTINCT FROM '[DEMO] Province' OR v.district IS DISTINCT FROM '[DEMO] District'
                    OR v.ward IS NOT NULL OR v.latitude IS NOT NULL OR v.longitude IS NOT NULL
                    OR v.rent_vnd IS DISTINCT FROM s.rent_vnd OR v.deposit_vnd IS DISTINCT FROM s.deposit_vnd
                    OR v.area_m2 IS DISTINCT FROM s.area_m2 OR v.availability IS DISTINCT FROM 'available'
                    OR v.available_from IS NOT NULL OR v.amenities IS DISTINCT FROM ARRAY['wifi', 'parking']::text[]
                    OR v.reviewed_by IS DISTINCT FROM CASE WHEN s.version_status = 'approved' THEN cfg.admin_id END
                    OR (v.submitted_at IS NOT NULL) IS DISTINCT FROM (s.version_status = 'approved')
                    OR (v.reviewed_at IS NOT NULL) IS DISTINCT FROM (s.version_status = 'approved')
                    OR v.rejection_reason IS NOT NULL
            ) THEN RAISE EXCEPTION 'Reserved demo IDs conflict, or demo data is incomplete/modified; nothing overwritten'; END IF;
        IF EXISTS (
            (SELECT id, listing_version_id, storage_path, display_order, alt_text FROM public.listing_images
                WHERE id IN (SELECT id FROM rooms_demo_images)
                    OR listing_version_id IN (SELECT version_id FROM rooms_demo_spec)
             EXCEPT SELECT * FROM rooms_demo_images)
            UNION ALL
            (SELECT * FROM rooms_demo_images EXCEPT
             SELECT id, listing_version_id, storage_path, display_order, alt_text FROM public.listing_images)
        ) OR EXISTS (
            (SELECT id, listing_version_id, cost_type, disclosure_status::text, amount_vnd, billing_period, notes
                FROM public.listing_costs WHERE id IN (SELECT id FROM rooms_demo_costs)
                    OR listing_version_id IN (SELECT version_id FROM rooms_demo_spec)
             EXCEPT SELECT * FROM rooms_demo_costs)
            UNION ALL
            (SELECT * FROM rooms_demo_costs EXCEPT
             SELECT id, listing_version_id, cost_type, disclosure_status::text, amount_vnd, billing_period, notes
                FROM public.listing_costs)
        ) THEN RAISE EXCEPTION 'Demo child IDs/content conflict or are incomplete; nothing overwritten'; END IF;
        IF (SELECT count(*) FROM public.listing_moderation_logs
            WHERE listing_id IN (SELECT listing_id FROM rooms_demo_spec)) <> 7
            OR EXISTS (SELECT 1 FROM public.listing_moderation_logs a JOIN rooms_demo_spec s
                ON s.listing_id = a.listing_id WHERE (
                    (a.action = 'submitted' AND a.actor_id = cfg.landlord_id
                        AND a.listing_version_id = s.version_id AND a.reason IS NULL)
                    OR (a.action = 'approved' AND a.actor_id = cfg.admin_id
                        AND a.listing_version_id = s.version_id AND a.reason IS NULL)
                    OR (a.action = 'emergency_hidden' AND a.actor_id = cfg.admin_id
                        AND a.listing_version_id IS NULL AND a.reason = block_reason AND s.blocked)
                ) IS NOT TRUE OR s.version_status <> 'approved')
            OR EXISTS (SELECT 1 FROM rooms_demo_spec s WHERE s.version_status = 'approved' AND (
                (SELECT count(*) FROM public.listing_moderation_logs a WHERE a.listing_id = s.listing_id
                    AND a.action = 'submitted') <> 1
                OR (SELECT count(*) FROM public.listing_moderation_logs a WHERE a.listing_id = s.listing_id
                    AND a.action = 'approved') <> 1
            )) THEN
            RAISE EXCEPTION 'Demo audit footprint differs; nothing overwritten';
        END IF;
        RAISE NOTICE 'Existing intact safenest-rooms-v1 demo set found; skipped without changes';
        RETURN;
    END IF;

    -- Owner-only explicit initialization of NEW tagged demo accounts, no real-user promotion.
    -- Grants are unchanged; service_role is deliberately not allowed to grant roles.
    IF EXISTS (SELECT 1 FROM public.user_roles WHERE user_id IN (cfg.landlord_id, cfg.admin_id)) THEN
        RAISE EXCEPTION 'Fresh demo accounts must not already have application roles';
    END IF;
    INSERT INTO public.user_roles (user_id, role) VALUES
        (cfg.landlord_id, 'landlord'), (cfg.admin_id, 'admin');

    FOR spec IN SELECT * FROM rooms_demo_spec ORDER BY listing_id LOOP
        INSERT INTO public.listings (id, landlord_id) VALUES (spec.listing_id, cfg.landlord_id);
        INSERT INTO public.listing_versions (id, listing_id, version_number, title, description,
            address_line, province, district, rent_vnd, deposit_vnd, area_m2, availability, amenities)
        VALUES (spec.version_id, spec.listing_id, 1, spec.title, marker,
            '[DEMO] Synthetic address - not a real property', '[DEMO] Province', '[DEMO] District',
            spec.rent_vnd, spec.deposit_vnd, spec.area_m2, 'available', ARRAY['wifi', 'parking']);
        -- Snapshot children MUST be inserted before submit; the existing triggers remain active.
        INSERT INTO public.listing_images (id, listing_version_id, storage_path, display_order, alt_text)
            SELECT * FROM rooms_demo_images WHERE listing_version_id = spec.version_id;
        INSERT INTO public.listing_costs
            (id, listing_version_id, cost_type, disclosure_status, amount_vnd, billing_period, notes)
            SELECT id, listing_version_id, cost_type, disclosure_status::public.cost_disclosure_status,
                amount_vnd, billing_period, notes FROM rooms_demo_costs WHERE listing_version_id = spec.version_id;
        IF spec.version_status = 'approved' THEN
            PERFORM public.submit_listing_version(spec.version_id, cfg.landlord_id);
            PERFORM public.moderate_listing_version(spec.version_id, cfg.admin_id, 'approved');
        END IF;
        UPDATE public.listings SET landlord_visibility = spec.visibility::public.landlord_visibility
            WHERE id = spec.listing_id;
        IF spec.blocked THEN
            PERFORM public.set_listing_admin_block(spec.listing_id, cfg.admin_id, true, block_reason);
        END IF;
    END LOOP;
    IF (SELECT count(*) FROM public.public_room_versions
        WHERE listing_id IN (SELECT listing_id FROM rooms_demo_spec)) <> 1
        OR NOT EXISTS (SELECT 1 FROM public.public_room_versions
            WHERE listing_id = 'de000000-0000-4000-8000-000000000001') THEN
        RAISE EXCEPTION 'Demo publication postcondition failed';
    END IF;
    RAISE NOTICE 'Created safenest-rooms-v1: 4 rooms, 1 public; image metadata only, no files uploaded';
    RAISE NOTICE 'Verify persisted rooms separately using rooms_demo_verify.sql';
END;
$$;
