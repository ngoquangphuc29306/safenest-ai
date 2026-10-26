# SAFENEST AI — Database Design

**Version:** 1.3  
**Status:** MVP baseline  
**Database:** Supabase PostgreSQL  
**Vector extension:** pgvector

This document specifies the logical schema. Concrete SQL migrations must implement the constraints, indexes, and foreign keys described here.

## 1. Global conventions

- Use UUID primary keys for application entities.
- Store timestamps in `timestamptz` in UTC.
- Store money as integer VND or another explicitly documented exact monetary representation; do not use floating point.
- Store file bytes in private Supabase Storage buckets; database rows store object paths and metadata.
- Do not store secrets in application tables.
- Enforce ownership and authorization in backend services and RLS where applicable.
- Use database constraints for invariants that can be enforced locally.

## 2. Authentication and roles

### `profiles`
- `user_id UUID PRIMARY KEY REFERENCES auth.users(id)`
- `full_name`
- `phone`
- `phone_sharing_consent_at TIMESTAMPTZ NULL`
- `created_at`, `updated_at`

### `user_roles`
- `user_id UUID REFERENCES auth.users(id)`
- `role` enum: `tenant`, `landlord`, `admin`
- `granted_by UUID NULL`
- `granted_at`
- Composite primary key `(user_id, role)`

Only a controlled server-side administrative process may grant `admin`. Never trust client-supplied role claims as the sole source of authorization.

## 3. Verification

### `landlord_verification_cases`
- `id`
- `landlord_id`
- `status`: `draft`, `pending`, `needs_more_info`, `verified`, `rejected`, `cancelled`
- `submission_count` constrained to 0–3
- `reviewed_by`, `reviewed_at`, `decision_reason`
- `created_at`, `updated_at`

At most one active case per landlord, enforced with a partial unique index over active states.

### `rental_verification_cases`
- `id`
- `listing_id`
- `landlord_id`
- Same status and decision fields as identity verification
- `submission_count` constrained to 0–3
- `reviewed_by`, `reviewed_at`, `decision_reason`

At most one active rental-verification case per listing.

Reopening a case preserves `submission_count`. Any exceptional override requires an explicit audited administrative action.

### `verification_documents`
- `id`
- `case_type`
- `case_id`
- `storage_path`
- `original_filename` as untrusted display metadata
- `content_type_detected`
- `size_bytes`
- `uploaded_by`
- `created_at`

Documents are private. Access is checked against the owning case and caller permissions.

### `verification_audit_logs`
- `id`, `case_type`, `case_id`, `actor_id`
- `action`, `reason`, `metadata`
- `created_at`

Avoid placing document contents or secrets in audit metadata.

## 4. Listings and immutable versions

### `listings`
- `id`
- `landlord_id`
- `landlord_visibility`: `visible`, `hidden`
- `current_public_version_id NULL`
- `admin_hidden_at NULL`
- `admin_hidden_by NULL`
- `admin_hide_reason NULL`
- `created_at`, `updated_at`

The admin block is independent from landlord visibility. Clearing it requires an authorized admin action and audit record.

### `listing_versions`
- `id`
- `listing_id`
- `version_number`
- `status`: `draft`, `pending_review`, `approved`, `rejected`, `withdrawn`
- Snapshot fields: title, description, address/location fields, rent, deposit, area, availability, amenities, and other public attributes
- `submitted_at`, `reviewed_at`, `reviewed_by`, `rejection_reason`
- `created_at`

Constraints:
- `UNIQUE(listing_id, version_number)`
- `UNIQUE(id, listing_id)` to support composite foreign keys
- Only draft versions may be edited.
- Submitted/approved versions are immutable.
- A transition to `withdrawn` must not silently erase the public version pointer. If a public version is withdrawn, publication must be explicitly removed in the same transaction.

### `listing_images`
- `id`
- `listing_version_id`
- `storage_path`
- `display_order`
- `alt_text NULL`
- `created_at`

### `listing_costs`
- `id`
- `listing_version_id`
- `cost_type`
- `disclosure_status`: `specified`, `unknown`, `not_applicable`
- `amount_vnd NULL`
- `billing_period NULL`
- `notes NULL`

Constraints:
- `specified` requires a valid amount.
- `unknown` and `not_applicable` must not be represented as zero.
- Costs and images are attached to the version snapshot.

### Public-version integrity

Use a composite foreign key so `listings(current_public_version_id, id)` references `listing_versions(id, listing_id)`. Implement in migrations after both tables exist.

The database must not allow the public pointer to refer to a version of another listing. Because a foreign key cannot by itself enforce `status = 'approved'`, the service must validate and atomically update the pointer; use a trigger if stronger database-level enforcement is needed.

### `listing_moderation_logs`
- `id`, `listing_id`, `listing_version_id`
- `actor_id`, `action`, `reason`, `created_at`

Admin emergency blocks and unblocks must be audited separately from version approval.

## 5. Contract upload and review

### `contracts`

Upload persistence/reconciliation implementation proposal for additional `upload_status`
and `updated_at` fields is documented in
[`CONTRACT_UPLOAD.md`](../backend/CONTRACT_UPLOAD.md) and migration 0002. These extensions
are pending team agreement; they do not replace the deletion lifecycle below.

- `id`
- `owner_id`
- `storage_path`
- `original_filename`
- `detected_content_type`
- `size_bytes`
- `deletion_status`: `active`, `deletion_requested`, `deleting`, `deleted`, `deletion_failed`
- `deletion_requested_at`, `deleted_at`
- `created_at`

Once deletion is accepted, normal reads/downloads and new reviews are blocked immediately, regardless of physical cleanup timing. A deletion worker executes physical cleanup according to the established retention policy without exposing sensitive content.

### `contract_reviews`
- `id UUID PRIMARY KEY`, `contract_id UUID REFERENCES contracts(id)`, `owner_id UUID REFERENCES auth.users(id)`
- `status`: `queued`, `processing`, `completed`, `needs_attention`, `failed`, `cancelled`
- `schema_version VARCHAR(20)`
- `corpus_version VARCHAR(50)`
- `input_quality VARCHAR(20)`: `acceptable`, `degraded`, `unreadable`
- `result_json JSONB NULL` — Stores the validated Tier 2 `ContractReviewReport` payload (conforming to `docs/ai/AI_INTERFACE_CONTRACT.md`, enforcing approved limits including max 30 findings, and containing `overall_risk_level` in `high`, `medium`, `low`, `undetermined`). Raw OCR text and unvalidated LLM output are strictly forbidden here; raw extracted text resides exclusively in `contract_extractions` or private object storage. When status is `queued`, `processing`, `failed`, `cancelled`, or unreadable `needs_attention`, this field is `NULL`.
- `error_code VARCHAR(50) NULL` — Safe error identifier (e.g. `DOCUMENT_UNREADABLE`; standardized enum catalog for `failed`/`cancelled` is tracked as `NEEDS DECISION`).
- `created_at TIMESTAMPTZ`, `started_at TIMESTAMPTZ NULL`, `completed_at TIMESTAMPTZ NULL`

Constraints & Indexes:
- Fast query indexing on `(owner_id, created_at)` and `(contract_id, created_at)`.
- A report is visible only to its owner, subject to deletion state. If contract deletion is requested, access is immediately blocked before physical cleanup begins.

### `review_jobs`
- `id`
- `review_id UNIQUE`
- `status`: `queued`, `running`, `retry_wait`, `succeeded`, `failed`, `cancelled`
- `attempt_count`, `max_attempts`
- `available_at`, `claimed_at`, `lease_expires_at`
- `worker_id NULL`
- `last_error_code NULL`
- `created_at`, `updated_at`

Use atomic job claiming, for example `FOR UPDATE SKIP LOCKED` within a short transaction. Commit the claim before external calls. Workers must re-check contract deletion state immediately before persisting results to avoid recreating data after deletion acceptance. Use leases/heartbeats or equivalent recovery semantics for abandoned jobs.

### `idempotency_keys`
- `id`
- `user_id`
- `key_hash`
- `resource_type`
- `request_fingerprint`
- `resource_id`
- `created_at`, `expires_at`

Unique constraint: `(user_id, key_hash, resource_type)`. Retain keys for at least 24 hours. Same key and same fingerprint returns the existing resource; same key with a different fingerprint returns `409 Conflict`.

### `contract_extractions`
- `id`, `contract_id`, `review_id`
- `extractor_type`: `pdf_text`, `ocr`
- `status`
- `page_count NULL`
- `quality_score NULL`
- `extracted_text_path NULL` or a protected database field if justified
- `created_at`

Extraction output is sensitive derived data and must be covered by deletion policy.

## 6. Legal corpus and vector search

### `legal_documents`
- `id`
- `document_number`
- `title`
- `issuing_authority`
- `official_source_url`
- `issued_at NULL`
- `effective_from NULL`
- `effective_until NULL`
- `legal_status`: `draft`, `verified_active`, `amended`, `superseded`, `repealed`, `unverified`
- `corpus_version`
- `verified_by`, `verified_at`
- `created_at`, `updated_at`

### `legal_chunks`
- `id`, `legal_document_id`
- `article_number NULL`, `clause_number NULL`
- `chunk_text`
- `chunk_index`
- `metadata JSONB`
- `corpus_version`
- `created_at`

### `legal_chunk_embeddings`
- `legal_chunk_id`
- `embedding vector(768)`
- `embedding_model`
- `created_at`

Embedding dimensions must match the configured embedding model. Re-embedding requires a versioned migration/rebuild plan; do not mix incompatible vector dimensions in one index.

Use vector retrieval and PostgreSQL keyword search where appropriate. Legal article numbers and exact phrases require keyword-aware retrieval.

## 7. Deletion and audit

### `data_deletion_requests`
- `id`, `requester_id`
- `resource_type`, `resource_id`
- `status`: `accepted`, `processing`, `completed`, `failed`, `retention_exception`
- `accepted_at`, `completed_at`
- `last_error_code NULL`
- `created_at`, `updated_at`

A deletion request must remain traceable without retaining the deleted contract contents.

### `audit_logs`
- `id`, `actor_id`
- `action`, `resource_type`, `resource_id`
- `reason NULL`
- `metadata JSONB`
- `created_at`

Do not log raw contract text, access tokens, secrets, or unnecessary personal data.

## 8. Critical indexes

- Listings by publication visibility and location/filter fields.
- Listing versions by `(listing_id, version_number)` and moderation status.
- Verification cases by owner/listing and status.
- Contracts by `(owner_id, created_at)`.
- Reviews by `(owner_id, created_at)` and `(contract_id, created_at)`.
- Jobs by `(status, available_at)` and lease expiry.
- Idempotency unique key.
- Legal chunks by document/article metadata.
- Vector index using the chosen pgvector operator and retrieval strategy.
- Deletion requests by status and creation time.

Validate indexes with actual query plans before claiming performance gains.

## 9. Migration and integrity requirements

1. Create enums and base tables.
2. Create listings and versions.
3. Add version-linked image and cost tables.
4. Add composite foreign keys after both referenced tables exist.
5. Add partial unique indexes for active verification cases.
6. Add policies, grants, and triggers where required.
7. Seed test data and run negative authorization tests.
8. Test deletion and worker concurrency before real sensitive uploads.

The migration suite must verify that public pointers only change to approved versions through the authorized publication service and that admin blocks cannot be cleared by landlords.
