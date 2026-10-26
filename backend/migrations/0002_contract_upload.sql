-- Apply AFTER 0001, as database owner. Prepared only; never run by application startup.
-- Sources: DATABASE.md section 5, API_CONTRACT.md POST /contracts.
-- upload_status/updated_at are a proposed implementation extension for reconciliation.
BEGIN;

CREATE TABLE public.contracts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES auth.users(id),
    storage_path text NOT NULL UNIQUE,
    original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 240),
    detected_content_type text NOT NULL CHECK
        (detected_content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 20971520),
    deletion_status text NOT NULL DEFAULT 'active' CHECK (deletion_status IN
        ('active', 'deletion_requested', 'deleting', 'deleted', 'deletion_failed')),
    deletion_requested_at timestamptz,
    deleted_at timestamptz,
    upload_status text NOT NULL DEFAULT 'pending' CHECK
        (upload_status IN ('pending', 'ready', 'cleanup_required')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (storage_path = owner_id::text || '/' || id::text || '/source.' ||
        CASE detected_content_type WHEN 'application/pdf' THEN 'pdf'
            WHEN 'image/jpeg' THEN 'jpg' WHEN 'image/png' THEN 'png' END)
);

CREATE INDEX contracts_owner_created_idx ON public.contracts (owner_id, created_at DESC);
CREATE INDEX contracts_upload_reconciliation_idx ON public.contracts (upload_status, updated_at)
    WHERE upload_status <> 'ready';

CREATE FUNCTION safenest_private.guard_contract_upload() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.upload_status <> 'cleanup_required' THEN
            RAISE EXCEPTION 'Only failed uploads may be discarded' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.upload_status <> 'pending' OR NEW.deletion_status <> 'active' THEN
            RAISE EXCEPTION 'New uploads must be pending and active' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF (to_jsonb(NEW) - ARRAY['upload_status', 'updated_at']) IS DISTINCT FROM
           (to_jsonb(OLD) - ARRAY['upload_status', 'updated_at']) THEN
            RAISE EXCEPTION 'Upload metadata is immutable' USING ERRCODE = '23514';
        END IF;
        IF NEW.upload_status IS DISTINCT FROM OLD.upload_status AND NOT (
            (OLD.upload_status = 'pending' AND NEW.upload_status IN ('ready', 'cleanup_required'))
            OR (OLD.upload_status = 'ready' AND NEW.upload_status = 'cleanup_required')
        ) THEN
            RAISE EXCEPTION 'Invalid upload transition' USING ERRCODE = '23514';
        END IF;
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;
CREATE TRIGGER contracts_upload_guard BEFORE INSERT OR UPDATE OR DELETE ON public.contracts
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_contract_upload();

ALTER TABLE public.contracts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.contracts FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.contracts TO service_role;
GRANT INSERT (id, owner_id, storage_path, original_filename, detected_content_type, size_bytes),
    UPDATE (upload_status), DELETE ON public.contracts TO service_role;
REVOKE ALL ON FUNCTION safenest_private.guard_contract_upload()
    FROM PUBLIC, anon, authenticated, service_role;
-- No direct client access/policies; backend must scope every privileged operation to verified owner.
-- Future read/review/delete APIs must require upload_status=ready AND the proper deletion state.
-- Normal user-requested deletion lifecycle is not implemented by this upload-only migration.

NOTIFY pgrst, 'reload schema';
COMMIT;
