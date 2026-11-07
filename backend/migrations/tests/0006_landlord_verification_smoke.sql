-- FRESH DISPOSABLE LOCAL DB ONLY, after 0001..0006. Never hosted.
BEGIN;
DO $$
BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_user<>session_user OR current_database() NOT LIKE 'safenest_mvp_validation_%'
        OR EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings)
        OR EXISTS(SELECT 1 FROM public.landlord_verification_cases) OR EXISTS(SELECT 1 FROM public.rental_verification_cases)
        OR EXISTS(SELECT 1 FROM public.verification_documents) OR EXISTS(SELECT 1 FROM public.verification_audit_logs) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required';
    END IF;
END;
$$;
CREATE FUNCTION pg_temp.expect_verification_error(statement text,expected text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE=expected THEN RETURN; END IF; RAISE; END;
    RAISE EXCEPTION 'Expected SQLSTATE %',expected;
END;
$$;
GRANT EXECUTE ON FUNCTION pg_temp.expect_verification_error(text,text) TO service_role,anon,authenticated;
INSERT INTO auth.users(id) VALUES ('96000000-0000-4000-8000-000000000001'),
    ('96000000-0000-4000-8000-000000000002'),('96000000-0000-4000-8000-000000000003');
INSERT INTO public.user_roles(user_id,role) VALUES ('96000000-0000-4000-8000-000000000001','landlord'),
    ('96000000-0000-4000-8000-000000000002','landlord'),('96000000-0000-4000-8000-000000000003','admin');
SET LOCAL ROLE service_role;
DO $$
DECLARE
    owner_id uuid:='96000000-0000-4000-8000-000000000001';
    other_id uuid:='96000000-0000-4000-8000-000000000002';
    admin_id uuid:='96000000-0000-4000-8000-000000000003';
    c jsonb; case_id_value uuid; document_id uuid; l1 uuid; l2 uuid; rental_id uuid; i integer; result jsonb;
    payload jsonb:='{"title":"[DEMO] verification","address_line":"[DEMO]","province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
BEGIN
    c:=public.verification_case_command(owner_id,'identity','create'); case_id_value:=(c->>'id')::uuid;
    IF c ? 'landlord_id' OR c ? 'reviewed_by' OR c->>'submission_count'<>'0' THEN RAISE EXCEPTION 'Unsafe/invalid case DTO'; END IF;
    PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''create'')',owner_id),'23505');
    PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''get'',%L)',other_id,case_id_value),'P0002');
    PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''submit'',%L)',owner_id,case_id_value),'23514');
    FOR i IN 1..3 LOOP
        document_id:=gen_random_uuid();
        result:=public.prepare_verification_document(owner_id,'identity',case_id_value,NULL,document_id,'[DEMO].png','image/png',20);
        IF result->>'storage_path'<>owner_id::text||'/'||case_id_value::text||'/'||document_id::text||'/source.png' THEN
            RAISE EXCEPTION 'Unexpected object path';
        END IF;
        PERFORM pg_temp.expect_verification_error(format('SELECT public.get_verification_document(%L,''identity'',%L,NULL,%L,false)',owner_id,case_id_value,document_id),'P0002');
        PERFORM public.transition_verification_document(owner_id,'identity',case_id_value,NULL,document_id,'ready');
        c:=public.verification_case_command(owner_id,'identity','submit',case_id_value);
        IF c->>'status'<>'pending' OR (c->>'submission_count')::integer<>i THEN RAISE EXCEPTION 'Counter/state mismatch'; END IF;
        PERFORM pg_temp.expect_verification_error(format('SELECT public.transition_verification_document(%L,''identity'',%L,NULL,%L,''cleanup_required'')',owner_id,case_id_value,document_id),'23514');
        PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''decision'',%L,NULL,''verified'')',owner_id,case_id_value),'42501');
        PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''decision'',%L,NULL,''rejected'')',admin_id,case_id_value),'22023');
        c:=public.verification_case_command(admin_id,'identity','decision',case_id_value,NULL,
            CASE WHEN i=3 THEN 'verified' ELSE 'needs_more_info' END,CASE WHEN i<3 THEN '[DEMO] clearer proof' END);
        IF i<3 THEN
            PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''submit'',%L)',owner_id,case_id_value),'23514');
        END IF;
    END LOOP;
    PERFORM public.get_verification_document(admin_id,'identity',case_id_value,NULL,document_id,true);
    PERFORM pg_temp.expect_verification_error(format('SELECT public.get_verification_document(%L,''identity'',%L,NULL,%L,true)',other_id,case_id_value,document_id),'42501');
    c:=public.verification_case_command(admin_id,'identity','reopen',case_id_value,NULL,NULL,'[DEMO] recheck');
    IF c->>'submission_count'<>'3' OR c->>'status'<>'needs_more_info' THEN RAISE EXCEPTION 'Reopen reset counter'; END IF;
    PERFORM pg_temp.expect_verification_error(format('SELECT public.prepare_verification_document(%L,''identity'',%L,NULL,%L,''x.png'',''image/png'',20)',owner_id,case_id_value,gen_random_uuid()),'23514');
    PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''identity'',''submit'',%L)',owner_id,case_id_value),'23514');
    result:=public.create_my_listing(owner_id,payload); l1:=(result->>'id')::uuid;
    result:=public.create_my_listing(owner_id,payload); l2:=(result->>'id')::uuid;
    c:=public.verification_case_command(owner_id,'rental','create',NULL,l1); rental_id:=(c->>'id')::uuid;
    PERFORM public.verification_case_command(owner_id,'rental','create',NULL,l2);
    PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''rental'',''get'',%L,%L)',owner_id,rental_id,l2),'P0002');
    PERFORM pg_temp.expect_verification_error(format('SELECT public.verification_case_command(%L,''rental'',''create'',NULL,%L)',other_id,l1),'P0002');
    document_id:=gen_random_uuid();
    PERFORM public.prepare_verification_document(owner_id,'rental',rental_id,l1,document_id,'[DEMO].pdf','application/pdf',30);
    PERFORM public.transition_verification_document(owner_id,'rental',rental_id,l1,document_id,'ready');
    PERFORM public.verification_case_command(owner_id,'rental','submit',rental_id,l1);
    PERFORM public.verification_case_command(admin_id,'rental','decision',rental_id,NULL,'verified');
    IF jsonb_array_length(public.list_verification_cases(admin_id,'rental',true,'verified',NULL,21,0))<>1 THEN
        RAISE EXCEPTION 'Admin queue mismatch';
    END IF;
    PERFORM pg_temp.expect_verification_error(format('SELECT public.get_public_verification(%L)',l1),'P0002');
    result:=public.get_my_listing(owner_id,l1);
    PERFORM public.submit_my_listing_version(owner_id,l1,(result->'versions'->0->>'id')::uuid);
    PERFORM public.moderate_listing_version((result->'versions'->0->>'id')::uuid,admin_id,'approved');
    PERFORM public.set_my_listing_visibility(owner_id,l1,true);
    result:=public.get_public_verification(l1);
    IF result->>'identity_verified'<>'false' OR result->>'rental_documents_verified'<>'true'
        OR (SELECT count(*) FROM jsonb_object_keys(result))<>3 THEN RAISE EXCEPTION 'Public badge leaked/misrepresented data'; END IF;
    PERFORM public.set_listing_admin_block(l1,admin_id,true,'[DEMO] block');
    PERFORM pg_temp.expect_verification_error(format('SELECT public.get_public_verification(%L)',l1),'P0002');
END;
$$;
RESET ROLE;
-- IDs are unique per table, not globally. Force a cross-type collision as owner
-- and prove a rental document cannot be fetched through an identity case.
DO $$
DECLARE identity_id uuid; rental_id uuid; listing_id_value uuid; file_id_value uuid:=gen_random_uuid();
    owner_id uuid:='96000000-0000-4000-8000-000000000001';
BEGIN
    SELECT id INTO STRICT identity_id FROM public.landlord_verification_cases WHERE landlord_id=owner_id;
    SELECT id,listing_id INTO STRICT rental_id,listing_id_value FROM public.rental_verification_cases WHERE status='draft';
    UPDATE public.rental_verification_cases SET id=identity_id WHERE id=rental_id;
    INSERT INTO public.verification_documents(id,rental_case_id,uploaded_by,submission_number,storage_path,
        original_filename,content_type_detected,size_bytes,upload_status)
    VALUES(file_id_value,identity_id,owner_id,1,owner_id::text||'/'||identity_id::text||'/'||file_id_value::text||'/source.png',
        '[DEMO] collision.png','image/png',10,'ready');
    PERFORM pg_temp.expect_verification_error(format('SELECT public.get_verification_document(%L,''identity'',%L,NULL,%L,false)',
        owner_id,identity_id,file_id_value),'P0002');
    PERFORM public.get_verification_document(owner_id,'rental',identity_id,listing_id_value,file_id_value,false);
END $$;
DO $$
DECLARE relation text; role_name text; column_name text;
BEGIN
    FOREACH relation IN ARRAY ARRAY['landlord_verification_cases','rental_verification_cases','verification_documents','verification_audit_logs'] LOOP
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=('public.'||relation)::regclass) THEN RAISE EXCEPTION 'RLS disabled'; END IF;
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
            IF has_table_privilege(role_name,'public.'||relation,'SELECT,INSERT,UPDATE,DELETE') THEN RAISE EXCEPTION 'Unexpected table privilege'; END IF;
            FOR column_name IN SELECT attname FROM pg_attribute WHERE attrelid=('public.'||relation)::regclass AND attnum>0 AND NOT attisdropped LOOP
                IF has_column_privilege(role_name,'public.'||relation,column_name,'SELECT,INSERT,UPDATE') THEN RAISE EXCEPTION 'Unexpected column privilege'; END IF;
            END LOOP;
        END LOOP;
    END LOOP;
    IF NOT EXISTS(SELECT 1 FROM public.verification_audit_logs WHERE action='document_read') THEN RAISE EXCEPTION 'Admin read audit missing'; END IF;
END;
$$;
-- RLS behavior is tested separately from ACL denial; service_role bypasses RLS by design.
CREATE ROLE safenest_verification_rls_probe NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
DO $$ BEGIN EXECUTE format('GRANT safenest_verification_rls_probe TO %I',current_user); END $$;
GRANT USAGE ON SCHEMA public TO safenest_verification_rls_probe;
GRANT SELECT ON public.landlord_verification_cases,public.rental_verification_cases,
    public.verification_documents,public.verification_audit_logs TO safenest_verification_rls_probe;
SET LOCAL ROLE safenest_verification_rls_probe;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM public.verification_documents) OR EXISTS(SELECT 1 FROM public.landlord_verification_cases)
        OR EXISTS(SELECT 1 FROM public.rental_verification_cases) OR EXISTS(SELECT 1 FROM public.verification_audit_logs) THEN
        RAISE EXCEPTION 'Default-deny RLS exposed evidence'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM auth.users) OR EXISTS(SELECT 1 FROM public.listings)
        OR EXISTS(SELECT 1 FROM public.verification_documents) OR EXISTS(SELECT 1 FROM public.landlord_verification_cases)
        OR EXISTS(SELECT 1 FROM public.rental_verification_cases) OR EXISTS(SELECT 1 FROM public.verification_audit_logs)
        OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname='safenest_verification_rls_probe') THEN
        RAISE EXCEPTION 'Verification fixture rollback failed'; END IF;
    RAISE NOTICE '0006 verification smoke and rollback assertions passed';
END $$;
