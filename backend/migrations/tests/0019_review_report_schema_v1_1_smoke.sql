-- Fresh disposable LOCAL only (apply 0001-0014, 0017 and 0019 as owner). Fixtures and temporary privileges roll back.
-- Never run on Supabase. Checks: one create_contract_review signature, default 1.0 and explicit 1.1, invalid versions refused,
-- service_role-only EXECUTE with SECURITY DEFINER and empty search_path, claim task carries the review's schema_version,
-- widened CHECK and the coverage CHECK (with a positive control so the failure is attributable to coverage alone).
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR EXISTS(SELECT 1 FROM auth.users)
        OR EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.review_runs) THEN
        RAISE EXCEPTION 'Fresh disposable local owner database required'; END IF;
    IF to_regprocedure('public.create_contract_review(uuid,uuid,text,text,text,integer,text)') IS NULL THEN
        RAISE EXCEPTION '0019 is not applied'; END IF;
END $$;
CREATE FUNCTION pg_temp.expect_error(statement text, expected text) RETURNS void
LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected SQLSTATE %, command succeeded',expected;
END $$;
REVOKE ALL ON FUNCTION pg_temp.expect_error(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pg_temp.expect_error(text,text) TO service_role;

INSERT INTO auth.users(id) VALUES('a1900000-0000-4000-8000-000000000001');
INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
VALUES('a1900000-0000-4000-8000-000000000002','a1900000-0000-4000-8000-000000000001',
    'a1900000-0000-4000-8000-000000000001/a1900000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
UPDATE public.contracts SET upload_status='ready';

-- 1. signature, security attributes and ACL
DO $$ DECLARE f record; BEGIN
    IF (SELECT count(*) FROM pg_proc WHERE proname='create_contract_review' AND pronamespace='public'::regnamespace)<>1 THEN
        RAISE EXCEPTION 'Expected exactly one create_contract_review'; END IF;
    FOR f IN SELECT p.oid, p.prosecdef, p.proconfig FROM pg_proc p
             WHERE p.oid IN ('public.create_contract_review(uuid,uuid,text,text,text,integer,text)'::regprocedure,
                             'public.claim_review_job_v2(uuid,integer)'::regprocedure) LOOP
        IF NOT f.prosecdef OR f.proconfig IS DISTINCT FROM ARRAY['search_path=""'] THEN
            RAISE EXCEPTION 'SECURITY DEFINER / search_path changed'; END IF;
        IF has_function_privilege('anon',f.oid,'EXECUTE') OR has_function_privilege('authenticated',f.oid,'EXECUTE')
            OR NOT has_function_privilege('service_role',f.oid,'EXECUTE') THEN
            RAISE EXCEPTION 'EXECUTE must be service_role only'; END IF;
    END LOOP;
END $$;

-- 2. versions through create_contract_review (named arguments, as PostgREST calls it)
DO $$ DECLARE actor uuid:='a1900000-0000-4000-8000-000000000001'; contract uuid:='a1900000-0000-4000-8000-000000000002';
    legacy jsonb; current jsonb; task jsonb;
BEGIN
    SET LOCAL ROLE service_role;
    legacy:=public.create_contract_review(p_actor_id=>actor,p_contract_id=>contract,p_key_hash=>repeat('1',64),
        p_fingerprint=>repeat('2',64),p_corpus_version=>'demo',p_max_attempts=>3);
    current:=public.create_contract_review(p_actor_id=>actor,p_contract_id=>contract,p_key_hash=>repeat('3',64),
        p_fingerprint=>repeat('4',64),p_corpus_version=>'demo',p_max_attempts=>3,p_schema_version=>'1.1');
    PERFORM pg_temp.expect_error(format('SELECT public.create_contract_review(%L,%L,%L,%L,%L,3,%L)',
        actor,contract,repeat('5',64),repeat('6',64),'demo','2.0'),'22023');
    PERFORM pg_temp.expect_error(format('SELECT public.create_contract_review(%L,%L,%L,%L,%L,3,NULL)',
        actor,contract,repeat('7',64),repeat('8',64),'demo'),'22023');
    RESET ROLE;
    IF (SELECT schema_version FROM public.contract_reviews WHERE id=(legacy->'review'->>'review_id')::uuid)<>'1.0'
        OR (SELECT schema_version FROM public.contract_reviews WHERE id=(current->'review'->>'review_id')::uuid)<>'1.1' THEN
        RAISE EXCEPTION 'schema_version not stamped as requested'; END IF;
    -- 3. both claims carry the row's version (claimed as service_role, compared as owner: 0014 revoked table reads)
    FOR i IN 1..2 LOOP
        SET LOCAL ROLE service_role;
        task:=public.claim_review_job_v2(gen_random_uuid(),180);
        RESET ROLE;
        IF task IS NULL OR task->>'schema_version' IS DISTINCT FROM
            (SELECT schema_version FROM public.contract_reviews WHERE id=(task->>'review_id')::uuid) THEN
            RAISE EXCEPTION 'claim task does not carry the review schema_version'; END IF;
    END LOOP;
END $$;

-- 4. CHECKs: unknown version refused; a 1.1 report needs a coverage object (positive control first)
DO $$ DECLARE v11 uuid; report jsonb; BEGIN
    SELECT id INTO v11 FROM public.contract_reviews WHERE schema_version='1.1';
    PERFORM pg_temp.expect_error(format('UPDATE public.contract_reviews SET schema_version=%L WHERE id=%L','2.0',v11),'23514');
    report:=jsonb_build_object('schema_version','1.1','corpus_version','demo','input_quality','degraded','findings','[]'::jsonb);
    UPDATE public.contract_reviews SET status='needs_attention',error_code=NULL,input_quality='degraded',
        result_json=report||jsonb_build_object('coverage','{}'::jsonb),completed_at=now() WHERE id=v11;
    PERFORM pg_temp.expect_error(format('UPDATE public.contract_reviews SET result_json=%L WHERE id=%L',report,v11),'23514');
END $$;
ROLLBACK;
