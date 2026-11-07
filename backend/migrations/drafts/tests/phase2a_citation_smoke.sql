-- Rollback-only tests; owned no-network local container guard is also in runner.
BEGIN;
DO $$ BEGIN
    IF current_setting('safenest.test_environment',true) IS DISTINCT FROM 'disposable_local'
        OR current_database() !~ '^safenest_mvp_validation_[0-9a-f]{32}$'
        OR current_user<>session_user OR EXISTS(SELECT 1 FROM public.contracts) THEN
        RAISE EXCEPTION 'Fresh owned disposable local fixture database required'; END IF;
END $$;
CREATE FUNCTION pg_temp.phase2a_expect(statement text,expected text) RETURNS void LANGUAGE plpgsql AS $$ BEGIN
    BEGIN EXECUTE statement; EXCEPTION WHEN OTHERS THEN IF SQLSTATE<>expected THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'Expected SQLSTATE %, command succeeded',expected;
END $$;
REVOKE ALL ON FUNCTION pg_temp.phase2a_expect(text,text) FROM PUBLIC;
CREATE FUNCTION pg_temp.inject_citation_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    RAISE EXCEPTION 'Synthetic write fault' USING ERRCODE='P9999';
END $$;
DO $$ DECLARE t jsonb; changed jsonb; b jsonb; result jsonb; target text; case_id integer; before_count bigint;
    table_name text; role_name text; attnum integer; obj oid; d jsonb; del uuid; old_status text;
BEGIN
    -- Every write boundary must roll report/provenance/evidence back together.
    FOREACH target IN ARRAY ARRAY['review_report_provenance','review_citation_attestations','review_citation_evidence','review_citation_evidence_chunks'] LOOP
        t:=safenest_private.phase2a_fixture();
        EXECUTE format('CREATE TRIGGER phase2a_write_fault BEFORE INSERT ON public.%I FOR EACH ROW EXECUTE FUNCTION pg_temp.inject_citation_failure()',target);
        PERFORM pg_temp.phase2a_expect(format('SELECT public.finish_review_job_v3(%L,%L,''completed'',NULL,%L::jsonb,%L::jsonb)',
            t->>'job_id',t->>'lease_token',t->'report',t->'bundle'),'P9999');
        IF EXISTS(SELECT 1 FROM public.contract_reviews WHERE id=(t->>'review_id')::uuid AND result_json IS NOT NULL)
            OR EXISTS(SELECT 1 FROM public.review_report_provenance WHERE review_id=(t->>'review_id')::uuid)
            OR EXISTS(SELECT 1 FROM public.review_citation_attestations WHERE review_id=(t->>'review_id')::uuid)
            OR EXISTS(SELECT 1 FROM public.review_runs WHERE id=(t->>'run_id')::uuid AND outcome<>'running') THEN
            RAISE EXCEPTION 'Partial finalization survived fault at %',target; END IF;
        EXECUTE format('DROP TRIGGER phase2a_write_fault ON public.%I',target);
        SET LOCAL ROLE service_role;
        result:=public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle');
        IF result->>'outcome'<>'accepted' THEN RAISE EXCEPTION 'Valid report refused'; END IF;
        IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'replayed' THEN
            RAISE EXCEPTION 'Exact ACK replay failed'; END IF;
        IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',
            jsonb_set(t->'bundle','{findings,0,outcome}','"abstained"'))->>'outcome'<>'conflict' THEN
            RAISE EXCEPTION 'Conflicting evidence replay accepted'; END IF;
        PERFORM public.release_review_execution((t->>'execution_id')::uuid,(t->>'lease_token')::uuid,(t->>'host_id')::uuid,
            (t->>'job_id')::uuid,(t->>'contract_id')::uuid);
        RESET ROLE;
        IF (SELECT count(*) FROM public.review_citation_evidence_chunks WHERE review_id=(t->>'review_id')::uuid)<>1 THEN
            RAISE EXCEPTION 'Evidence not persisted exactly once'; END IF;
        PERFORM pg_temp.phase2a_expect(format('UPDATE public.review_citation_attestations SET evidence_digest=repeat(''f'',64) WHERE review_id=%L',t->>'review_id'),'23514');
    END LOOP;
    -- Source status/registry changes are trusted-source failures, not empty success.
    FOREACH old_status IN ARRAY ARRAY['unverified','superseded','repealed','amended'] LOOP
        BEGIN
            t:=safenest_private.phase2a_fixture();
            UPDATE public.legal_documents SET legal_status=old_status;
            IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'source_changed' THEN
                RAISE EXCEPTION 'Inactive source accepted'; END IF;
            RAISE EXCEPTION 'Rollback synthetic status case' USING ERRCODE='P9998';
        EXCEPTION WHEN SQLSTATE 'P9998' THEN NULL; END;
    END LOOP;
    FOR case_id IN 1..2 LOOP
        BEGIN
            t:=safenest_private.phase2a_fixture();
            IF case_id=1 THEN
                UPDATE safenest_private.legal_policy_releases SET approved=false;
            ELSE
                UPDATE safenest_private.legal_manifest_releases SET approved=false;
                UPDATE safenest_private.legal_manifest_releases SET approved=true;
            END IF;
            IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'source_changed' THEN
                RAISE EXCEPTION 'Withdrawn/ABA registry accepted'; END IF;
            RAISE EXCEPTION 'Rollback synthetic registry case' USING ERRCODE='P9998';
        EXCEPTION WHEN SQLSTATE 'P9998' THEN NULL; END;
    END LOOP;
    -- Re-sealed negative inputs reach the independent finalizer checks, not just digest rejection.
    FOR case_id IN 1..10 LOOP
        t:=safenest_private.phase2a_fixture(); b:=t->'bundle';
        b:=CASE case_id
            WHEN 1 THEN jsonb_set(b,'{review_id}',to_jsonb(gen_random_uuid()))
            WHEN 2 THEN jsonb_set(b,'{run_id}',to_jsonb(gen_random_uuid()))
            WHEN 3 THEN jsonb_set(b,'{contract_id}',to_jsonb(gen_random_uuid()))
            WHEN 4 THEN jsonb_set(b,'{corpus_version}','"wrong-corpus"')
            WHEN 5 THEN jsonb_set(b,'{findings,0,references,0,source_sha256}',to_jsonb(repeat('f',64)))
            WHEN 6 THEN jsonb_set(b,'{findings,0,references,0,article_number}','"wrong-article"')
            WHEN 7 THEN jsonb_set(b,'{findings,0,references,0,clause_number}','"wrong-clause"')
            WHEN 8 THEN jsonb_set(b,'{findings,0,references,0,chunks,0,content_sha256}',to_jsonb(repeat('f',64)))
            WHEN 9 THEN jsonb_set(b,'{findings,0,references,0,approval_epoch}','999')
            ELSE jsonb_set(b,'{findings,0,references}','[]') END;
        changed:=safenest_private.phase2a_rebind(t,b);
        PERFORM pg_temp.phase2a_expect(format('SELECT public.finish_review_job_v3(%L,%L,''completed'',NULL,%L::jsonb,%L::jsonb)',
            changed->>'job_id',changed->>'lease_token',changed->'report',changed->'bundle'),'23514');
        IF EXISTS(SELECT 1 FROM public.review_report_provenance WHERE review_id=(t->>'review_id')::uuid) THEN RAISE EXCEPTION 'Negative input published'; END IF;
    END LOOP;
    t:=safenest_private.phase2a_fixture();
    PERFORM pg_temp.phase2a_expect(format('SELECT public.finish_review_job(%L,%L,''completed'',NULL,%L::jsonb)',
        t->>'job_id',t->>'lease_token',t->'report'),'23514');
    -- No extra fields (even with a trusted digest) may persist private data.
    changed:=safenest_private.phase2a_rebind(t,(t->'bundle')||'{"raw_prompt":"forbidden"}');
    PERFORM pg_temp.phase2a_expect(format('SELECT public.finish_review_job_v3(%L,%L,''completed'',NULL,%L::jsonb,%L::jsonb)',
        changed->>'job_id',changed->>'lease_token',changed->'report',changed->'bundle'),'23514');
    FOR case_id IN 1..2 LOOP
        t:=safenest_private.phase2a_fixture(case_id=1,false);
        SET LOCAL ROLE service_role;
        IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'accepted' THEN
            RAISE EXCEPTION 'Abstained/not_configured failed'; END IF;
        RESET ROLE;
        IF NOT EXISTS(SELECT 1 FROM public.review_citation_attestations WHERE review_id=(t->>'review_id')::uuid)
            OR EXISTS(SELECT 1 FROM public.review_citation_evidence WHERE review_id=(t->>'review_id')::uuid) THEN RAISE EXCEPTION 'Empty result not honestly attested'; END IF;
    END LOOP;
    t:=safenest_private.phase2a_fixture(false,false);
    changed:=safenest_private.phase2a_rebind(t,jsonb_set(t->'bundle','{findings}','[]'),jsonb_set(t->'report','{findings}','[]'));
    IF public.finish_review_job_v3((changed->>'job_id')::uuid,(changed->>'lease_token')::uuid,'completed',NULL,changed->'report',changed->'bundle')->>'outcome'<>'accepted' THEN
        RAISE EXCEPTION 'Zero findings header failed'; END IF;
    t:=safenest_private.phase2a_fixture(true,true,true);
    PERFORM pg_temp.phase2a_expect(format('SELECT public.finish_review_job_v3(%L,%L,''completed'',NULL,%L::jsonb,%L::jsonb)',
        t->>'job_id',t->>'lease_token',t->'report',t->'bundle'),'23514');
    t:=safenest_private.phase2a_fixture(false,false,true);
    IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'accepted' THEN
        RAISE EXCEPTION 'MOCK not_configured compatibility failed'; END IF;
    -- Existing status/error matrix, no fabricated evidence on failure/unreadable.
    t:=safenest_private.phase2a_fixture(false,false);
    IF NOT public.finish_review_job((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'needs_attention','DOCUMENT_UNREADABLE',NULL) THEN
        RAISE EXCEPTION 'Unreadable compatibility failed'; END IF;
    t:=safenest_private.phase2a_fixture(false,false);
    IF NOT public.finish_review_job((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'failed','PIPELINE_ERROR',NULL) THEN
        RAISE EXCEPTION 'Failure compatibility failed'; END IF;
    t:=safenest_private.phase2a_fixture(false,false);
    UPDATE public.review_jobs SET max_attempts=1 WHERE id=(t->>'job_id')::uuid;
    IF NOT public.retry_review_job((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'PIPELINE_ERROR',1) THEN
        RAISE EXCEPTION 'Retry exhaustion refused'; END IF;
    IF NOT EXISTS(SELECT 1 FROM public.review_runs WHERE id=(t->>'run_id')::uuid AND outcome='failed')
        OR EXISTS(SELECT 1 FROM public.review_citation_attestations WHERE run_id=(t->>'run_id')::uuid) THEN
        RAISE EXCEPTION 'Retry exhaustion bypassed error/null-report semantics'; END IF;
    t:=safenest_private.phase2a_fixture(false,false);
    PERFORM public.release_review_execution((t->>'execution_id')::uuid,(t->>'lease_token')::uuid,(t->>'host_id')::uuid,(t->>'job_id')::uuid,(t->>'contract_id')::uuid);
    IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'stale' THEN
        RAISE EXCEPTION 'Released execution wrote report'; END IF;
    -- Accepted deletion blocks reads/finalization immediately; full purge preserves tombstone.
    t:=safenest_private.phase2a_fixture();
    PERFORM public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle');
    PERFORM public.release_review_execution((t->>'execution_id')::uuid,(t->>'lease_token')::uuid,(t->>'host_id')::uuid,(t->>'job_id')::uuid,(t->>'contract_id')::uuid);
    del:=public.request_contract_deletion('a2a00000-0000-4000-8000-000000000001',(t->>'contract_id')::uuid);
    IF public.finish_review_job_v3((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,t->'report',t->'bundle')->>'outcome'<>'deleted' THEN
        RAISE EXCEPTION 'Deletion resurrected report'; END IF;
    UPDATE public.review_jobs SET quiescence_until=clock_timestamp()-interval '1 second' WHERE id=(t->>'job_id')::uuid;
    d:=public.claim_contract_deletion(180);
    IF d->>'deletion_request_id' IS DISTINCT FROM del::text OR NOT public.finish_contract_deletion(del,(d->>'lease_token')::uuid,true) THEN
        RAISE EXCEPTION 'Ledger purge failed'; END IF;
    IF EXISTS(SELECT 1 FROM public.review_citation_attestations WHERE contract_id=(t->>'contract_id')::uuid)
        OR EXISTS(SELECT 1 FROM safenest_private.review_citation_contexts WHERE contract_id=(t->>'contract_id')::uuid)
        OR NOT EXISTS(SELECT 1 FROM public.data_deletion_requests WHERE id=del AND status='completed') THEN RAISE EXCEPTION 'Purge/tombstone mismatch'; END IF;

    -- ACL tests (including effective inherited and column privileges), not a row filter test.
    FOREACH table_name IN ARRAY ARRAY['public.review_citation_attestations','public.review_citation_evidence','public.review_citation_evidence_chunks',
        'safenest_private.review_citation_contexts','safenest_private.review_citation_receipts','safenest_private.legal_policy_releases',
        'safenest_private.legal_manifest_releases','safenest_private.legal_source_approvals','safenest_private.citation_protocol'] LOOP
        obj:=table_name::regclass;
        IF EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE c.oid=obj AND a.grantee=0)
            OR EXISTS(SELECT 1 FROM pg_attribute c,LATERAL aclexplode(c.attacl) a WHERE c.attrelid=obj AND c.attnum>0 AND a.grantee=0) THEN
            RAISE EXCEPTION 'PUBLIC ACL leak'; END IF;
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
            IF has_table_privilege(role_name,obj,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN
                RAISE EXCEPTION 'Inherited/table privilege leak % %',role_name,table_name; END IF;
            FOR attnum IN SELECT a.attnum FROM pg_attribute a WHERE a.attrelid=obj AND a.attnum>0 AND NOT a.attisdropped LOOP
                IF has_column_privilege(role_name,obj,attnum::smallint,'SELECT,INSERT,UPDATE,REFERENCES') THEN
                    RAISE EXCEPTION 'Column privilege leak'; END IF;
            END LOOP;
        END LOOP;
    END LOOP;
    IF EXISTS(SELECT 1 FROM pg_proc p WHERE p.pronamespace='safenest_private'::regnamespace AND p.proname LIKE '%phase2a_legacy'
        AND (has_function_privilege('service_role',p.oid,'EXECUTE') OR has_function_privilege('anon',p.oid,'EXECUTE')
             OR has_function_privilege('authenticated',p.oid,'EXECUTE'))) THEN RAISE EXCEPTION 'Legacy helper bypass'; END IF;
    FOR obj IN SELECT p.oid FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.proname IN
        ('claim_review_job_v3','finish_review_job_v3','record_citation_validation') LOOP
        IF has_function_privilege('anon',obj,'EXECUTE') OR has_function_privilege('authenticated',obj,'EXECUTE')
            OR NOT has_function_privilege('service_role',obj,'EXECUTE') OR EXISTS(SELECT 1 FROM pg_proc p,
                LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=obj AND a.grantee=0) THEN
            RAISE EXCEPTION 'RPC privilege mismatch'; END IF;
    END LOOP;
    -- Independent RLS default-deny probe: temporary ACL makes row filtering observable.
    GRANT SELECT ON public.review_citation_attestations TO authenticated;
    SET LOCAL ROLE authenticated;
    SELECT count(*) INTO before_count FROM public.review_citation_attestations;
    RESET ROLE;
    REVOKE SELECT ON public.review_citation_attestations FROM authenticated;
    IF before_count<>0 OR NOT EXISTS(SELECT 1 FROM public.review_citation_attestations) THEN RAISE EXCEPTION 'RLS probe invalid'; END IF;
    UPDATE safenest_private.citation_protocol SET enforced=true;
    PERFORM pg_temp.phase2a_expect('SELECT public.claim_review_job_v2(gen_random_uuid(),180)','55000');
END $$;
ROLLBACK;
DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM public.contracts) OR EXISTS(SELECT 1 FROM public.review_runs)
        OR EXISTS(SELECT 1 FROM public.review_citation_attestations) OR EXISTS(SELECT 1 FROM public.review_citation_evidence)
        OR EXISTS(SELECT 1 FROM public.review_citation_evidence_chunks)
        OR EXISTS(SELECT 1 FROM safenest_private.review_citation_contexts)
        OR EXISTS(SELECT 1 FROM safenest_private.review_citation_receipts)
        OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgname='phase2a_write_fault') THEN
        RAISE EXCEPTION 'Smoke fixture/trigger survived rollback'; END IF;
END $$;
