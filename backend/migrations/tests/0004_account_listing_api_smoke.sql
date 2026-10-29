-- ONLY fresh disposable LOCAL PostgreSQL/Supabase, after 0001,0002,0004.
-- psql -X -v ON_ERROR_STOP=1 -c "SET safenest.test_environment='disposable_local'" -f <file>
-- Opt-in is operator confirmation, NOT proof that a server is local. Never hosted.
BEGIN;
DO $$
BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_user<>session_user THEN
        RAISE EXCEPTION 'Fresh disposable_local owner session required';
    END IF;
    IF EXISTS (SELECT 1 FROM auth.users) OR EXISTS (SELECT 1 FROM public.listings)
        OR EXISTS (SELECT 1 FROM public.contracts) THEN
        RAISE EXCEPTION 'Fresh disposable database required; existing data must not be changed';
    END IF;
END;
$$;
CREATE FUNCTION pg_temp.expect_error(statement text,expected_state text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE=expected_state THEN RETURN; END IF;
        RAISE;
    END;
    RAISE EXCEPTION 'Expected SQLSTATE %',expected_state;
END;
$$;
GRANT EXECUTE ON FUNCTION pg_temp.expect_error(text,text) TO service_role,anon,authenticated;
INSERT INTO auth.users (id) VALUES
    ('94000000-0000-4000-8000-000000000001'),
    ('94000000-0000-4000-8000-000000000002'),
    ('94000000-0000-4000-8000-000000000003');
INSERT INTO public.user_roles (user_id,role) VALUES
    ('94000000-0000-4000-8000-000000000003','admin');
SET LOCAL ROLE service_role;
DO $$
DECLARE
    owner_id uuid := '94000000-0000-4000-8000-000000000001';
    other_id uuid := '94000000-0000-4000-8000-000000000002';
    admin_id uuid := '94000000-0000-4000-8000-000000000003';
    payload jsonb := '{"title":"[DEMO] scratch","address_line":"[DEMO]","province":"[DEMO]",
        "rent_vnd":3000000,"deposit_vnd":null,"area_m2":20.5,"availability":"available",
        "costs":[{"cost_type":"water","disclosure_status":"unknown","amount_vnd":null}]}';
    response jsonb; listing_id uuid; version_id uuid; result jsonb;
BEGIN
    PERFORM public.activate_my_role(owner_id,'landlord');
    PERFORM public.activate_my_role(owner_id,'tenant');
    PERFORM public.activate_my_role(owner_id,'tenant');
    PERFORM public.activate_my_role(other_id,'landlord');
    IF (SELECT count(*) FROM public.user_roles WHERE user_id=owner_id)<>2 THEN
        RAISE EXCEPTION 'Role activation must be idempotent';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.activate_my_role(%L,''admin'')',owner_id),'42501');
    PERFORM public.update_my_profile(owner_id,'{"phone":"0900000000","phone_sharing_consent":true}');
    IF NOT EXISTS (SELECT 1 FROM public.profiles WHERE user_id=owner_id AND phone_sharing_consent_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Consent timestamp missing';
    END IF;
    PERFORM public.update_my_profile(owner_id,'{"phone":"0900000001"}');
    IF EXISTS (SELECT 1 FROM public.profiles WHERE user_id=owner_id AND phone_sharing_consent_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Phone change must clear old consent';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.update_my_profile(%L,''{"role":"admin"}'')',owner_id),'22023');
    response := public.create_my_listing(owner_id,payload);
    listing_id := (response->>'id')::uuid;
    version_id := (response->'versions'->0->>'id')::uuid;
    IF response->>'landlord_visibility'<>'hidden' OR response->'versions'->0->>'deposit_vnd' IS NOT NULL
        OR response->'versions'->0->'costs'->0->>'amount_vnd' IS NOT NULL THEN
        RAISE EXCEPTION 'New hidden listing / NULL money invariant failed';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.get_my_listing(%L,%L)',other_id,listing_id),'P0002');
    PERFORM pg_temp.expect_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,''{"title":"wrong"}'')',
        other_id,listing_id,version_id),'P0002');
    PERFORM public.patch_my_listing_version(owner_id,listing_id,version_id,'{"title":"[DEMO] corrected"}');
    PERFORM public.submit_my_listing_version(owner_id,listing_id,version_id);
    PERFORM pg_temp.expect_error(format('SELECT public.patch_my_listing_version(%L,%L,%L,''{"costs":[]}'')',
        owner_id,listing_id,version_id),'23514');
    PERFORM pg_temp.expect_error(format('SELECT public.moderate_listing_version(%L,%L,''approved'')',version_id,owner_id),'42501');
    PERFORM public.moderate_listing_version(version_id,admin_id,'approved');
    PERFORM public.set_my_listing_visibility(owner_id,listing_id,true);
    IF NOT EXISTS (SELECT 1 FROM public.public_room_versions p WHERE p.listing_id=(response->>'id')::uuid) THEN
        RAISE EXCEPTION 'Approved visible listing missing';
    END IF;
    PERFORM pg_temp.expect_error(format('SELECT public.get_listing_contact(%L,%L)',other_id,listing_id),'P0002');
    PERFORM public.update_my_profile(owner_id,'{"phone_sharing_consent":true}');
    IF public.get_listing_contact(other_id,listing_id)->>'phone'<>'0900000001' THEN
        RAISE EXCEPTION 'Consented contact unavailable';
    END IF;
    PERFORM public.set_listing_admin_block(listing_id,admin_id,true,'[DEMO] block');
    PERFORM pg_temp.expect_error(format('SELECT public.get_listing_contact(%L,%L)',other_id,listing_id),'P0002');
    result := public.set_my_listing_visibility(owner_id,listing_id,true);
    IF result->>'admin_blocked'<>'true' OR EXISTS (SELECT 1 FROM public.public_room_versions p WHERE p.listing_id=(response->>'id')::uuid) THEN
        RAISE EXCEPTION 'Landlord show bypassed admin block';
    END IF;
    PERFORM public.set_listing_admin_block(listing_id,admin_id,false,'[DEMO] unblock');
    result := public.create_my_listing_version(owner_id,listing_id,payload);
    IF jsonb_array_length(result->'versions')<>2 OR result->>'current_public_version_id'<>version_id::text THEN
        RAISE EXCEPTION 'New draft replaced published version';
    END IF;
    version_id := (result->'versions'->0->>'id')::uuid;
    PERFORM public.submit_my_listing_version(owner_id,listing_id,version_id);
    PERFORM public.moderate_listing_version(version_id,admin_id,'needs_more_info','[DEMO] correction needed');
    IF NOT EXISTS (SELECT 1 FROM public.listing_moderation_logs
        WHERE listing_version_id=version_id AND action='needs_more_info') THEN
        RAISE EXCEPTION 'Decision audit missing';
    END IF;
END;
$$;
RESET ROLE;
SET LOCAL ROLE anon;
SELECT pg_temp.expect_error('SELECT public.activate_my_role(''94000000-0000-4000-8000-000000000001'',''admin'')','42501');
RESET ROLE;
ROLLBACK;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM auth.users WHERE id IN (
        '94000000-0000-4000-8000-000000000001','94000000-0000-4000-8000-000000000002',
        '94000000-0000-4000-8000-000000000003'))
        OR EXISTS (SELECT 1 FROM public.listings WHERE landlord_id='94000000-0000-4000-8000-000000000001') THEN
        RAISE EXCEPTION 'Fixtures were not rolled back';
    END IF;
    RAISE NOTICE '0004 smoke assertions and rollback completed';
END;
$$;
