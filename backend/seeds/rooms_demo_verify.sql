-- Read-only verification AFTER rooms_demo.sql succeeds, as database owner on dev.
-- No temporary tables, account identifiers, credentials, or Storage operations.
-- Four output rows are expected; missing/conflicting data is shown, never repaired.
WITH expected (listing_id, version_id) AS (
    VALUES
        ('de000000-0000-4000-8000-000000000001'::uuid, 'de000000-0000-4000-8000-000000000101'::uuid),
        ('de000000-0000-4000-8000-000000000002'::uuid, 'de000000-0000-4000-8000-000000000102'::uuid),
        ('de000000-0000-4000-8000-000000000003'::uuid, 'de000000-0000-4000-8000-000000000103'::uuid),
        ('de000000-0000-4000-8000-000000000004'::uuid, 'de000000-0000-4000-8000-000000000104'::uuid)
)
SELECT e.listing_id, v.title, v.status AS version_status,
    l.landlord_visibility, (l.admin_hidden_at IS NOT NULL) AS admin_blocked,
    CASE WHEN l.id IS NULL THEN 'missing_listing'
         WHEN v.id IS NULL THEN 'missing_version'
         WHEN v.description IS DISTINCT FROM '[DEMO] safenest-rooms-v1 - synthetic room data only'
             THEN 'marker_mismatch'
         ELSE 'present' END AS fixture_state,
    (p.listing_id IS NOT NULL) AS is_public,
    (SELECT count(*) FROM public.listing_images i WHERE i.listing_version_id = v.id) AS image_count,
    (SELECT count(*) FROM public.listing_costs c WHERE c.listing_version_id = v.id) AS cost_count
FROM expected e
LEFT JOIN public.listings l ON l.id = e.listing_id
LEFT JOIN public.listing_versions v ON v.id = e.version_id AND v.listing_id = l.id
LEFT JOIN public.public_room_versions p ON p.listing_id = l.id AND p.listing_version_id = v.id
ORDER BY e.listing_id;
