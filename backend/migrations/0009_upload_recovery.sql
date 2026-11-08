-- LOCAL PROTOTYPE, after 0008. No startup execution or cloud deployment.
-- Offline maintenance ONLY: stop upload writers/workers and drain in-flight Storage requests.
-- Unknown cleanup_required records (including retained 409 conflicts) are NEVER adopted.
BEGIN;
CREATE TABLE public.upload_recovery_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('contract','verification','media')),
    file_id uuid NOT NULL,
    status text NOT NULL CHECK (status IN ('running','retry_wait','completed','failed')),
    attempt_count integer NOT NULL CHECK (attempt_count BETWEEN 1 AND 3),
    lease_token uuid, lease_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kind,file_id),
    CHECK ((status='running') = (lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)),
    CHECK (status='running' OR (lease_token IS NULL AND lease_expires_at IS NULL))
);
CREATE INDEX upload_recovery_retry_idx ON public.upload_recovery_jobs(status,updated_at,id)
    WHERE status IN ('running','retry_wait');
ALTER TABLE public.upload_recovery_jobs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.upload_recovery_jobs FROM PUBLIC,anon,authenticated,service_role;

-- Lock parent before child, as do the normal upload RPCs. Never promote a partial upload.
-- Returns private metadata to the service-only caller, never to an HTTP endpoint.
CREATE FUNCTION safenest_private.lock_recoverable_upload(p_kind text,p_file_id uuid) RETURNS jsonb
LANGUAGE plpgsql SET search_path='' AS $$
DECLARE c public.contracts; m public.listing_media; d public.verification_documents;
    case_row jsonb; result jsonb; source_created timestamptz; state text;
BEGIN
    IF p_kind='contract' THEN
        SELECT * INTO c FROM public.contracts WHERE id=p_file_id FOR UPDATE;
        IF c.id IS NULL OR c.deletion_status<>'active'
            OR EXISTS(SELECT 1 FROM public.contract_extractions WHERE contract_id=c.id)
            OR EXISTS(SELECT 1 FROM public.contract_reviews WHERE contract_id=c.id)
            OR EXISTS(SELECT 1 FROM public.data_deletion_requests WHERE resource_type='contract' AND resource_id=c.id) THEN
            RETURN NULL;
        END IF;
        source_created:=c.created_at; state:=c.upload_status;
        result:=jsonb_build_object('owner_id',c.owner_id,'resource_id',c.id,
            'content_type',c.detected_content_type,'storage_path',c.storage_path,'size_bytes',c.size_bytes);
    ELSIF p_kind='media' THEN
        SELECT * INTO m FROM public.listing_media WHERE id=p_file_id;
        IF m.id IS NULL THEN RETURN NULL; END IF;
        PERFORM 1 FROM public.listings WHERE id=m.listing_id FOR UPDATE;
        SELECT * INTO m FROM public.listing_media WHERE id=p_file_id FOR UPDATE;
        IF m.id IS NULL OR EXISTS(SELECT 1 FROM public.listing_images WHERE storage_path=m.storage_path) THEN RETURN NULL; END IF;
        source_created:=m.created_at; state:=m.upload_status;
        result:=jsonb_build_object('owner_id',m.owner_id,'resource_id',m.listing_id,
            'content_type',m.content_type,'storage_path',m.storage_path,'size_bytes',m.size_bytes);
    ELSIF p_kind='verification' THEN
        SELECT * INTO d FROM public.verification_documents WHERE id=p_file_id;
        IF d.id IS NULL THEN RETURN NULL; END IF;
        IF d.identity_case_id IS NOT NULL THEN
            SELECT to_jsonb(v) INTO case_row FROM public.landlord_verification_cases v WHERE id=d.identity_case_id FOR UPDATE;
        ELSE
            SELECT to_jsonb(v) INTO case_row FROM public.rental_verification_cases v WHERE id=d.rental_case_id FOR UPDATE;
        END IF;
        SELECT * INTO d FROM public.verification_documents WHERE id=p_file_id FOR UPDATE;
        IF d.id IS NULL OR case_row IS NULL OR case_row->>'status' NOT IN ('draft','needs_more_info')
            OR d.submission_number<>(case_row->>'submission_count')::integer+1 THEN RETURN NULL; END IF;
        source_created:=d.created_at; state:=d.upload_status;
        result:=jsonb_build_object('owner_id',d.uploaded_by,'resource_id',coalesce(d.identity_case_id,d.rental_case_id),
            'content_type',d.content_type_detected,'storage_path',d.storage_path,'size_bytes',d.size_bytes);
    ELSE RAISE EXCEPTION 'Invalid recovery kind' USING ERRCODE='22023'; END IF;
    IF state NOT IN ('pending','cleanup_required') OR source_created>clock_timestamp()-interval '2 hours' THEN RETURN NULL; END IF;
    RETURN result||jsonb_build_object('kind',p_kind,'file_id',p_file_id,'upload_status',state);
END;
$$;

CREATE FUNCTION public.list_upload_recovery_candidates(p_limit integer DEFAULT 20) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE result jsonb;
BEGIN
    IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100 THEN RAISE EXCEPTION 'Invalid recovery limit' USING ERRCODE='22023'; END IF;
    -- Include blocked candidates in the preview: claim rechecks eligibility under row locks.
    SELECT coalesce(jsonb_agg(to_jsonb(q)),'[]'::jsonb) INTO result FROM (
        SELECT u.kind,u.file_id FROM (
            SELECT 'contract'::text AS kind,id AS file_id,created_at FROM public.contracts WHERE upload_status='pending'
            UNION ALL SELECT 'media',id,created_at FROM public.listing_media WHERE upload_status='pending'
            UNION ALL SELECT 'verification',id,created_at FROM public.verification_documents WHERE upload_status='pending'
        ) u WHERE u.created_at<=now()-interval '2 hours'
            AND NOT EXISTS(SELECT 1 FROM public.upload_recovery_jobs j WHERE j.kind=u.kind AND j.file_id=u.file_id)
        UNION ALL
        SELECT kind,file_id FROM public.upload_recovery_jobs
            WHERE status='retry_wait' OR (status='running' AND lease_expires_at<=now())
        ORDER BY kind,file_id LIMIT p_limit
    ) q;
    RETURN result;
END;
$$;

CREATE FUNCTION public.claim_upload_recovery(p_kind text,p_file_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE metadata jsonb; j public.upload_recovery_jobs; token uuid;
BEGIN
    metadata:=safenest_private.lock_recoverable_upload(p_kind,p_file_id);
    IF metadata IS NULL THEN RETURN NULL; END IF;
    SELECT * INTO j FROM public.upload_recovery_jobs WHERE kind=p_kind AND file_id=p_file_id FOR UPDATE;
    IF j.id IS NULL THEN
        -- No proof we own an old cleanup_required object's lifecycle. Preserve it for manual review.
        IF metadata->>'upload_status'<>'pending' THEN RETURN NULL; END IF;
        token:=gen_random_uuid();
        INSERT INTO public.upload_recovery_jobs(kind,file_id,status,attempt_count,lease_token,lease_expires_at)
            VALUES(p_kind,p_file_id,'running',1,token,clock_timestamp()+interval '180 seconds') RETURNING * INTO j;
        IF p_kind='contract' THEN UPDATE public.contracts SET upload_status='cleanup_required' WHERE id=p_file_id;
        ELSIF p_kind='media' THEN UPDATE public.listing_media SET upload_status='cleanup_required' WHERE id=p_file_id;
        ELSE UPDATE public.verification_documents SET upload_status='cleanup_required' WHERE id=p_file_id; END IF;
    ELSE
        IF j.status IN ('completed','failed') OR (j.status='running' AND j.lease_expires_at>clock_timestamp()) THEN RETURN NULL; END IF;
        IF j.attempt_count>=3 THEN
            UPDATE public.upload_recovery_jobs SET status='failed',lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=j.id;
            RETURN NULL;
        END IF;
        token:=gen_random_uuid();
        UPDATE public.upload_recovery_jobs SET status='running',attempt_count=attempt_count+1,lease_token=token,
            lease_expires_at=clock_timestamp()+interval '180 seconds',updated_at=now() WHERE id=j.id RETURNING * INTO j;
    END IF;
    RETURN (metadata-'upload_status')||jsonb_build_object('job_id',j.id,'lease_token',token);
END;
$$;

CREATE FUNCTION public.finish_upload_recovery(p_kind text,p_file_id uuid,p_lease_token uuid,p_success boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE metadata jsonb; j public.upload_recovery_jobs;
BEGIN
    metadata:=safenest_private.lock_recoverable_upload(p_kind,p_file_id);
    IF metadata IS NULL OR metadata->>'upload_status'<>'cleanup_required' THEN RETURN false; END IF;
    SELECT * INTO j FROM public.upload_recovery_jobs WHERE kind=p_kind AND file_id=p_file_id FOR UPDATE;
    IF j.id IS NULL OR j.status<>'running' OR j.lease_token IS DISTINCT FROM p_lease_token
        OR j.lease_expires_at<=clock_timestamp() OR p_success IS NULL THEN RETURN false; END IF;
    IF p_success THEN
        -- Storage removal has been acknowledged first. No cascade through user content.
        IF p_kind='contract' THEN DELETE FROM public.contracts WHERE id=p_file_id;
        ELSIF p_kind='media' THEN DELETE FROM public.listing_media WHERE id=p_file_id;
        ELSE DELETE FROM public.verification_documents WHERE id=p_file_id; END IF;
    END IF;
    UPDATE public.upload_recovery_jobs SET status=CASE WHEN p_success THEN 'completed'
        WHEN attempt_count>=3 THEN 'failed' ELSE 'retry_wait' END,
        lease_token=NULL,lease_expires_at=NULL,updated_at=now() WHERE id=j.id;
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION safenest_private.lock_recoverable_upload(text,uuid) FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.list_upload_recovery_candidates(integer),public.claim_upload_recovery(text,uuid),
    public.finish_upload_recovery(text,uuid,uuid,boolean) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_upload_recovery_candidates(integer),public.claim_upload_recovery(text,uuid),
    public.finish_upload_recovery(text,uuid,uuid,boolean) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
