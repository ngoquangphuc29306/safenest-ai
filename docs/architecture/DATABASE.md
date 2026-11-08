# SAFENEST AI — Database Design

> Checkpoint local 2026-10-29: migrations mới 0004–0008 triển khai phần account/listings,
> review lifecycle, verification và media/archive/bounded reads trong database validation
> riêng; [trạng thái/bằng chứng](../backend/MVP_IMPLEMENTATION.md). Không tự xem logical
> design bên dưới hoặc SQL local đạt là đã deploy Supabase cloud. Vector vẫn DRAFT.

**Version:** 1.4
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
- `error_code VARCHAR(50) NULL` — Safe error identifier, following Decision Log D-15 / API_CONTRACT Section 8.4: `DOCUMENT_UNREADABLE` for unreadable `needs_attention`; `SCHEMA_VALIDATION_FAILED`, `LLM_TIMEOUT`, or `PIPELINE_ERROR` for `failed`; `REVIEW_CANCELLED` for `cancelled`. Null otherwise according to the status/report matrix.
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

**Current implementation:** forward-only migration
[`0003_contract_extractions.sql`](../../backend/migrations/0003_contract_extractions.sql)
creates this table after migration 0002. It stores only extraction metadata and a private
`extracted_text_path`; the full page/block text is stored in the private object at that path,
not in a JSONB report. `review_id` remains nullable for extraction before a review; prototype
0005 adds a same-contract review FK and parent/path guard without creating a second table.
The migration has not been applied to a shared/dev/cloud database as part
of the OCR implementation.

## 6. Legal corpus and vector search

**Model selected by user; schema/pipeline rollout awaiting approval and a separate decision ID:**
`bkai-foundation-models/vietnamese-bi-encoder`, 768 dimensions, PostgreSQL + pgvector on
Supabase, shared Vietnamese legal corpus. Current dev D-16 concerns Gemini Vision OCR, conflicting
with the earlier embedding D-16/AGENTS; do not overwrite OCR or infer schema approval from model selection.
**Proposed schema; tested in disposable local scratch only, not deployed to cloud:**
[0003 draft](../../backend/migrations/drafts/0003_legal_vector_corpus.sql).
0001/0002 create no legal/vector tables; this section previously described design only.
The user reports 0001/0002/draft 0003 and the vector smoke test passed on PostgreSQL 17.11 + pgvector 0.8.2.
This is user-confirmed local evidence; the details below still require schema/security and AI-team approval before cloud deployment.

### `legal_documents`
- `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
- Required nonblank `document_number`, `title`, `issuing_authority`.
- `official_source_url`: required HTTPS source locator; format checking is not proof of authenticity.
- `source_sha256`: required lowercase SHA-256 of the original public-law source artifact.
- `issued_at DATE NULL`, `effective_from DATE NULL`, `effective_until DATE NULL`; checked date range.
- `legal_status`: `draft`, `verified_active`, `amended`, `superseded`, `repealed`, `unverified`
- Nonblank `corpus_version VARCHAR(50)`; unique `(document_number, issuing_authority, corpus_version)`.
- `verified_by UUID REFERENCES auth.users(id)`, `verified_at TIMESTAMPTZ`: both null or both present;
  `verified_active` requires both. This records an accountable reviewer, not proof of legal expertise.
- `created_at`, `updated_at TIMESTAMPTZ`.
- Immutable source snapshot: only status/verification fields can change. Create corrected metadata/text
  under a new corpus snapshot; a non-draft source cannot return to draft. No cascading deletes.

### `legal_chunks`
- `id UUID PRIMARY KEY`, `legal_document_id UUID`, nonblank `corpus_version`.
- Composite FK `(legal_document_id, corpus_version)` to the document snapshot.
- `article_number TEXT NULL`, `clause_number TEXT NULL` for citation/keyword lookup.
- Original nonblank `chunk_text TEXT`, nonnegative `chunk_index`; unique `(legal_document_id, chunk_index)`.
- `content_sha256` computed by trigger from exact UTF-8 `chunk_text` (before segmentation).
- `metadata JSONB`: object only, curated law metadata, not contract/user data; not exposed by retrieval view.
- Generated `search_vector TSVECTOR` with PostgreSQL `simple` configuration; GIN index for keyword candidates.
- `created_at TIMESTAMPTZ`; immutable rows. Insert/delete allowed only while parent is draft.

### `legal_chunk_embeddings`
- `id UUID PRIMARY KEY`, `legal_chunk_id UUID`, `corpus_version`, `chunk_sha256`.
- Composite FK to `(legal_chunks.id, corpus_version, content_sha256)` prevents stale/mismatched chunk references.
- `embedding extensions.vector(768) NOT NULL`; proposed L2 unit norm tolerance `0.001`, excluding zero vectors.
- `embedding_model`: fixed approved model ID; `model_revision`: required full 40-character lowercase Git SHA, no unapproved default.
- Required `preprocessing_version`, `segmenter_id`, `segmenter_version`; pipeline version binds normalization,
  segmenter, tokenizer/runtime versions, chunking and mean pooling/L2 policy.
- `input_token_count`: 1–256 including special tokens; producer must count with the pinned tokenizer.
- Unique `(legal_chunk_id, model_revision, preprocessing_version)`; immutable rows; insert/delete only in draft.
- `created_at TIMESTAMPTZ`. B-tree pipeline index; no ANN index until workload/pipeline approval.

Direct Sentence-Transformers BKAI usage requires word segmentation. Ingestion and query encoding must
share the same model revision and preprocessing pipeline. Do not silently truncate text beyond the model's
256-token configuration; split chunks and validate token counts. Re-embedding a frozen snapshot requires a
new corpus version in this draft. Do not compare different model/pipeline vectors just because dimensions match.

**Access proposal:** RLS enabled with no client policies; revoke base-table access from PUBLIC, anon,
authenticated and service_role. Only database owner curates for now. Service role gets SELECT only on
`legal_retrieval_embeddings`, an owner-access security-barrier view filtering `verified_active` and omitting
reviewer identity/arbitrary JSON metadata. The view is not a public browser endpoint. Backend queries must
pin corpus/model revision/preprocessing; effective-date applicability still requires an agreed policy.

Public-law content is shared, but direct browser access is not granted. Never put private contract text,
contract-derived embeddings, personal metadata or uploaded files in these tables. Contract deletion and
retention apply to private derived data, independently of this shared law corpus.

Start with exact cosine retrieval plus keyword candidates; `simple` FTS is neither Vietnamese linguistic
segmentation nor BM25. Hybrid fusion, top-k, thresholds and HNSW tuning remain proposals, not implemented.
See [LEGAL_VECTOR_STORAGE.md](../backend/LEGAL_VECTOR_STORAGE.md) for pipeline, indexes, approvals and rollout.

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
- Legal corpus filter/FK B-tree indexes and chunk keyword GIN; ANN vector index deferred until benchmark and pipeline approval.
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

## Prototype pre-PR: execution barrier 0010 và owner media 0011

Migration mới, không sửa 0001–0009: `review_executions` lưu opaque execution/job/contract/host IDs,
lease token, created/released timestamps; RLS default-deny, không cấp SELECT/DML trực tiếp cho
service_role/anon/authenticated. Chỉ service-only RPC activation/current/release/claim v2.
Không có FK vì journal phải sống qua lỗi/recovery; activation xác minh quan hệ dưới parent lock.
Partial UNIQUE chặn hai active execution cùng job; index theo active contract chặn deletion.
Lease hết hạn không thay thế cleanup ACK. Release tombstone ngăn activation đến muộn khi RPC
timeout; ACK sau parent đã xóa không tạo lại metadata. Không có TTL/retention mới.
0010 cần drain worker v1 trước rollout, không triển khai hai protocol song song.

0011 thêm media_id nullable vào owner image projection, giữ snapshot id. Join asset theo
listing/owner/ready và path; owner media list có bound/order ổn định, không trả path/owner.
Không đổi public images hoặc cấp quyền trực tiếp cho client. Xem chi tiết/test/giới hạn tại
[MVP_AUDIT_FIXES](../backend/MVP_AUDIT_FIXES.md); chưa áp dụng cloud hoặc tự phê duyệt policy.
