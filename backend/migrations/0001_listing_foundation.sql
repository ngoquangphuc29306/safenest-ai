-- Sources: DATABASE.md sections 1, 2, 4, 8, 9; DECISION_LOG.md D-01/02/06/09.
-- Run once as database owner on Supabase, after reviewing migrations/README.md.
-- No Storage changes, seeds, user creation, or implicit reconciliation of existing tables.
BEGIN;

CREATE SCHEMA safenest_private;
REVOKE ALL ON SCHEMA safenest_private FROM PUBLIC, anon, authenticated, service_role;

CREATE TYPE public.app_role AS ENUM ('tenant', 'landlord', 'admin');
CREATE TYPE public.landlord_visibility AS ENUM ('visible', 'hidden');
CREATE TYPE public.listing_version_status AS ENUM
    ('draft', 'pending_review', 'approved', 'rejected', 'withdrawn');
CREATE TYPE public.cost_disclosure_status AS ENUM ('specified', 'unknown', 'not_applicable');

CREATE TABLE public.profiles (
    user_id uuid PRIMARY KEY REFERENCES auth.users(id),
    full_name text,
    phone text,
    phone_sharing_consent_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.user_roles (
    user_id uuid NOT NULL REFERENCES auth.users(id),
    role public.app_role NOT NULL,
    granted_by uuid REFERENCES auth.users(id),
    granted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, role)
);

CREATE TABLE public.listings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    landlord_id uuid NOT NULL REFERENCES auth.users(id),
    landlord_visibility public.landlord_visibility NOT NULL DEFAULT 'hidden',
    current_public_version_id uuid,
    admin_hidden_at timestamptz,
    admin_hidden_by uuid REFERENCES auth.users(id),
    admin_hide_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT listing_admin_block_complete CHECK (
        (admin_hidden_at IS NULL AND admin_hidden_by IS NULL AND admin_hide_reason IS NULL)
        OR (admin_hidden_at IS NOT NULL AND admin_hidden_by IS NOT NULL
            AND admin_hide_reason IS NOT NULL AND btrim(admin_hide_reason) <> '')
    )
);

CREATE TABLE public.listing_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id uuid NOT NULL REFERENCES public.listings(id),
    version_number integer NOT NULL CHECK (version_number > 0),
    status public.listing_version_status NOT NULL DEFAULT 'draft',
    title text NOT NULL CHECK (btrim(title) <> ''),
    description text NOT NULL DEFAULT '',
    address_line text NOT NULL CHECK (btrim(address_line) <> ''),
    province text NOT NULL CHECK (btrim(province) <> ''),
    district text,
    ward text,
    latitude numeric(9,6) CHECK (latitude BETWEEN -90 AND 90),
    longitude numeric(10,6) CHECK (longitude BETWEEN -180 AND 180),
    rent_vnd bigint NOT NULL CHECK (rent_vnd >= 0),
    deposit_vnd bigint CHECK (deposit_vnd >= 0),
    area_m2 numeric(10,2) NOT NULL CHECK (area_m2 > 0),
    availability text NOT NULL CHECK (btrim(availability) <> ''),
    available_from date,
    amenities text[] NOT NULL DEFAULT '{}',
    submitted_at timestamptz,
    reviewed_at timestamptz,
    reviewed_by uuid REFERENCES auth.users(id),
    rejection_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (listing_id, version_number),
    UNIQUE (id, listing_id),
    CHECK ((latitude IS NULL) = (longitude IS NULL)),
    CHECK (status <> 'pending_review' OR submitted_at IS NOT NULL),
    CHECK (status NOT IN ('approved', 'rejected') OR
        (submitted_at IS NOT NULL AND reviewed_at IS NOT NULL AND reviewed_by IS NOT NULL)),
    CHECK (status <> 'rejected' OR
        (rejection_reason IS NOT NULL AND btrim(rejection_reason) <> ''))
);

ALTER TABLE public.listings ADD CONSTRAINT listing_public_version_same_listing
    FOREIGN KEY (current_public_version_id, id)
    REFERENCES public.listing_versions(id, listing_id);

CREATE TABLE public.listing_images (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES public.listing_versions(id),
    storage_path text NOT NULL CHECK (btrim(storage_path) <> ''),
    display_order integer NOT NULL CHECK (display_order >= 0),
    alt_text text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (listing_version_id, display_order)
);

CREATE TABLE public.listing_costs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES public.listing_versions(id),
    cost_type text NOT NULL CHECK (btrim(cost_type) <> ''),
    disclosure_status public.cost_disclosure_status NOT NULL,
    amount_vnd bigint,
    billing_period text,
    notes text,
    UNIQUE (listing_version_id, cost_type),
    CONSTRAINT listing_cost_disclosure_amount CHECK (
        (disclosure_status = 'specified' AND amount_vnd IS NOT NULL AND amount_vnd >= 0)
        OR (disclosure_status IN ('unknown', 'not_applicable') AND amount_vnd IS NULL)
    )
);

CREATE TABLE public.listing_moderation_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id uuid NOT NULL REFERENCES public.listings(id),
    listing_version_id uuid,
    actor_id uuid NOT NULL REFERENCES auth.users(id),
    action text NOT NULL CHECK (action IN
        ('submitted', 'approved', 'rejected', 'withdrawn', 'emergency_hidden', 'emergency_unhidden')),
    reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (listing_version_id, listing_id)
        REFERENCES public.listing_versions(id, listing_id)
);

CREATE INDEX listings_landlord_created_idx ON public.listings (landlord_id, created_at DESC);
CREATE INDEX listings_public_idx ON public.listings (current_public_version_id, created_at DESC)
    WHERE landlord_visibility = 'visible' AND admin_hidden_at IS NULL
        AND current_public_version_id IS NOT NULL;
CREATE INDEX listing_versions_status_idx ON public.listing_versions (status, submitted_at);
CREATE INDEX listing_versions_location_rent_idx
    ON public.listing_versions (province, district, ward, rent_vnd) WHERE status = 'approved';
CREATE INDEX listing_versions_rent_idx ON public.listing_versions (rent_vnd) WHERE status = 'approved';
CREATE INDEX listing_versions_area_idx ON public.listing_versions (area_m2) WHERE status = 'approved';
CREATE INDEX listing_versions_deposit_idx ON public.listing_versions (deposit_vnd) WHERE status = 'approved';
CREATE INDEX listing_versions_availability_idx ON public.listing_versions (availability, available_from)
    WHERE status = 'approved';
CREATE INDEX listing_versions_amenities_idx ON public.listing_versions USING gin (amenities);
CREATE INDEX listing_moderation_logs_listing_idx ON public.listing_moderation_logs (listing_id, created_at DESC);
-- UNIQUE constraints above already index version numbers, image ordering and version costs.

CREATE FUNCTION safenest_private.touch_updated_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;
CREATE TRIGGER profiles_updated_at BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION safenest_private.touch_updated_at();
CREATE TRIGGER listings_updated_at BEFORE UPDATE ON public.listings
    FOR EACH ROW EXECUTE FUNCTION safenest_private.touch_updated_at();

-- Content cannot change after submission, including images and costs.
CREATE FUNCTION safenest_private.guard_version() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' OR NEW.submitted_at IS NOT NULL
            OR NEW.reviewed_at IS NOT NULL OR NEW.reviewed_by IS NOT NULL THEN
            RAISE EXCEPTION 'New versions must be drafts' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id OR NEW.listing_id IS DISTINCT FROM OLD.listing_id
        OR NEW.version_number IS DISTINCT FROM OLD.version_number
        OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Version identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF OLD.status <> 'draft' AND
        (to_jsonb(NEW) - ARRAY['status', 'reviewed_at', 'reviewed_by', 'rejection_reason'])
        IS DISTINCT FROM
        (to_jsonb(OLD) - ARRAY['status', 'reviewed_at', 'reviewed_by', 'rejection_reason']) THEN
        RAISE EXCEPTION 'Submitted snapshot is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
        (OLD.status = 'draft' AND NEW.status = 'pending_review')
        OR (OLD.status = 'pending_review' AND NEW.status IN ('approved', 'rejected', 'withdrawn'))
        OR (OLD.status = 'approved' AND NEW.status = 'withdrawn')
    ) THEN
        RAISE EXCEPTION 'Invalid version transition' USING ERRCODE = '23514';
    END IF;
    IF OLD.status = 'approved' AND NEW.status <> 'approved' AND EXISTS (
        SELECT 1 FROM public.listings WHERE current_public_version_id = OLD.id
    ) THEN
        RAISE EXCEPTION 'Unpublish before withdrawing' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER listing_versions_guard BEFORE INSERT OR UPDATE ON public.listing_versions
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_version();

CREATE FUNCTION safenest_private.guard_snapshot_child() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    version_id uuid;
    version_status public.listing_version_status;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.listing_version_id IS DISTINCT FROM OLD.listing_version_id THEN
        RAISE EXCEPTION 'Cannot move snapshot children' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN version_id := OLD.listing_version_id;
    ELSE version_id := NEW.listing_version_id; END IF;
    -- Lock serializes child edits against submit/moderation updates.
    SELECT status INTO version_status FROM public.listing_versions WHERE id = version_id FOR UPDATE;
    IF version_status IS DISTINCT FROM 'draft'::public.listing_version_status THEN
        RAISE EXCEPTION 'Snapshot children require a draft' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER listing_images_guard BEFORE INSERT OR UPDATE OR DELETE ON public.listing_images
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_snapshot_child();
CREATE TRIGGER listing_costs_guard BEFORE INSERT OR UPDATE OR DELETE ON public.listing_costs
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_snapshot_child();

CREATE FUNCTION safenest_private.guard_public_pointer() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF NEW.current_public_version_id IS NOT NULL THEN
        PERFORM 1 FROM public.listing_versions
            WHERE id = NEW.current_public_version_id AND listing_id = NEW.id AND status = 'approved'
            FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Public version must be approved and belong to listing' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER listings_public_pointer_guard BEFORE INSERT OR UPDATE ON public.listings
    FOR EACH ROW EXECUTE FUNCTION safenest_private.guard_public_pointer();

-- RLS default-deny: application clients go through FastAPI, never the base tables.
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.listings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.listing_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.listing_images ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.listing_costs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.listing_moderation_logs ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.profiles, public.user_roles, public.listings,
    public.listing_versions, public.listing_images, public.listing_costs,
    public.listing_moderation_logs FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON TABLE public.profiles, public.user_roles, public.listings,
    public.listing_versions, public.listing_images, public.listing_costs,
    public.listing_moderation_logs TO service_role;
GRANT INSERT (user_id, full_name, phone, phone_sharing_consent_at),
    UPDATE (full_name, phone, phone_sharing_consent_at) ON public.profiles TO service_role;
GRANT INSERT (landlord_id), UPDATE (landlord_visibility) ON public.listings TO service_role;
GRANT INSERT (listing_id, version_number, title, description, address_line, province, district,
    ward, latitude, longitude, rent_vnd, deposit_vnd, area_m2, availability, available_from, amenities),
    UPDATE (title, description, address_line, province, district, ward, latitude, longitude,
        rent_vnd, deposit_vnd, area_m2, availability, available_from, amenities)
    ON public.listing_versions TO service_role;
GRANT INSERT, UPDATE, DELETE ON public.listing_images, public.listing_costs TO service_role;
-- No service_role writes to user_roles or logs; no direct publication/admin-block writes.
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA safenest_private FROM PUBLIC, anon, authenticated, service_role;

-- Backend-only RPCs: p_actor_id MUST come from a verified JWT, never the request body.
-- service_role bypasses RLS; these RPCs validate stored roles/ownership as extra protection.
CREATE FUNCTION public.submit_listing_version(p_version_id uuid, p_actor_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE v public.listing_versions; l public.listings;
BEGIN
    SELECT * INTO v FROM public.listing_versions WHERE id = p_version_id;
    SELECT * INTO l FROM public.listings WHERE id = v.listing_id FOR UPDATE;
    IF l.landlord_id IS DISTINCT FROM p_actor_id OR NOT EXISTS (
        SELECT 1 FROM public.user_roles WHERE user_id = p_actor_id AND role = 'landlord'
    ) THEN RAISE EXCEPTION 'Not authorized' USING ERRCODE = '42501'; END IF;
    UPDATE public.listing_versions SET status = 'pending_review', submitted_at = now()
        WHERE id = p_version_id AND status = 'draft';
    IF NOT FOUND THEN RAISE EXCEPTION 'Draft required' USING ERRCODE = '23514'; END IF;
    INSERT INTO public.listing_moderation_logs (listing_id, listing_version_id, actor_id, action)
        VALUES (l.id, p_version_id, p_actor_id, 'submitted');
END;
$$;

CREATE FUNCTION public.moderate_listing_version(
    p_version_id uuid, p_actor_id uuid, p_decision text, p_reason text DEFAULT NULL
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE v public.listing_versions; parent_id uuid;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.user_roles WHERE user_id = p_actor_id AND role = 'admin') THEN
        RAISE EXCEPTION 'Admin required' USING ERRCODE = '42501';
    END IF;
    IF p_decision IS NULL OR p_decision NOT IN ('approved', 'rejected')
        OR (p_decision = 'rejected' AND nullif(btrim(p_reason), '') IS NULL) THEN
        RAISE EXCEPTION 'Invalid moderation decision or reason' USING ERRCODE = '23514';
    END IF;
    SELECT listing_id INTO parent_id FROM public.listing_versions WHERE id = p_version_id;
    PERFORM 1 FROM public.listings WHERE id = parent_id FOR UPDATE;
    SELECT * INTO v FROM public.listing_versions WHERE id = p_version_id FOR UPDATE;
    IF v.id IS NULL OR v.status <> 'pending_review' THEN
        RAISE EXCEPTION 'Pending version required' USING ERRCODE = '23514';
    END IF;
    UPDATE public.listing_versions SET status = p_decision::public.listing_version_status,
        reviewed_at = now(), reviewed_by = p_actor_id,
        rejection_reason = CASE WHEN p_decision = 'rejected' THEN p_reason END
        WHERE id = p_version_id;
    IF p_decision = 'approved' THEN
        UPDATE public.listings SET current_public_version_id = p_version_id WHERE id = v.listing_id;
    END IF;
    INSERT INTO public.listing_moderation_logs (listing_id, listing_version_id, actor_id, action, reason)
        VALUES (v.listing_id, p_version_id, p_actor_id, p_decision, p_reason);
END;
$$;

CREATE FUNCTION public.set_listing_admin_block(
    p_listing_id uuid, p_actor_id uuid, p_hidden boolean, p_reason text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.user_roles WHERE user_id = p_actor_id AND role = 'admin') THEN
        RAISE EXCEPTION 'Admin required' USING ERRCODE = '42501';
    END IF;
    IF p_hidden IS NULL OR nullif(btrim(p_reason), '') IS NULL THEN
        RAISE EXCEPTION 'Block decision and reason required' USING ERRCODE = '23514';
    END IF;
    UPDATE public.listings SET
        admin_hidden_at = CASE WHEN p_hidden THEN now() END,
        admin_hidden_by = CASE WHEN p_hidden THEN p_actor_id END,
        admin_hide_reason = CASE WHEN p_hidden THEN p_reason END
        WHERE id = p_listing_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Listing unavailable' USING ERRCODE = '23514'; END IF;
    INSERT INTO public.listing_moderation_logs (listing_id, actor_id, action, reason)
        VALUES (p_listing_id, p_actor_id,
            CASE WHEN p_hidden THEN 'emergency_hidden' ELSE 'emergency_unhidden' END, p_reason);
END;
$$;

CREATE FUNCTION public.withdraw_listing_version(p_version_id uuid, p_actor_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE v public.listing_versions; l public.listings;
BEGIN
    SELECT * INTO v FROM public.listing_versions WHERE id = p_version_id;
    SELECT * INTO l FROM public.listings WHERE id = v.listing_id FOR UPDATE;
    IF l.landlord_id IS DISTINCT FROM p_actor_id OR NOT EXISTS (
        SELECT 1 FROM public.user_roles WHERE user_id = p_actor_id AND role = 'landlord'
    ) THEN RAISE EXCEPTION 'Not authorized' USING ERRCODE = '42501'; END IF;
    -- Explicit removal and transition are atomic; old approved snapshots remain immutable.
    UPDATE public.listings SET current_public_version_id = NULL
        WHERE id = l.id AND current_public_version_id = p_version_id;
    UPDATE public.listing_versions SET status = 'withdrawn'
        WHERE id = p_version_id AND status IN ('pending_review', 'approved');
    IF NOT FOUND THEN RAISE EXCEPTION 'Invalid withdrawal state' USING ERRCODE = '23514'; END IF;
    INSERT INTO public.listing_moderation_logs (listing_id, listing_version_id, actor_id, action)
        VALUES (l.id, p_version_id, p_actor_id, 'withdrawn');
END;
$$;

-- Backend projection deliberately excludes contact details, reviewer IDs and moderation notes.
-- Still restricted to service_role: FastAPI must whitelist returned fields and authorize requests.
CREATE VIEW public.public_room_versions AS
SELECT l.id AS listing_id, v.id AS listing_version_id, v.version_number,
    v.title, v.description, v.address_line, v.province, v.district, v.ward,
    v.latitude, v.longitude, v.rent_vnd, v.deposit_vnd, v.area_m2,
    v.availability, v.available_from, v.amenities, v.reviewed_at AS published_at
FROM public.listings l JOIN public.listing_versions v
    ON v.id = l.current_public_version_id AND v.listing_id = l.id
WHERE l.landlord_visibility = 'visible' AND l.admin_hidden_at IS NULL AND v.status = 'approved';
REVOKE ALL ON public.public_room_versions FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.public_room_versions TO service_role;

REVOKE ALL ON FUNCTION public.submit_listing_version(uuid, uuid),
    public.moderate_listing_version(uuid, uuid, text, text),
    public.set_listing_admin_block(uuid, uuid, boolean, text),
    public.withdraw_listing_version(uuid, uuid) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.submit_listing_version(uuid, uuid),
    public.moderate_listing_version(uuid, uuid, text, text),
    public.set_listing_admin_block(uuid, uuid, boolean, text),
    public.withdraw_listing_version(uuid, uuid) TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
