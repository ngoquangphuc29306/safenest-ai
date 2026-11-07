-- PREPARED ONLY. Requires sequential 0003_contract_extractions and 0004_account_listing_api.
-- Independent of the historical DRAFT vector 0003, which must not be applied here.
-- New review/job/deletion RPCs are backend-only; actor IDs must come from verified Auth.
BEGIN;

CREATE TABLE public.contract_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_id uuid NOT NULL REFERENCES public.contracts(id),
    owner_id uuid NOT NULL REFERENCES auth.users(id),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','processing','completed','needs_attention','failed','cancelled')),
    schema_version varchar(20) NOT NULL CHECK (schema_version='1.0'),
    corpus_version varchar(50) NOT NULL CHECK (btrim(corpus_version)<>''),
    input_quality text CHECK (input_quality IN ('acceptable','degraded','unreadable')),
    result_json jsonb,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz,
    UNIQUE (id,contract_id),
    CHECK (coalesce((
        (status IN ('queued','processing') AND error_code IS NULL AND result_json IS NULL)
        OR (status='completed' AND error_code IS NULL AND result_json IS NOT NULL AND input_quality='acceptable')
        OR (status='needs_attention' AND (
            (error_code='DOCUMENT_UNREADABLE' AND result_json IS NULL AND input_quality='unreadable')
            OR (error_code IS NULL AND result_json IS NOT NULL AND input_quality='degraded')))
        OR (status='failed' AND error_code IN ('SCHEMA_VALIDATION_FAILED','LLM_TIMEOUT','PIPELINE_ERROR') AND result_json IS NULL)
        OR (status='cancelled' AND error_code='REVIEW_CANCELLED' AND result_json IS NULL)
    ),false)),
    CHECK (result_json IS NULL OR coalesce(CASE WHEN jsonb_typeof(result_json)='object'
        AND jsonb_typeof(result_json->'findings')='array' THEN
        result_json->>'schema_version'=schema_version AND result_json->>'corpus_version'=corpus_version
        AND result_json->>'input_quality'=input_quality AND jsonb_array_length(result_json->'findings')<=30
        ELSE false END,false))
);
CREATE INDEX contract_reviews_owner_created ON public.contract_reviews(owner_id,created_at DESC,id);
CREATE INDEX contract_reviews_contract_created ON public.contract_reviews(contract_id,created_at DESC,id);

CREATE TABLE public.review_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id uuid NOT NULL UNIQUE REFERENCES public.contract_reviews(id),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','retry_wait','succeeded','failed','cancelled')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count>=0),
    max_attempts integer NOT NULL CHECK (max_attempts BETWEEN 1 AND 10),
    available_at timestamptz NOT NULL DEFAULT now(),
    claimed_at timestamptz,
    lease_expires_at timestamptz,
    lease_token uuid,
    quiescence_until timestamptz,
    worker_id uuid,
    last_error_code text CHECK (last_error_code IN ('SCHEMA_VALIDATION_FAILED','LLM_TIMEOUT','PIPELINE_ERROR','REVIEW_CANCELLED')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (attempt_count<=max_attempts),
    CHECK ((status='running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND worker_id IS NOT NULL)
        OR (status<>'running' AND lease_token IS NULL AND lease_expires_at IS NULL AND worker_id IS NULL))
);
CREATE INDEX review_jobs_queue ON public.review_jobs(status,available_at,lease_expires_at,id);

CREATE TABLE public.idempotency_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id),
    key_hash text NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
    resource_type text NOT NULL CHECK (resource_type='contract_review'),
    request_fingerprint text NOT NULL CHECK (request_fingerprint ~ '^[0-9a-f]{64}$'),
    resource_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now()+interval '24 hours',
    UNIQUE (user_id,key_hash,resource_type),
    CHECK (expires_at>=created_at+interval '24 hours')
);
-- No automatic key expiry: retaining longer than 24h is intentional for prototype retries.

-- Reuse the existing OCR metadata table. Preserve nullable review_id for pre-review extraction.
-- Explicit purge replaces the old cascade so unregistered Storage cleanup cannot be assumed.
ALTER TABLE public.contract_extractions DROP CONSTRAINT contract_extractions_contract_id_fkey;
ALTER TABLE public.contract_extractions ADD CONSTRAINT contract_extractions_contract_id_fkey
    FOREIGN KEY (contract_id) REFERENCES public.contracts(id);
ALTER TABLE public.contract_extractions ADD CONSTRAINT contract_extractions_review_same_contract
    FOREIGN KEY (review_id,contract_id) REFERENCES public.contract_reviews(id,contract_id);
CREATE FUNCTION safenest_private.guard_extraction_parent() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$
DECLARE owner_uuid uuid;
BEGIN
    SELECT owner_id INTO owner_uuid FROM public.contracts WHERE id=NEW.contract_id
        AND deletion_status='active' AND upload_status='ready' FOR SHARE;
    IF owner_uuid IS NULL THEN RAISE EXCEPTION 'Contract unavailable' USING ERRCODE='P0002'; END IF;
    IF NEW.extracted_text_path IS DISTINCT FROM owner_uuid::text||'/'||NEW.contract_id::text||'/extractions/'||NEW.id::text||'.json' THEN
        RAISE EXCEPTION 'Invalid private extraction path' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER contract_extractions_parent_guard BEFORE INSERT OR UPDATE ON public.contract_extractions
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_extraction_parent();
-- Existing service SELECT/INSERT/DELETE ACL is retained for the OCR internal service.
-- New worker uses the pure extraction interface, never the legacy unfenced persistence helper.

CREATE TABLE public.data_deletion_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    requester_id uuid NOT NULL REFERENCES auth.users(id),
    resource_type text NOT NULL CHECK (resource_type='contract'),
    resource_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'accepted' CHECK (status IN ('accepted','processing','completed','failed','retention_exception')),
    accepted_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    last_error_code text CHECK (last_error_code='DELETION_FAILED'),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 3),
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    lease_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (requester_id,resource_type,resource_id),
    CHECK ((status='processing' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)
        OR (status<>'processing' AND lease_token IS NULL AND lease_expires_at IS NULL))
);
CREATE INDEX deletion_requests_queue ON public.data_deletion_requests(status,available_at,lease_expires_at);
CREATE TABLE public.audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id uuid REFERENCES auth.users(id),
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid NOT NULL,
    reason text,
    metadata jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(metadata)='object'),
    created_at timestamptz NOT NULL DEFAULT now()
);

DO $$
DECLARE n text;
BEGIN
    FOREACH n IN ARRAY ARRAY['contract_reviews','review_jobs','idempotency_keys','data_deletion_requests','audit_logs'] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',n);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,anon,authenticated,service_role',n);
    END LOOP;
END;
$$;
-- No base-table grants or client policies. RPC results enforce owner/deletion state atomically.

CREATE OR REPLACE FUNCTION safenest_private.guard_contract_upload() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.upload_status<>'cleanup_required' AND OLD.deletion_status<>'deleting' THEN
            RAISE EXCEPTION 'Cleanup state required' USING ERRCODE='23514';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='INSERT' THEN
        IF NEW.upload_status<>'pending' OR NEW.deletion_status<>'active' THEN
            RAISE EXCEPTION 'New uploads must be pending and active' USING ERRCODE='23514';
        END IF;
    ELSE
        IF (to_jsonb(NEW)-ARRAY['upload_status','updated_at','deletion_status','deletion_requested_at','deleted_at'])
            IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['upload_status','updated_at','deletion_status','deletion_requested_at','deleted_at']) THEN
            RAISE EXCEPTION 'Upload metadata is immutable' USING ERRCODE='23514';
        END IF;
        IF NEW.upload_status IS DISTINCT FROM OLD.upload_status AND NOT (
            (OLD.upload_status='pending' AND NEW.upload_status IN ('ready','cleanup_required'))
            OR (OLD.upload_status='ready' AND NEW.upload_status='cleanup_required')
        ) THEN RAISE EXCEPTION 'Invalid upload transition' USING ERRCODE='23514'; END IF;
        IF NEW.upload_status='ready' AND OLD.upload_status<>'ready' AND NEW.deletion_status<>'active' THEN
            RAISE EXCEPTION 'Deleted contract cannot become ready' USING ERRCODE='23514';
        END IF;
        IF NEW.deletion_status IS DISTINCT FROM OLD.deletion_status AND NOT (
            (OLD.deletion_status='active' AND OLD.upload_status='ready' AND NEW.deletion_status='deletion_requested')
            OR (OLD.deletion_status='deletion_requested' AND NEW.deletion_status='deleting')
            OR (OLD.deletion_status='deleting' AND NEW.deletion_status='deletion_failed')
            OR (OLD.deletion_status='deletion_failed' AND NEW.deletion_status='deleting')
        ) THEN RAISE EXCEPTION 'Invalid deletion transition' USING ERRCODE='23514'; END IF;
    END IF;
    NEW.updated_at:=now();
    RETURN NEW;
END;
$$;

CREATE FUNCTION safenest_private.contract_metadata(p_contract_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT jsonb_build_object('contract_id',id,'original_filename',original_filename,
        'detected_content_type',detected_content_type,'size_bytes',size_bytes,
        'deletion_status',deletion_status,'created_at',created_at)
    FROM public.contracts WHERE id=p_contract_id;
$$;
CREATE FUNCTION public.get_my_contract(p_actor_id uuid,p_contract_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    PERFORM 1 FROM public.contracts WHERE id=p_contract_id AND owner_id=p_actor_id
        AND upload_status='ready' AND deletion_status='active' FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Contract unavailable' USING ERRCODE='P0002'; END IF;
    RETURN safenest_private.contract_metadata(p_contract_id);
END;
$$;
CREATE FUNCTION public.list_my_contracts(p_actor_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE='22023';
    END IF;
    RETURN coalesce((SELECT jsonb_agg(safenest_private.contract_metadata(c.id) ORDER BY c.created_at DESC,c.id)
        FROM (SELECT id,created_at FROM public.contracts WHERE owner_id=p_actor_id AND upload_status='ready'
            AND deletion_status='active' ORDER BY created_at DESC,id LIMIT p_limit OFFSET p_offset) c),'[]'::jsonb);
END;
$$;

CREATE FUNCTION safenest_private.review_response(p_review_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT jsonb_build_object('review_id',id,'contract_id',contract_id,'status',status,'error_code',error_code,
        'created_at',created_at,'started_at',started_at,'completed_at',completed_at,'report',result_json)
    FROM public.contract_reviews WHERE id=p_review_id;
$$;
CREATE FUNCTION public.get_my_review(p_actor_id uuid,p_review_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE contract_id uuid;
BEGIN
    SELECT r.contract_id INTO contract_id FROM public.contract_reviews r
        JOIN public.contracts c ON c.id=r.contract_id WHERE r.id=p_review_id AND r.owner_id=p_actor_id
        AND c.owner_id=p_actor_id AND c.upload_status='ready' AND c.deletion_status='active' FOR SHARE OF c;
    IF contract_id IS NULL THEN RAISE EXCEPTION 'Review unavailable' USING ERRCODE='P0002'; END IF;
    RETURN safenest_private.review_response(p_review_id);
END;
$$;

CREATE FUNCTION public.create_contract_review(p_actor_id uuid,p_contract_id uuid,p_key_hash text,
    p_fingerprint text,p_corpus_version text,p_max_attempts integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; key_row public.idempotency_keys; review_id uuid;
BEGIN
    SELECT * INTO c FROM public.contracts WHERE id=p_contract_id AND owner_id=p_actor_id FOR UPDATE;
    IF c.id IS NULL OR c.deletion_status<>'active' THEN
        RAISE EXCEPTION 'Contract unavailable' USING ERRCODE='P0002';
    END IF;
    IF c.upload_status<>'ready' THEN RAISE EXCEPTION 'Contract not ready' USING ERRCODE='SN002'; END IF;
    IF p_key_hash IS NULL OR p_key_hash !~ '^[0-9a-f]{64}$' OR p_fingerprint IS NULL OR p_fingerprint !~ '^[0-9a-f]{64}$'
        OR p_corpus_version IS NULL OR btrim(p_corpus_version)='' THEN
        RAISE EXCEPTION 'Invalid review parameters' USING ERRCODE='22023';
    END IF;
    -- Same user/key across different contracts also serializes. Hash collisions only serialize extra work.
    PERFORM pg_advisory_xact_lock(hashtextextended(p_actor_id::text||p_key_hash,0));
    SELECT * INTO key_row FROM public.idempotency_keys
        WHERE user_id=p_actor_id AND key_hash=p_key_hash AND resource_type='contract_review';
    IF key_row.id IS NOT NULL THEN
        IF key_row.request_fingerprint<>p_fingerprint THEN
            RAISE EXCEPTION 'Idempotency conflict' USING ERRCODE='SN001';
        END IF;
        RETURN jsonb_build_object('created',false,'review',safenest_private.review_response(key_row.resource_id));
    END IF;
    INSERT INTO public.contract_reviews (contract_id,owner_id,schema_version,corpus_version)
        VALUES (p_contract_id,p_actor_id,'1.0',p_corpus_version) RETURNING id INTO review_id;
    INSERT INTO public.review_jobs (review_id,max_attempts) VALUES (review_id,p_max_attempts);
    INSERT INTO public.idempotency_keys (user_id,key_hash,resource_type,request_fingerprint,resource_id)
        VALUES (p_actor_id,p_key_hash,'contract_review',p_fingerprint,review_id);
    RETURN jsonb_build_object('created',true,'review',safenest_private.review_response(review_id));
END;
$$;

CREATE FUNCTION public.list_my_contract_reviews(p_actor_id uuid,p_contract_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    PERFORM public.get_my_contract(p_actor_id,p_contract_id);
    IF p_limit IS NULL OR p_offset IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset NOT BETWEEN 0 AND 10000 THEN
        RAISE EXCEPTION 'Invalid pagination' USING ERRCODE='22023';
    END IF;
    RETURN coalesce((SELECT jsonb_agg(safenest_private.review_response(r.id) ORDER BY r.created_at DESC,r.id)
        FROM (SELECT id,created_at FROM public.contract_reviews WHERE contract_id=p_contract_id AND owner_id=p_actor_id
            ORDER BY created_at DESC,id LIMIT p_limit OFFSET p_offset) r),'[]'::jsonb);
END;
$$;

-- Global lock order for job/deletion paths is contract -> review -> job/request.
CREATE FUNCTION public.claim_review_job(p_worker_id uuid,p_lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; r public.contract_reviews; j public.review_jobs; token uuid;
BEGIN
    IF p_worker_id IS NULL OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'Invalid worker lease' USING ERRCODE='22023';
    END IF;
    SELECT c0.* INTO c FROM public.contracts c0 JOIN public.contract_reviews r0 ON r0.contract_id=c0.id
        JOIN public.review_jobs j0 ON j0.review_id=r0.id
        WHERE c0.deletion_status='active' AND c0.upload_status='ready' AND (
            (j0.status IN ('queued','retry_wait') AND j0.available_at<=clock_timestamp())
            OR (j0.status='running' AND j0.lease_expires_at<=clock_timestamp()))
        ORDER BY j0.available_at,j0.id LIMIT 1 FOR UPDATE OF c0 SKIP LOCKED;
    IF c.id IS NULL THEN RETURN NULL; END IF;
    SELECT r0.* INTO r FROM public.contract_reviews r0 JOIN public.review_jobs j0 ON j0.review_id=r0.id
        WHERE r0.contract_id=c.id AND ((j0.status IN ('queued','retry_wait') AND j0.available_at<=clock_timestamp())
            OR (j0.status='running' AND j0.lease_expires_at<=clock_timestamp()))
        ORDER BY j0.available_at,j0.id LIMIT 1 FOR UPDATE OF r0 SKIP LOCKED;
    IF r.id IS NULL THEN RETURN NULL; END IF;
    SELECT * INTO j FROM public.review_jobs WHERE review_id=r.id FOR UPDATE SKIP LOCKED;
    IF j.id IS NULL THEN RETURN NULL; END IF;
    IF j.attempt_count>=j.max_attempts THEN
        UPDATE public.review_jobs SET status='failed',last_error_code='PIPELINE_ERROR',lease_token=NULL,
            lease_expires_at=NULL,worker_id=NULL,updated_at=now() WHERE id=j.id;
        UPDATE public.contract_reviews SET status='failed',error_code='PIPELINE_ERROR',result_json=NULL,
            completed_at=now() WHERE id=r.id;
        RETURN NULL;
    END IF;
    token:=gen_random_uuid();
    UPDATE public.review_jobs SET status='running',attempt_count=attempt_count+1,claimed_at=clock_timestamp(),
        lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),lease_token=token,
        worker_id=p_worker_id,updated_at=now() WHERE id=j.id;
    UPDATE public.contract_reviews SET status='processing',error_code=NULL,result_json=NULL,
        started_at=coalesce(started_at,now()),completed_at=NULL WHERE id=r.id;
    RETURN jsonb_build_object('job_id',j.id,'review_id',r.id,'contract_id',c.id,'lease_token',token,
        'corpus_version',r.corpus_version,'storage_path',c.storage_path,'content_type',c.detected_content_type,
        'size_bytes',c.size_bytes,'attempt_count',j.attempt_count+1,'owner_id',c.owner_id);
END;
$$;

CREATE FUNCTION public.finish_review_job(p_job_id uuid,p_lease_token uuid,p_status text,p_error_code text,p_report jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE contract_id uuid; r public.contract_reviews; j public.review_jobs;
BEGIN
    SELECT r0.contract_id INTO contract_id FROM public.review_jobs j0 JOIN public.contract_reviews r0
        ON r0.id=j0.review_id WHERE j0.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=contract_id AND deletion_status='active' AND upload_status='ready' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT r0.* INTO r FROM public.contract_reviews r0 JOIN public.review_jobs j0 ON j0.review_id=r0.id
        WHERE j0.id=p_job_id FOR UPDATE OF r0;
    SELECT * INTO j FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    IF j.status<>'running' OR j.lease_token IS DISTINCT FROM p_lease_token OR j.lease_expires_at<=clock_timestamp() THEN
        RETURN false;
    END IF;
    IF p_status IS NULL OR p_status NOT IN ('completed','needs_attention','failed') THEN
        RAISE EXCEPTION 'Invalid terminal status' USING ERRCODE='22023';
    END IF;
    UPDATE public.contract_reviews SET status=p_status,error_code=p_error_code,result_json=p_report,
        input_quality=CASE WHEN p_status='needs_attention' AND p_report IS NULL THEN 'unreadable'
            ELSE p_report->>'input_quality' END,completed_at=now() WHERE id=r.id;
    UPDATE public.review_jobs SET status=CASE WHEN p_status='failed' THEN 'failed' ELSE 'succeeded' END,
        last_error_code=CASE WHEN p_status='failed' THEN p_error_code END,
        lease_token=NULL,lease_expires_at=NULL,worker_id=NULL,updated_at=now() WHERE id=j.id;
    RETURN true;
END;
$$;

CREATE FUNCTION public.retry_review_job(p_job_id uuid,p_lease_token uuid,p_error_code text,p_delay_seconds integer)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE contract_id uuid; j public.review_jobs;
BEGIN
    SELECT r.contract_id INTO contract_id FROM public.review_jobs x JOIN public.contract_reviews r ON r.id=x.review_id WHERE x.id=p_job_id;
    PERFORM 1 FROM public.contracts WHERE id=contract_id AND deletion_status='active' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM public.contract_reviews WHERE id=(SELECT review_id FROM public.review_jobs WHERE id=p_job_id) FOR UPDATE;
    SELECT * INTO j FROM public.review_jobs WHERE id=p_job_id FOR UPDATE;
    IF j.status<>'running' OR j.lease_token IS DISTINCT FROM p_lease_token OR j.lease_expires_at<=clock_timestamp() THEN RETURN false; END IF;
    IF p_error_code IS NULL OR p_error_code NOT IN ('LLM_TIMEOUT','PIPELINE_ERROR')
        OR p_delay_seconds IS NULL OR p_delay_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'Invalid retry' USING ERRCODE='22023';
    END IF;
    IF j.attempt_count>=j.max_attempts THEN
        RETURN public.finish_review_job(p_job_id,p_lease_token,'failed',p_error_code,NULL);
    END IF;
    UPDATE public.review_jobs SET status='retry_wait',last_error_code=p_error_code,
        available_at=clock_timestamp()+make_interval(secs=>p_delay_seconds),lease_token=NULL,
        lease_expires_at=NULL,worker_id=NULL,updated_at=now() WHERE id=j.id;
    UPDATE public.contract_reviews SET status='queued',error_code=NULL,result_json=NULL WHERE id=j.review_id;
    RETURN true;
END;
$$;

CREATE FUNCTION public.request_contract_deletion(p_actor_id uuid,p_contract_id uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; deletion_id uuid;
BEGIN
    SELECT * INTO c FROM public.contracts WHERE id=p_contract_id AND owner_id=p_actor_id FOR UPDATE;
    SELECT id INTO deletion_id FROM public.data_deletion_requests
        WHERE requester_id=p_actor_id AND resource_type='contract' AND resource_id=p_contract_id;
    IF deletion_id IS NOT NULL THEN RETURN deletion_id; END IF;
    IF c.id IS NULL OR c.upload_status<>'ready' OR c.deletion_status<>'active' THEN
        RAISE EXCEPTION 'Contract unavailable' USING ERRCODE='P0002';
    END IF;
    UPDATE public.contracts SET deletion_status='deletion_requested',deletion_requested_at=now() WHERE id=c.id;
    INSERT INTO public.data_deletion_requests (requester_id,resource_type,resource_id)
        VALUES (p_actor_id,'contract',c.id) RETURNING id INTO deletion_id;
    UPDATE public.contract_reviews SET status='cancelled',error_code='REVIEW_CANCELLED',result_json=NULL,
        completed_at=now() WHERE contract_id=c.id;
    UPDATE public.review_jobs SET quiescence_until=CASE WHEN status='running' THEN lease_expires_at ELSE quiescence_until END,
        status='cancelled',last_error_code='REVIEW_CANCELLED',lease_token=NULL,
        lease_expires_at=NULL,worker_id=NULL,updated_at=now()
        WHERE review_id IN (SELECT id FROM public.contract_reviews WHERE contract_id=c.id)
        AND status IN ('queued','running','retry_wait');
    INSERT INTO public.audit_logs (actor_id,action,resource_type,resource_id)
        VALUES (p_actor_id,'deletion_accepted','contract',c.id);
    RETURN deletion_id;
END;
$$;
CREATE FUNCTION public.get_my_deletion_request(p_actor_id uuid,p_deletion_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE response jsonb;
BEGIN
    SELECT jsonb_build_object('deletion_request_id',id,'status',status,'accepted_at',accepted_at,
        'completed_at',completed_at,'error_code',last_error_code) INTO response
        FROM public.data_deletion_requests WHERE id=p_deletion_id AND requester_id=p_actor_id;
    IF response IS NULL THEN RAISE EXCEPTION 'Request unavailable' USING ERRCODE='P0002'; END IF;
    RETURN response;
END;
$$;

CREATE FUNCTION public.claim_contract_deletion(p_lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c public.contracts; d public.data_deletion_requests; token uuid; paths jsonb;
BEGIN
    IF p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'Invalid lease' USING ERRCODE='22023';
    END IF;
    SELECT c0.* INTO c FROM public.contracts c0 JOIN public.data_deletion_requests d0 ON d0.resource_id=c0.id
        WHERE ((d0.attempt_count<3 AND d0.status IN ('accepted','failed') AND d0.available_at<=clock_timestamp())
            OR (d0.status='processing' AND d0.lease_expires_at<=clock_timestamp()))
        AND NOT EXISTS (SELECT 1 FROM public.review_jobs j JOIN public.contract_reviews r ON r.id=j.review_id
            WHERE r.contract_id=c0.id AND j.quiescence_until>clock_timestamp())
        ORDER BY d0.created_at,d0.id LIMIT 1 FOR UPDATE OF c0 SKIP LOCKED;
    IF c.id IS NULL THEN RETURN NULL; END IF;
    SELECT * INTO d FROM public.data_deletion_requests WHERE resource_id=c.id AND requester_id=c.owner_id FOR UPDATE;
    IF d.attempt_count>=3 THEN
        UPDATE public.contracts SET deletion_status='deletion_failed' WHERE id=c.id;
        UPDATE public.data_deletion_requests SET status='failed',last_error_code='DELETION_FAILED',
            lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=d.id;
        RETURN NULL;
    END IF;
    token:=gen_random_uuid();
    UPDATE public.contracts SET deletion_status='deleting' WHERE id=c.id;
    UPDATE public.data_deletion_requests SET status='processing',attempt_count=attempt_count+1,
        lease_token=token,lease_expires_at=clock_timestamp()+make_interval(secs=>p_lease_seconds),updated_at=now() WHERE id=d.id;
    SELECT coalesce(jsonb_agg(extracted_text_path),'[]') INTO paths FROM public.contract_extractions WHERE contract_id=c.id;
    RETURN jsonb_build_object('deletion_request_id',d.id,'contract_id',c.id,'owner_id',c.owner_id,
        'lease_token',token,'storage_paths',jsonb_build_array(c.storage_path)||paths);
END;
$$;
CREATE FUNCTION public.finish_contract_deletion(p_deletion_id uuid,p_lease_token uuid,p_success boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE d public.data_deletion_requests; target_contract_id uuid;
BEGIN
    SELECT resource_id INTO target_contract_id FROM public.data_deletion_requests WHERE id=p_deletion_id;
    PERFORM 1 FROM public.contracts WHERE id=target_contract_id AND deletion_status='deleting' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT * INTO d FROM public.data_deletion_requests WHERE id=p_deletion_id FOR UPDATE;
    IF d.status<>'processing' OR d.lease_token IS DISTINCT FROM p_lease_token OR d.lease_expires_at<=clock_timestamp() THEN RETURN false; END IF;
    IF p_success IS NULL THEN RAISE EXCEPTION 'Outcome required' USING ERRCODE='22023'; END IF;
    IF NOT p_success THEN
        UPDATE public.contracts SET deletion_status='deletion_failed' WHERE id=target_contract_id;
        UPDATE public.data_deletion_requests SET status='failed',last_error_code='DELETION_FAILED',
            lease_token=NULL,lease_expires_at=NULL,available_at=clock_timestamp()+interval '30 seconds',updated_at=now() WHERE id=d.id;
        RETURN true;
    END IF;
    DELETE FROM public.contract_extractions e WHERE e.contract_id=d.resource_id;
    DELETE FROM public.review_jobs j WHERE j.review_id IN (
        SELECT r.id FROM public.contract_reviews r WHERE r.contract_id=d.resource_id);
    DELETE FROM public.contract_reviews r WHERE r.contract_id=d.resource_id;
    DELETE FROM public.contracts c WHERE c.id=d.resource_id;
    UPDATE public.data_deletion_requests SET status='completed',completed_at=now(),last_error_code=NULL,
        lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=d.id;
    -- Keep minimal owner/opaque-ID tombstone ledger and idempotency metadata, no file/report/name.
    INSERT INTO public.audit_logs (actor_id,action,resource_type,resource_id)
        VALUES (d.requester_id,'deletion_completed','contract',d.resource_id);
    RETURN true;
END;
$$;

DO $$
DECLARE signature text;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.get_my_contract(uuid,uuid)','public.list_my_contracts(uuid,integer,integer)',
        'public.get_my_review(uuid,uuid)','public.create_contract_review(uuid,uuid,text,text,text,integer)',
        'public.list_my_contract_reviews(uuid,uuid,integer,integer)',
        'public.claim_review_job(uuid,integer)','public.finish_review_job(uuid,uuid,text,text,jsonb)',
        'public.retry_review_job(uuid,uuid,text,integer)','public.request_contract_deletion(uuid,uuid)',
        'public.get_my_deletion_request(uuid,uuid)','public.claim_contract_deletion(integer)',
        'public.finish_contract_deletion(uuid,uuid,boolean)'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC,anon,authenticated,service_role',signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO service_role',signature);
    END LOOP;
END;
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA safenest_private FROM PUBLIC,anon,authenticated,service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
