-- ONLY on a disposable LOCAL Supabase database, after 0001. Never production.
-- Run with psql -v ON_ERROR_STOP=1 -f ... as database owner. All fixtures roll back.
BEGIN;

CREATE FUNCTION pg_temp.expect_error(statement text, expected_state text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE = expected_state THEN RETURN; END IF;
        RAISE;
    END;
    RAISE EXCEPTION 'Expected SQLSTATE %, statement succeeded', expected_state;
END;
$$;

-- Synthetic identities; never use real users or credentials in this test.
INSERT INTO auth.users (id) VALUES
    ('10000000-0000-0000-0000-000000000001'),
    ('10000000-0000-0000-0000-000000000002'),
    ('10000000-0000-0000-0000-000000000003');
INSERT INTO public.user_roles (user_id, role) VALUES
    ('10000000-0000-0000-0000-000000000001', 'landlord'),
    ('10000000-0000-0000-0000-000000000002', 'admin'),
    ('10000000-0000-0000-0000-000000000003', 'landlord');
INSERT INTO public.listings (id, landlord_id) VALUES
    ('20000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001'),
    ('20000000-0000-0000-0000-000000000002', '10000000-0000-0000-0000-000000000003');
INSERT INTO public.listing_versions
    (id, listing_id, version_number, title, address_line, province, rent_vnd, area_m2, availability)
VALUES
    ('30000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000001',
        1, 'Synthetic room', 'Synthetic address', 'Da Nang', 3000000, 20, 'available'),
    ('30000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000002',
        1, 'Other room', 'Other address', 'Da Nang', 4000000, 25, 'available'),
    ('30000000-0000-0000-0000-000000000003', '20000000-0000-0000-0000-000000000001',
        2, 'New draft', 'Synthetic address', 'Da Nang', 3500000, 20, 'available');

SELECT pg_temp.expect_error($s$UPDATE public.listings SET current_public_version_id =
    '30000000-0000-0000-0000-000000000001' WHERE id = '20000000-0000-0000-0000-000000000001'$s$, '23514');
SELECT pg_temp.expect_error($s$INSERT INTO public.listing_costs
    (listing_version_id, cost_type, disclosure_status, amount_vnd)
    VALUES ('30000000-0000-0000-0000-000000000001', 'water', 'unknown', 0)$s$, '23514');

SET LOCAL ROLE service_role;
SELECT pg_temp.expect_error($s$INSERT INTO public.user_roles (user_id, role)
    VALUES ('10000000-0000-0000-0000-000000000003', 'admin')$s$, '42501');
SELECT pg_temp.expect_error($s$UPDATE public.listings SET admin_hidden_at = NULL$s$, '42501');
SELECT pg_temp.expect_error($s$SELECT public.submit_listing_version(
    '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000003')$s$, '42501');
SELECT public.submit_listing_version(
    '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001');
SELECT pg_temp.expect_error($s$UPDATE public.listing_versions SET title = 'Changed'
    WHERE id = '30000000-0000-0000-0000-000000000001'$s$, '23514');
SELECT pg_temp.expect_error($s$INSERT INTO public.listing_images
    (listing_version_id, storage_path, display_order)
    VALUES ('30000000-0000-0000-0000-000000000001', 'synthetic/image.jpg', 0)$s$, '23514');
SELECT pg_temp.expect_error($s$SELECT public.moderate_listing_version(
    '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001', 'approved')$s$, '42501');
SELECT public.moderate_listing_version(
    '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000002', 'approved');
UPDATE public.listings SET landlord_visibility = 'visible'
    WHERE id = '20000000-0000-0000-0000-000000000001';
DO $$ BEGIN
    IF (SELECT count(*) FROM public.public_room_versions) <> 1 THEN
        RAISE EXCEPTION 'Approved visible room should be public';
    END IF;
END $$;
SELECT public.submit_listing_version(
    '30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000001');
DO $$ BEGIN
    IF (SELECT listing_version_id FROM public.public_room_versions) IS DISTINCT FROM
        '30000000-0000-0000-0000-000000000001'::uuid THEN
        RAISE EXCEPTION 'Pending replacement must not replace approved room';
    END IF;
END $$;
SELECT public.moderate_listing_version(
    '30000000-0000-0000-0000-000000000003', '10000000-0000-0000-0000-000000000002',
    'rejected', 'Synthetic rejection');
DO $$ BEGIN
    IF (SELECT listing_version_id FROM public.public_room_versions) IS DISTINCT FROM
        '30000000-0000-0000-0000-000000000001'::uuid THEN
        RAISE EXCEPTION 'Rejected replacement must preserve approved room';
    END IF;
END $$;
SELECT public.set_listing_admin_block('20000000-0000-0000-0000-000000000001',
    '10000000-0000-0000-0000-000000000002', true, 'Synthetic block');
UPDATE public.listings SET landlord_visibility = 'visible'
    WHERE id = '20000000-0000-0000-0000-000000000001';
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM public.public_room_versions) THEN
        RAISE EXCEPTION 'Landlord visibility must not override admin block';
    END IF;
END $$;
SELECT pg_temp.expect_error($s$SELECT public.set_listing_admin_block(
    '20000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001', false, 'No')$s$, '42501');
SELECT public.set_listing_admin_block('20000000-0000-0000-0000-000000000001',
    '10000000-0000-0000-0000-000000000002', false, 'Synthetic unblock');

RESET ROLE;
-- Reject an approved version belonging to another listing, even for the table owner.
SELECT pg_temp.expect_error($s$UPDATE public.listings SET current_public_version_id =
    '30000000-0000-0000-0000-000000000001' WHERE id = '20000000-0000-0000-0000-000000000002'$s$, '23514');
SELECT pg_temp.expect_error($s$UPDATE public.listing_versions SET status = 'withdrawn'
    WHERE id = '30000000-0000-0000-0000-000000000001'$s$, '23514');

SET LOCAL ROLE anon;
SELECT pg_temp.expect_error('SELECT * FROM public.listings', '42501');
SELECT pg_temp.expect_error('SELECT * FROM public.public_room_versions', '42501');
SET LOCAL ROLE authenticated;
SELECT pg_temp.expect_error('SELECT * FROM public.profiles', '42501');
SELECT pg_temp.expect_error($s$SELECT public.moderate_listing_version(
    '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000002', 'approved')$s$, '42501');

SET LOCAL ROLE service_role;
SELECT public.withdraw_listing_version(
    '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000001');
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM public.public_room_versions) OR
        (SELECT current_public_version_id FROM public.listings
            WHERE id = '20000000-0000-0000-0000-000000000001') IS NOT NULL THEN
        RAISE EXCEPTION 'Withdrawal must remove publication';
    END IF;
    IF (SELECT count(*) FROM public.listing_moderation_logs) <> 7 THEN
        RAISE EXCEPTION 'Missing transactional audit events';
    END IF;
END $$;

-- Success path with real restricted grants: owner creates only auth/role fixtures above.
-- No owner insert of these listings/versions and no explicit generated ID/status columns.
-- Keep this after the fixed-fixture audit count assertion so the cases are independent.
DO $$
DECLARE
    new_listing_id uuid;
    new_version_id uuid;
    image_id uuid;
    cost_id uuid;
BEGIN
    IF current_user <> 'service_role' THEN
        RAISE EXCEPTION 'Restricted success path must run as service_role';
    END IF;

    INSERT INTO public.listings (landlord_id)
        VALUES ('10000000-0000-0000-0000-000000000001') RETURNING id INTO new_listing_id;
    INSERT INTO public.listing_versions
        (listing_id, version_number, title, address_line, province, rent_vnd, area_m2, availability)
        VALUES (new_listing_id, 1, 'Service draft', 'Synthetic address', 'Da Nang',
            3000000, 20, 'available') RETURNING id INTO new_version_id;
    IF (SELECT status FROM public.listing_versions WHERE id = new_version_id)
        IS DISTINCT FROM 'draft'::public.listing_version_status THEN
        RAISE EXCEPTION 'Inserted version must default to draft';
    END IF;
    UPDATE public.listing_versions SET title = 'Edited service draft', rent_vnd = 3100000
        WHERE id = new_version_id;
    IF NOT EXISTS (SELECT 1 FROM public.listing_versions
        WHERE id = new_version_id AND title = 'Edited service draft' AND rent_vnd = 3100000) THEN
        RAISE EXCEPTION 'Draft content update failed';
    END IF;

    -- These child operations invoke guard_snapshot_child under service_role, including FOR UPDATE.
    INSERT INTO public.listing_images (listing_version_id, storage_path, display_order)
        VALUES (new_version_id, 'synthetic/original.jpg', 0) RETURNING id INTO image_id;
    UPDATE public.listing_images SET storage_path = 'synthetic/edited.jpg' WHERE id = image_id;
    IF NOT EXISTS (SELECT 1 FROM public.listing_images
        WHERE id = image_id AND storage_path = 'synthetic/edited.jpg') THEN
        RAISE EXCEPTION 'Draft image update failed';
    END IF;
    DELETE FROM public.listing_images WHERE id = image_id;
    IF EXISTS (SELECT 1 FROM public.listing_images WHERE id = image_id) THEN
        RAISE EXCEPTION 'Draft image delete failed';
    END IF;

    INSERT INTO public.listing_costs (listing_version_id, cost_type, disclosure_status, amount_vnd)
        VALUES (new_version_id, 'water', 'specified', 100000) RETURNING id INTO cost_id;
    UPDATE public.listing_costs SET amount_vnd = 120000 WHERE id = cost_id;
    IF NOT EXISTS (SELECT 1 FROM public.listing_costs WHERE id = cost_id AND amount_vnd = 120000) THEN
        RAISE EXCEPTION 'Draft cost update failed';
    END IF;
    DELETE FROM public.listing_costs WHERE id = cost_id;
    IF EXISTS (SELECT 1 FROM public.listing_costs WHERE id = cost_id) THEN
        RAISE EXCEPTION 'Draft cost delete failed';
    END IF;

    -- Retain real children for UPDATE/DELETE rejection tests after submission.
    INSERT INTO public.listing_images (listing_version_id, storage_path, display_order)
        VALUES (new_version_id, 'synthetic/retained.jpg', 0) RETURNING id INTO image_id;
    INSERT INTO public.listing_costs (listing_version_id, cost_type, disclosure_status, amount_vnd)
        VALUES (new_version_id, 'water', 'specified', 120000) RETURNING id INTO cost_id;
    PERFORM public.submit_listing_version(new_version_id, '10000000-0000-0000-0000-000000000001');
    IF (SELECT status FROM public.listing_versions WHERE id = new_version_id)
        IS DISTINCT FROM 'pending_review'::public.listing_version_status THEN
        RAISE EXCEPTION 'Submission must transition draft to pending_review';
    END IF;

    PERFORM pg_temp.expect_error(format(
        'UPDATE public.listing_versions SET title = %L WHERE id = %L',
        'Forbidden edit', new_version_id), '23514');
    PERFORM pg_temp.expect_error(format(
        'INSERT INTO public.listing_images (listing_version_id, storage_path, display_order) VALUES (%L, %L, 1)',
        new_version_id, 'synthetic/forbidden.jpg'), '23514');
    PERFORM pg_temp.expect_error(format(
        'UPDATE public.listing_images SET storage_path = %L WHERE id = %L',
        'synthetic/forbidden.jpg', image_id), '23514');
    PERFORM pg_temp.expect_error(format('DELETE FROM public.listing_images WHERE id = %L', image_id), '23514');
    PERFORM pg_temp.expect_error(format(
        'INSERT INTO public.listing_costs (listing_version_id, cost_type, disclosure_status) VALUES (%L, %L, %L)',
        new_version_id, 'electricity', 'unknown'), '23514');
    PERFORM pg_temp.expect_error(format(
        'UPDATE public.listing_costs SET amount_vnd = 0 WHERE id = %L', cost_id), '23514');
    PERFORM pg_temp.expect_error(format('DELETE FROM public.listing_costs WHERE id = %L', cost_id), '23514');

    IF NOT EXISTS (SELECT 1 FROM public.listing_versions
        WHERE id = new_version_id AND title = 'Edited service draft' AND rent_vnd = 3100000)
        OR (SELECT count(*) FROM public.listing_images WHERE listing_version_id = new_version_id) <> 1
        OR NOT EXISTS (SELECT 1 FROM public.listing_images
            WHERE id = image_id AND storage_path = 'synthetic/retained.jpg')
        OR (SELECT count(*) FROM public.listing_costs WHERE listing_version_id = new_version_id) <> 1
        OR NOT EXISTS (SELECT 1 FROM public.listing_costs WHERE id = cost_id AND amount_vnd = 120000) THEN
        RAISE EXCEPTION 'Rejected edits must preserve the submitted snapshot';
    END IF;

    PERFORM public.moderate_listing_version(new_version_id,
        '10000000-0000-0000-0000-000000000002', 'approved');
    -- RPC runs as definer; this separate UPDATE tests guard_public_pointer FOR SHARE
    -- as service_role with a NON-NULL approved pointer (insert used NULL and skipped the lock).
    UPDATE public.listings SET landlord_visibility = 'visible' WHERE id = new_listing_id;
    IF NOT EXISTS (SELECT 1 FROM public.public_room_versions
        WHERE listing_id = new_listing_id AND listing_version_id = new_version_id) THEN
        RAISE EXCEPTION 'Service visibility update must preserve valid publication';
    END IF;
END;
$$;
RESET ROLE;
ROLLBACK;
