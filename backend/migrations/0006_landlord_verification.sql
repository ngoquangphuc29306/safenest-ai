-- NEW local prototype, after 0005. No cloud execution or automatic startup migration.
-- Exact file policy/active-state/reopen choices require team review; see MVP_IMPLEMENTATION.
BEGIN;
CREATE TABLE public.landlord_verification_cases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    landlord_id uuid NOT NULL REFERENCES auth.users(id),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','pending','needs_more_info','verified','rejected','cancelled')),
    submission_count integer NOT NULL DEFAULT 0 CHECK (submission_count BETWEEN 0 AND 3),
    reviewed_by uuid REFERENCES auth.users(id), reviewed_at timestamptz, decision_reason text,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id,landlord_id),
    CHECK (status NOT IN ('pending','needs_more_info','verified','rejected') OR submission_count > 0),
    CHECK ((reviewed_by IS NULL) = (reviewed_at IS NULL)),
    CHECK (decision_reason IS NULL OR length(decision_reason) BETWEEN 1 AND 2000)
);
CREATE UNIQUE INDEX landlord_verification_active_idx ON public.landlord_verification_cases(landlord_id)
    WHERE status IN ('draft','pending','needs_more_info','verified');
CREATE INDEX landlord_verification_queue_idx ON public.landlord_verification_cases(status,created_at,id);
CREATE TABLE public.rental_verification_cases (
    LIKE public.landlord_verification_cases INCLUDING DEFAULTS INCLUDING CONSTRAINTS,
    listing_id uuid NOT NULL,
    PRIMARY KEY (id), UNIQUE (id,landlord_id),
    FOREIGN KEY (landlord_id) REFERENCES auth.users(id),
    FOREIGN KEY (reviewed_by) REFERENCES auth.users(id),
    FOREIGN KEY (listing_id,landlord_id) REFERENCES public.listings(id,landlord_id)
);
-- Deliberately omit INCLUDING INDEXES so the landlord active index is not copied.
-- Only one active rental case per LISTING, not one per landlord.
CREATE UNIQUE INDEX rental_verification_active_idx ON public.rental_verification_cases(listing_id)
    WHERE status IN ('draft','pending','needs_more_info','verified');
CREATE INDEX rental_verification_queue_idx ON public.rental_verification_cases(status,created_at,id);

CREATE TABLE public.verification_documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    identity_case_id uuid, rental_case_id uuid,
    uploaded_by uuid NOT NULL REFERENCES auth.users(id),
    submission_number integer NOT NULL CHECK (submission_number BETWEEN 1 AND 3),
    storage_path text NOT NULL UNIQUE,
    original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 240),
    content_type_detected text NOT NULL CHECK (content_type_detected IN ('application/pdf','image/jpeg','image/png')),
    size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 20971520),
    upload_status text NOT NULL DEFAULT 'pending' CHECK (upload_status IN ('pending','ready','cleanup_required')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (identity_case_id,uploaded_by) REFERENCES public.landlord_verification_cases(id,landlord_id),
    FOREIGN KEY (rental_case_id,uploaded_by) REFERENCES public.rental_verification_cases(id,landlord_id),
    CHECK (num_nonnulls(identity_case_id,rental_case_id)=1),
    CHECK (storage_path=uploaded_by::text||'/'||coalesce(identity_case_id,rental_case_id)::text||'/'||id::text||'/source.'||
        CASE content_type_detected WHEN 'application/pdf' THEN 'pdf' WHEN 'image/jpeg' THEN 'jpg' ELSE 'png' END)
);
CREATE INDEX verification_documents_identity_idx ON public.verification_documents(identity_case_id,submission_number);
CREATE INDEX verification_documents_rental_idx ON public.verification_documents(rental_case_id,submission_number);
CREATE INDEX verification_documents_reconcile_idx ON public.verification_documents(created_at) WHERE upload_status<>'ready';
CREATE TABLE public.verification_audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_type text NOT NULL CHECK (case_type IN ('identity','rental')),
    case_id uuid NOT NULL, actor_id uuid NOT NULL REFERENCES auth.users(id),
    action text NOT NULL CHECK (action IN ('created','submitted','verified','rejected','needs_more_info','reopened','document_read')),
    reason text CHECK (reason IS NULL OR length(reason) BETWEEN 1 AND 2000),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX verification_audit_case_idx ON public.verification_audit_logs(case_type,case_id,created_at,id);

CREATE FUNCTION safenest_private.verification_table(p_type text) RETURNS regclass
LANGUAGE plpgsql IMMUTABLE SET search_path='' AS $$
BEGIN
    IF p_type='identity' THEN RETURN 'public.landlord_verification_cases'::regclass; END IF;
    IF p_type='rental' THEN RETURN 'public.rental_verification_cases'::regclass; END IF;
    RAISE EXCEPTION 'Invalid case type' USING ERRCODE='22023';
END;
$$;
CREATE FUNCTION safenest_private.lock_verification_case(
    p_actor_id uuid,p_type text,p_case_id uuid,p_listing_id uuid,p_admin boolean DEFAULT false
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE result jsonb; relation regclass;
BEGIN
    relation:=safenest_private.verification_table(p_type);
    IF p_admin IS NULL THEN RAISE EXCEPTION 'Invalid scope' USING ERRCODE='22023'; END IF;
    PERFORM safenest_private.require_app_role(p_actor_id,CASE WHEN p_admin THEN 'admin' ELSE 'landlord' END::public.app_role);
    EXECUTE format('SELECT to_jsonb(c) FROM %s c WHERE id=$1 FOR UPDATE',relation) INTO result USING p_case_id;
    IF result IS NULL OR (NOT p_admin AND (result->>'landlord_id')::uuid<>p_actor_id)
        OR (p_type='rental' AND NOT p_admin AND (result->>'listing_id')::uuid IS DISTINCT FROM p_listing_id)
        OR (p_type='identity' AND p_listing_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Case unavailable' USING ERRCODE='P0002';
    END IF;
    RETURN result;
END;
$$;
CREATE FUNCTION safenest_private.verification_projection(p_type text,p_case jsonb) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT (p_case-ARRAY['landlord_id','reviewed_by'])||jsonb_build_object('type',p_type,'documents',
        coalesce((SELECT jsonb_agg(jsonb_build_object('file_id',d.id,'original_filename',d.original_filename,
            'detected_content_type',d.content_type_detected,'size_bytes',d.size_bytes,
            'submission_number',d.submission_number,'created_at',d.created_at) ORDER BY d.created_at,d.id)
        FROM public.verification_documents d WHERE d.upload_status='ready' AND
            (CASE WHEN p_type='identity' THEN d.identity_case_id ELSE d.rental_case_id END)=(p_case->>'id')::uuid),'[]'::jsonb));
$$;
CREATE FUNCTION public.verification_case_command(
    p_actor_id uuid,p_type text,p_action text,p_case_id uuid DEFAULT NULL,p_listing_id uuid DEFAULT NULL,
    p_decision text DEFAULT NULL,p_reason text DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c jsonb; relation regclass; new_status text; case_id_value uuid;
BEGIN
    relation:=safenest_private.verification_table(p_type);
    IF p_action='create' THEN
        PERFORM safenest_private.require_app_role(p_actor_id,'landlord');
        IF p_type='rental' THEN
            PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id);
            INSERT INTO public.rental_verification_cases(landlord_id,listing_id) VALUES(p_actor_id,p_listing_id) RETURNING to_jsonb(rental_verification_cases) INTO c;
        ELSE
            IF p_listing_id IS NOT NULL THEN RAISE EXCEPTION 'Identity case has no listing' USING ERRCODE='22023'; END IF;
            INSERT INTO public.landlord_verification_cases(landlord_id) VALUES(p_actor_id) RETURNING to_jsonb(landlord_verification_cases) INTO c;
        END IF;
    ELSE
        c:=safenest_private.lock_verification_case(p_actor_id,p_type,p_case_id,p_listing_id,p_action IN ('decision','reopen','admin_get'));
        IF p_action IN ('get','admin_get') THEN RETURN safenest_private.verification_projection(p_type,c); END IF;
        IF p_action='submit' THEN
            IF c->>'status' NOT IN ('draft','needs_more_info') OR (c->>'submission_count')::integer>=3 THEN
                RAISE EXCEPTION 'Submission unavailable' USING ERRCODE='23514';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM public.verification_documents d WHERE
                (CASE WHEN p_type='identity' THEN d.identity_case_id ELSE d.rental_case_id END)=p_case_id AND d.upload_status='ready'
                AND d.submission_number=(c->>'submission_count')::integer+1)
                OR EXISTS (SELECT 1 FROM public.verification_documents d WHERE
                    (CASE WHEN p_type='identity' THEN d.identity_case_id ELSE d.rental_case_id END)=p_case_id AND d.upload_status='pending') THEN
                RAISE EXCEPTION 'New ready evidence required; no upload may be pending' USING ERRCODE='23514';
            END IF;
            EXECUTE format('UPDATE %s AS c SET status=''pending'',submission_count=submission_count+1,reviewed_by=NULL,reviewed_at=NULL,decision_reason=NULL,updated_at=now() WHERE id=$1 RETURNING to_jsonb(c)',relation)
                INTO c USING p_case_id;
        ELSIF p_action IN ('decision','reopen') THEN
            -- Separate reviewer; a dual-role owner cannot approve their own evidence.
            IF (c->>'landlord_id')::uuid=p_actor_id THEN RAISE EXCEPTION 'Independent reviewer required' USING ERRCODE='42501'; END IF;
            IF p_action='decision' THEN
                IF c->>'status'<>'pending' OR p_decision IS NULL OR p_decision NOT IN ('verified','rejected','needs_more_info') THEN
                    RAISE EXCEPTION 'Pending case and valid decision required' USING ERRCODE='23514';
                END IF;
                new_status:=p_decision;
            ELSE
                IF c->>'status' NOT IN ('verified','rejected') THEN RAISE EXCEPTION 'Final case required' USING ERRCODE='23514'; END IF;
                new_status:='needs_more_info';
            END IF;
            IF (new_status<>'verified' AND nullif(btrim(p_reason),'') IS NULL) OR length(p_reason)>2000 THEN
                RAISE EXCEPTION 'Reason required' USING ERRCODE='22023';
            END IF;
            EXECUTE format('UPDATE %s AS c SET status=$2,reviewed_by=$3,reviewed_at=now(),decision_reason=$4,updated_at=now() WHERE id=$1 RETURNING to_jsonb(c)',relation)
                INTO c USING p_case_id,new_status,p_actor_id,p_reason;
        ELSE RAISE EXCEPTION 'Unknown action' USING ERRCODE='22023'; END IF;
    END IF;
    case_id_value:=(c->>'id')::uuid;
    INSERT INTO public.verification_audit_logs(case_type,case_id,actor_id,action,reason)
        VALUES(p_type,case_id_value,p_actor_id,CASE p_action WHEN 'create' THEN 'created' WHEN 'submit' THEN 'submitted'
            WHEN 'reopen' THEN 'reopened' ELSE p_decision END,p_reason);
    RETURN safenest_private.verification_projection(p_type,c);
END;
$$;
CREATE FUNCTION public.list_verification_cases(p_actor_id uuid,p_type text,p_admin boolean,p_status text,
    p_listing_id uuid,p_limit integer,p_offset integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE relation regclass; result jsonb;
BEGIN
    relation:=safenest_private.verification_table(p_type);
    IF p_admin IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 101 OR p_offset IS NULL OR p_offset NOT BETWEEN 0 AND 10000
        OR (p_status IS NOT NULL AND p_status NOT IN ('draft','pending','needs_more_info','verified','rejected','cancelled')) THEN
        RAISE EXCEPTION 'Invalid filter' USING ERRCODE='22023';
    END IF;
    PERFORM safenest_private.require_app_role(p_actor_id,CASE WHEN p_admin THEN 'admin' ELSE 'landlord' END::public.app_role);
    IF p_type='rental' AND NOT p_admin THEN PERFORM safenest_private.lock_owned_listing(p_actor_id,p_listing_id); END IF;
    EXECUTE format('SELECT coalesce(jsonb_agg(safenest_private.verification_projection($1,to_jsonb(x)) ORDER BY x.created_at DESC,x.id),''[]''::jsonb) FROM
        (SELECT c.* FROM %s c WHERE ($2 OR landlord_id=$3) AND ($4 IS NULL OR status=$4)
        AND ($1<>''rental'' OR $2 OR to_jsonb(c)->>''listing_id''=$5::text) ORDER BY created_at DESC,id LIMIT $6 OFFSET $7) x',relation)
        INTO result USING p_type,p_admin,p_actor_id,p_status,p_listing_id,p_limit,p_offset;
    RETURN result;
END;
$$;
CREATE FUNCTION safenest_private.verification_file_projection(p_row public.verification_documents) RETURNS jsonb
LANGUAGE sql IMMUTABLE SET search_path='' AS $$
    SELECT jsonb_build_object('file_id',p_row.id,'owner_id',p_row.uploaded_by,
        'resource_id',coalesce(p_row.identity_case_id,p_row.rental_case_id),
        'original_filename',p_row.original_filename,'detected_content_type',p_row.content_type_detected,
        'size_bytes',p_row.size_bytes,'upload_status',p_row.upload_status,'storage_path',p_row.storage_path,'created_at',p_row.created_at);
$$;
CREATE FUNCTION public.prepare_verification_document(p_actor_id uuid,p_type text,p_case_id uuid,p_listing_id uuid,
    p_file_id uuid,p_original_filename text,p_content_type text,p_size_bytes bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c jsonb; d public.verification_documents; extension text;
BEGIN
    c:=safenest_private.lock_verification_case(p_actor_id,p_type,p_case_id,p_listing_id);
    IF c->>'status' NOT IN ('draft','needs_more_info') OR (c->>'submission_count')::integer>=3 THEN
        RAISE EXCEPTION 'Case not editable' USING ERRCODE='23514';
    END IF;
    IF (SELECT count(*) FROM public.verification_documents WHERE
        (CASE WHEN p_type='identity' THEN identity_case_id ELSE rental_case_id END)=p_case_id)>=30 THEN
        RAISE EXCEPTION 'Case file capacity reached' USING ERRCODE='23514';
    END IF;
    extension:=CASE p_content_type WHEN 'application/pdf' THEN 'pdf' WHEN 'image/jpeg' THEN 'jpg' WHEN 'image/png' THEN 'png' END;
    INSERT INTO public.verification_documents(id,identity_case_id,rental_case_id,uploaded_by,submission_number,
        storage_path,original_filename,content_type_detected,size_bytes)
    VALUES(p_file_id,CASE WHEN p_type='identity' THEN p_case_id END,CASE WHEN p_type='rental' THEN p_case_id END,p_actor_id,
        (c->>'submission_count')::integer+1,p_actor_id::text||'/'||p_case_id::text||'/'||p_file_id::text||'/source.'||extension,
        p_original_filename,p_content_type,p_size_bytes) RETURNING * INTO d;
    RETURN safenest_private.verification_file_projection(d);
END;
$$;
CREATE FUNCTION public.transition_verification_document(p_actor_id uuid,p_type text,p_case_id uuid,p_listing_id uuid,
    p_file_id uuid,p_status text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c jsonb; d public.verification_documents;
BEGIN
    c:=safenest_private.lock_verification_case(p_actor_id,p_type,p_case_id,p_listing_id);
    SELECT * INTO d FROM public.verification_documents WHERE id=p_file_id AND uploaded_by=p_actor_id
        AND (CASE WHEN p_type='identity' THEN identity_case_id ELSE rental_case_id END)=p_case_id FOR UPDATE;
    IF d.id IS NULL THEN RAISE EXCEPTION 'Document unavailable' USING ERRCODE='P0002'; END IF;
    IF p_status='ready' THEN
        IF d.upload_status<>'pending' OR c->>'status' NOT IN ('draft','needs_more_info')
            OR d.submission_number<>(c->>'submission_count')::integer+1 THEN
            RAISE EXCEPTION 'Upload cannot finalize' USING ERRCODE='23514';
        END IF;
    ELSIF p_status IN ('cleanup_required','discard') THEN
        IF c->>'status' NOT IN ('draft','needs_more_info') OR d.submission_number<>(c->>'submission_count')::integer+1
            OR (p_status='discard' AND d.upload_status<>'cleanup_required') THEN
            RAISE EXCEPTION 'Submitted evidence cannot be discarded' USING ERRCODE='23514';
        END IF;
    ELSE RAISE EXCEPTION 'Invalid transition' USING ERRCODE='22023'; END IF;
    IF p_status='discard' THEN DELETE FROM public.verification_documents WHERE id=p_file_id; RETURN NULL; END IF;
    UPDATE public.verification_documents SET upload_status=p_status WHERE id=p_file_id RETURNING * INTO d;
    RETURN safenest_private.verification_file_projection(d);
END;
$$;
CREATE FUNCTION public.get_verification_document(p_actor_id uuid,p_type text,p_case_id uuid,p_listing_id uuid,
    p_file_id uuid,p_admin boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE d public.verification_documents;
BEGIN
    PERFORM safenest_private.lock_verification_case(p_actor_id,p_type,p_case_id,p_listing_id,p_admin);
    SELECT * INTO d FROM public.verification_documents WHERE id=p_file_id AND upload_status='ready'
        AND (CASE WHEN p_type='identity' THEN identity_case_id ELSE rental_case_id END)=p_case_id;
    IF d.id IS NULL THEN RAISE EXCEPTION 'Document unavailable' USING ERRCODE='P0002'; END IF;
    IF p_admin THEN INSERT INTO public.verification_audit_logs(case_type,case_id,actor_id,action)
        VALUES(p_type,p_case_id,p_actor_id,'document_read'); END IF;
    RETURN safenest_private.verification_file_projection(d);
END;
$$;
CREATE FUNCTION public.get_public_verification(p_listing_id uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE result jsonb;
BEGIN
    SELECT jsonb_build_object('listing_id',l.id,'identity_verified',EXISTS(
        SELECT 1 FROM public.landlord_verification_cases c WHERE c.landlord_id=l.landlord_id AND c.status='verified'),
        'rental_documents_verified',EXISTS(SELECT 1 FROM public.rental_verification_cases c
            WHERE c.listing_id=l.id AND c.status='verified')) INTO result
    FROM public.public_room_versions p JOIN public.listings l ON l.id=p.listing_id WHERE l.id=p_listing_id;
    IF result IS NULL THEN RAISE EXCEPTION 'Listing unavailable' USING ERRCODE='P0002'; END IF;
    RETURN result;
END;
$$;
DO $$
DECLARE relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY['landlord_verification_cases','rental_verification_cases','verification_documents','verification_audit_logs'] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',relation);
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC,anon,authenticated,service_role',relation);
    END LOOP;
END;
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA safenest_private FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.verification_case_command(uuid,text,text,uuid,uuid,text,text),
    public.list_verification_cases(uuid,text,boolean,text,uuid,integer,integer),
    public.prepare_verification_document(uuid,text,uuid,uuid,uuid,text,text,bigint),
    public.transition_verification_document(uuid,text,uuid,uuid,uuid,text),
    public.get_verification_document(uuid,text,uuid,uuid,uuid,boolean),public.get_public_verification(uuid)
    FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.verification_case_command(uuid,text,text,uuid,uuid,text,text),
    public.list_verification_cases(uuid,text,boolean,text,uuid,integer,integer),
    public.prepare_verification_document(uuid,text,uuid,uuid,uuid,text,text,bigint),
    public.transition_verification_document(uuid,text,uuid,uuid,uuid,text),
    public.get_verification_document(uuid,text,uuid,uuid,uuid,boolean),public.get_public_verification(uuid) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
