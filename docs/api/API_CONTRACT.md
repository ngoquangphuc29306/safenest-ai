# SAFENEST AI — API Contract

> Runtime snapshot P0-A, 2026-11-02: Backend `ec9d104` có **53 operations trên 43 paths**,
> gồm review/status/history/deletion và Pydantic report `1.0`. Xem
> [MVP handoff](../backend/MVP_FRONTEND_AI_HANDOFF.md) và [OpenAPI snapshot](schemas/backend-mvp.openapi.json).
> Review, verification và media vẫn opt-in; ghi nhận implementation không phê duyệt các exact
> DTO/policy prototype. [Final handoff](../backend/MVP_FINAL_HANDOFF.md) tách bằng chứng mới,
> checkpoint lịch sử và các giới hạn. Không thay HTTP schema hoặc kích hoạt AI thật trong P0-A.

**Version:** 1.3  
**Base path:** `/api/v1`  
**Status:** MVP baseline

## 1. Conventions

- JSON request/response bodies, except multipart uploads, binary file responses and empty `204` responses.
- UUID identifiers.
- Timestamps in ISO 8601 UTC.
- Field names use `snake_case`.
- Protected endpoints require a valid Supabase Auth JWT.
- Backend services enforce roles, ownership, resource state, and consent.
- Baseline file-access convention: short-lived signed URLs only after authorization.
  **Runtime prototype:** verification documents and listing media use authorized binary
  proxy endpoints instead; no signed-URL issuer or original-contract download endpoint exists.
  This transport difference still needs Backend/Frontend/Lead agreement; it is not a new approved policy.

### Error envelope

```json
{
  "error": {
    "code": "RESOURCE_NOT_ACCESSIBLE",
    "message": "The requested resource is unavailable.",
    "request_id": "uuid",
    "details": {}
  }
}
```

Do not reveal another user's resource existence through error details where doing so could leak private information.

Runtime `request_id` is a backend-generated UUID on each error response; `details` is currently
`{}`. It is not a client-supplied ID or a promise of request-to-worker tracing. Validation errors
do not echo input. `401` includes `WWW-Authenticate: Bearer`; quota `429` includes a positive
integer `Retry-After`. A disabled prototype returns `503 / FEATURE_NOT_ENABLED`, not fake success.
Router feature gating can precede authentication; do not assume a disabled endpoint always returns `401`.

### Runtime feature gates (prototype, defaults unchanged)

| Scope | Default | Required when enabled |
| --- | --- | --- |
| Contract review, metadata/history reads and deletion | `MVP_REVIEW_API_ENABLED=false` | `REVIEW_CORPUS_VERSION`, positive `REVIEW_IP_REQUESTS`, `REVIEW_IP_WINDOW_SECONDS`, `REVIEW_USER_REQUESTS`, `REVIEW_USER_WINDOW_SECONDS` |
| Identity/rental cases, document content and public badges | `MVP_VERIFICATION_API_ENABLED=false` | Separate `VERIFICATION_PRIVATE_BUCKET` and positive IP/user quota/window settings |
| Owner media and public image endpoints | `MVP_LISTING_MEDIA_API_ENABLED=false` | Separate `LISTING_MEDIA_PRIVATE_BUCKET` and positive IP/user quota/window settings |

`POST /contracts`, accounts, room list/detail, contact and listing management do not use those
feature gates. They retain their own authentication/authorization/admission rules. Private buckets
must be distinct. Enabling a flag does not apply migrations, create buckets or approve policies.
Review worker defaults are lease `180s`, AI attempt timeout `60s`, max job attempts `3`;
these are not an end-to-end SLA. Quotas are in-process, reset on restart and are not shared across instances.

## 2. Common endpoints

### `GET /health`
Returns service health without secrets or sensitive infrastructure details.
This route is at root `/health`, outside `/api/v1`; it is not a database/worker readiness probe.

### `GET /me`
Returns the authenticated user's profile and server-authorized roles.

### `PATCH /me`
Updates allowed profile fields. Role assignments cannot be changed through this endpoint.

### `POST /me/roles`
Requests or activates an allowed non-admin role according to backend policy. This endpoint cannot grant `admin`.

## 3. Public listing discovery

Implementation proposal for query parameters, response JSON, and pagination:
[`docs/backend/ROOMS_API.md`](../backend/ROOMS_API.md). Those details are pending team
agreement and do not replace this MVP baseline contract.

### `GET /rooms`
Supports validated filters such as location, rent range, area range, deposit, availability, amenities, and sort order.

Only returns listings where:
- Landlord visibility is `visible`.
- No admin block is active.
- A valid approved public version exists.

Responses include public-version fields and cost disclosure statuses. They do not include private contact details, verification documents, internal moderation notes, or private audit data.

### `GET /rooms/{listing_id}`
Returns the currently published approved version only if the listing is public. A draft or pending version is never exposed through this endpoint.

### `GET /rooms/{listing_id}/contact`
Requires authentication, current landlord consent, and rate-limit approval. Initial rate limit: 20 successful contact-detail views per account per hour. The exact counting window and response headers must be consistent across deployments.

## 4. Landlord listing management

- `GET /landlord/listings`
- `POST /landlord/listings`
- `GET /landlord/listings/{listing_id}`
- `PATCH /landlord/listings/{listing_id}/versions/{version_id}` — draft versions only
- `POST /landlord/listings/{listing_id}/versions/{version_id}/submit`
- `POST /landlord/listings/{listing_id}/versions` — create a new version
- `POST /landlord/listings/{listing_id}/hide`
- `POST /landlord/listings/{listing_id}/show`

Every endpoint checks ownership. The `show` endpoint changes landlord visibility only; it cannot clear an admin block.

Submitted and approved versions cannot be edited. Image and cost changes must belong to the relevant version.

## 5. Admin moderation

- `GET /admin/listing-versions?status=pending_review`
- `GET /admin/listing-versions/{version_id}/images/{image_id}/content` (admin only; image bytes of a submitted version for moderation)
- `POST /admin/listing-versions/{version_id}/moderation`
- `POST /admin/listings/{listing_id}/emergency-hide`
- `POST /admin/listings/{listing_id}/emergency-unhide`

Moderation decisions use `approved`, `rejected`, or `needs_more_info`. Rejection and requests for more information require a reason.

Approval must atomically publish the version if the listing is otherwise eligible. Emergency unhide clears only the admin block and does not override landlord visibility or publication eligibility.

All actions require admin authorization and an audit record.

## 6. Verification

User/landlord endpoints:
- `POST /landlord/verification-cases`
- `GET /landlord/verification-cases`
- `POST /landlord/verification-cases/{case_id}/documents`
- `POST /landlord/verification-cases/{case_id}/submit`
- Equivalent listing-scoped endpoints for rental-document verification.

Admin endpoints:
- `GET /admin/verification-cases?type=identity&status=pending`
- `GET /admin/verification-cases?type=rental&status=pending`
- `POST /admin/verification-cases/{case_id}/decision`
- `POST /admin/verification-cases/{case_id}/reopen`

A decision requires `verified`, `rejected`, or `needs_more_info`, plus a reason when appropriate. Submission count is enforced server-side and cannot exceed three per case. Reopening does not reset the counter.

Verification documents are private and are never exposed through public listing APIs.

## 7. Contract upload and review

### `POST /contracts`
Multipart upload. Accepts PDF, JPEG, and PNG up to 20 MiB. Backend validates actual size, content signature, and parser safety.
The form accepts exactly one `file`; do not send owner, model, corpus or storage path.

Returns `201 Created` after the contract resource and private file have been persisted successfully.

The development implementation applies admission checks before reading multipart:
IP before Auth (60 requests / 60 seconds), verified user UUID (5 requests / 60 seconds),
then concurrent upload slots (1 per user, 2 per process). Limits are configurable;
see [`RATE_LIMIT.md`](../backend/RATE_LIMIT.md) for counting semantics and configuration.
Quota/concurrency rejection returns `429` / `RATE_LIMIT_EXCEEDED`, a positive integer
`Retry-After` header and the standard error envelope. Slot rejection recommends 2 seconds
by default. Admission-store capacity/failure returns `503` / `DEPENDENCY_UNAVAILABLE`.
These counters are for one dev process, reset on restart/reload, and are not shared
across workers/instances. They do not define review or contact quotas.

The upload implementation proposal (exact response fields, validation safeguards,
authentication method and partial-upload recovery) is documented in
[`CONTRACT_UPLOAD.md`](../backend/CONTRACT_UPLOAD.md). These implementation choices
remain pending team agreement; the endpoint, allowed formats and 20 MiB baseline above are unchanged.

### `GET /contracts`
Lists only the caller's contracts that remain accessible.
Runtime prototype: review gate enabled; `ContractPage` with `items`, `limit`, `offset`, `has_more`.

### `GET /contracts/{contract_id}`
Returns metadata owned by the caller. It must not return full extracted text unless a separate authorized feature explicitly requires it.
Runtime prototype: review gate enabled; `ContractCreated` contains `contract_id`,
`original_filename`, `detected_content_type`, `size_bytes`, `deletion_status`, `created_at`.
No owner identifier, storage path, public/download URL or raw extraction is returned.

### `POST /contracts/{contract_id}/reviews`
Implemented as an opt-in v2 lifecycle at this snapshot, with Pydantic candidate/report/response
models and a separate worker process. [`REVIEW_API_PROPOSAL.md`](REVIEW_API_PROPOSAL.md) is the
historical Week-1 proposal; its then-unimplemented status does not describe current runtime.
Approved D-15 output rules remain authoritative; exact HTTP prototype details still await team sign-off.

Requires the `Idempotency-Key` header. Runtime prototype requires a UUID v4 and an explicit
empty JSON body `{}` with `Content-Type: application/json`; authority/provider fields are rejected.

Returns `202 Accepted` when a review is newly queued, with a response containing `review_id`, current review status, and a polling URL.

For a repeated key and matching fingerprint, return the existing review/current state. For a repeated key with a different fingerprint, return `409 Conflict`.
Runtime new/replay responses are `202` / `200`, both `ReviewAccepted` with `review_id`,
`contract_id`, `status`, `status_url` and `Location: <status_url>`. Same intent uses the same key;
a deliberate new analysis uses a new key. Fingerprints and hashed keys are backend-owned.

### `GET /contracts/{contract_id}/reviews` — runtime prototype

Owner-only, review-gated `ReviewPage`; `items` are `ContractReviewResponse`, bounded by
`limit=20` (1–100), `offset=0` (0–10000), stable ordering and `has_more`; no `total` field.
History does not implicitly rerun processing. Exact pagination/DTO extension still requires team agreement.

### `GET /reviews/{review_id}`
Returns the authenticated owner's review status and validated result via the `ContractReviewResponse` envelope schema (defined in `docs/ai/AI_INTERFACE_CONTRACT.md`).
- Returns HTTP 200 with current review status (`queued`, `processing`, `completed`, `needs_attention`, `failed`, `cancelled`).
- Does not return reports for a deleted contract (returns HTTP 404 or `RESOURCE_NOT_ACCESSIBLE`).
- Report payload (`report`) is present only on terminal valid analysis states as defined in the nullability matrix below.

Polling this endpoint retrieves both status and report; there is no separate report URL or callback.
HTTP `200` with `failed` is a business outcome, not a successful legal analysis. Default MOCK AI
is explicitly labelled and does not run OCR/RAG/LLM; the worker/CLI still defaults to v2 and
`_no_references`. Real provider adapters and corpus/policy activation require separate approval.

### `DELETE /contracts/{contract_id}`
Canonical deletion endpoint. On acceptance:
- Block normal reads and downloads immediately upon deletion acceptance. Subsequent requests to `GET /contracts/{contract_id}` and `GET /reviews/{review_id}` must not expose the deleted contract or its report, even while physical deletion is pending.
- When a request is rejected because the resource is no longer accessible, return HTTP `404 Not Found`. If the established API error-response schema includes an application-level error code, use `RESOURCE_NOT_ACCESSIBLE`. This identifier is not an HTTP status code.
- Prevent new review creation.
- Cancel or obsolete queued work.
- Schedule background physical deletion of original file, extracted OCR text, stored `result_json`, review records, and derived data according to established data retention policy.
- Return `202 Accepted` with `deletion_request_id` and a status URL.

An accepted deletion cannot be cancelled through the MVP API.

### `GET /deletion-requests/{deletion_request_id}`
Returns deletion status to the authorized requester. It must not reveal another user's deletion request.

## 8. Review and deletion states

### 8.1. Review Statuses (`ReviewStatusEnum`)
- `queued`: Request newly registered, waiting for an available background worker.
- `processing`: Worker has claimed the job and is executing extraction, retrieval, or LLM inference.
- `completed`: Analysis finished successfully with valid input; report payload is fully populated.
- `needs_attention`: Analysis finished but input was unreadable or degraded, requiring user attention.
- `failed`: Terminal failure due to unrecoverable system, pipeline, or schema error.
- `cancelled`: Review was cancelled before completion (e.g., contract deletion requested).

### 8.2. Job Statuses (`JobStatusEnum`)
Worker-level execution lifecycle (stored in `review_jobs` table, strictly independent from review status):
- `queued`
- `running`
- `retry_wait`
- `succeeded`
- `failed`
- `cancelled`

> [!NOTE]
> A worker job can reach `succeeded` while the corresponding user-facing review reaches `needs_attention` (e.g., when the worker correctly detects an unreadable scan).

### 8.3. Deletion Statuses (`DeletionStatusEnum`)
- `accepted`
- `processing`
- `completed`
- `failed`
- `retention_exception`

### 8.4. Status, Error Code, and Report Nullability Matrix

| Review Status (`status`) | `error_code` | API `report` | Condition & Expected Client Behavior |
|:---|:---|:---|:---|
| `queued` | `null` | `null` | Review waiting in queue. Client continues polling. |
| `processing` | `null` | `null` | Worker executing pipeline. Client continues polling. |
| `completed` | `null` | Non-null (`ContractReviewReport`) | Successful validated analysis. Client stops polling and displays report. |
| `needs_attention` (unreadable) | `DOCUMENT_UNREADABLE` | `null` | Input cannot be processed reliably. Client prompts the user to upload a clearer document. |
| `needs_attention` (degraded) | `null` | Non-null (`ContractReviewReport`) | Partial analysis is available. `input_quality="degraded"`. Risk level is determined from available evidence; use `undetermined` only when evidence is insufficient. |
| `failed` | Non-null standardized error code | `null` | Unrecoverable processing failure. Client displays a safe error message and offers retry when supported. |
| `cancelled` | `REVIEW_CANCELLED` | `null` | Review was cancelled, for example because contract deletion was requested. Client terminates polling and clears the displayed review data. |

The standardized error codes for `failed` are:
- `SCHEMA_VALIDATION_FAILED`: Candidate output remains invalid after the permitted retry.
- `LLM_TIMEOUT`: LLM processing times out and cannot be recovered under the configured retry policy.
- `PIPELINE_ERROR`: An unrecoverable pipeline error not covered by a more specific error code.

`DOCUMENT_UNREADABLE` applies to unreadable `needs_attention` reviews. `REVIEW_CANCELLED` applies to cancelled reviews.

`error_code` is an application-level error identifier, not an HTTP status code. The API must use the HTTP status and error-response structure defined in Section 9 for HTTP errors. It must not expose internal stack traces, provider credentials, raw prompts, or sensitive contract content in error responses.

When deletion is accepted, access to the deleted contract and its review report must be blocked immediately, regardless of the progress of physical deletion.

### 8.4a. Report schema versions and the Coverage Ledger (`schema_version` 1.0 / 1.1)

`GET /reviews/{review_id}` and `GET /contracts/{contract_id}/reviews` return `VersionedContractReviewResponse`: `report` is a
`ContractReviewReport` (`schema_version: "1.0"`, unchanged) or a `ContractReviewReportV1_1` (`schema_version: "1.1"`), chosen by
`schema_version`. Stored 1.0 reports are never rewritten. A 1.1 report is the 1.0 report plus a mandatory `coverage` object:

- `coverage.scope = "extracted_clauses"`: it describes only the clauses the system extracted from the OCR text; it never claims that
  OCR read the whole contract. `coverage.legal_verification = "not_performed"`: screening coverage is not legal verification.
- One `items[]` entry per extracted clause: `outcome` (`risk_accepted` | `risk_rejected` | `no_risk_selected` | `not_screened`),
  `completion` (`complete` | `incomplete`), `incomplete_reasons` (closed codes, e.g. `items_rejected`), `source` (`clear` |
  `ocr_uncertain`), every source segment (page and block coordinates), `finding_id` of the linked finding (only for
  `risk_accepted`) and, for clauses that need attention, a verbatim `quote` with `quote_scope` (`clause` | `first_segment`).
- Field names (OpenAPI schemas `CoverageLedger`, `CoverageEntry`, `CoverageSpan`, `CoverageQuote`, `CoverageExtraction`,
  `CoveragePreamble`, `CoverageSummary`): `coverage.ledger_version` (`"1"`); `coverage.items` has at most 20 entries (the
  clause limit); each span has `page`, `page_start`, `page_end`, `block_index`, `block_start`, `block_end`;
  `coverage.extraction` has `pages`, `clauses_extracted`, `structure`, `uncertain_spans`, `numbering_gap_count`,
  `numbering_gaps` (at most 20 listed) and `preamble` (`classification`, `pages`, `end_page_offset`, `analysed`);
  `coverage.summary` has `risk_accepted`, `risk_rejected`, `no_risk_selected`, `not_screened`, `incomplete_clauses`,
  `ocr_uncertain_clauses`.
- `source = "ocr_uncertain"` applies to every clause on a page that contains an illegible/uncertain OCR span (page level, the same
  rule that marks a quote `uncertain`); a clause is never `clear` on such a page. `items_rejected` covers every reason the
  automatic checks rejected an AI suggestion (quote binding or structure), not only a quote mismatch.
- `no_risk_selected` means the AI selected no point from the current catalogue; it never means the clause is safe or lawful.
- `extraction` carries counters, `numbering_gaps` (article numbers missing between the headings that were seen) and the preamble
  class (`none`, `title_only`, `party_details`, `substantive`, `unclassified`); preamble text is never copied into the report.
- The ledger is part of the validated, digest-bound report. Schemas: [contract_review-1.1.json](../ai/schemas/contract_review-1.1.json);
  example: [review-v1.1.synthetic.json](examples/review-v1.1.synthetic.json). New reviews use 1.1 only after migration 0019 and
  `REVIEW_SCHEMA_VERSION=1.1` (deployment order: compatible worker, then 0019, then the setting).

#### 8.4b. `reference_passages` (Cloud-4G; additive, optional; approved by the project owner on 2026-11-09 — team review not recorded)

A 1.1 report may carry `reference_passages` (default `[]`, at most 15): legal passages the retrieval step found for a contract clause,
shown as **reference only**. It is an additive optional field inside `schema_version: "1.1"`: a report stored before it existed is
unchanged and valid, no database migration or `schema_version` change is needed, and a reader that ignores it loses nothing. It is **not**
`legal_references` and never becomes one.

- Each `ReferencePassage` is built by the backend from stored Legal RAG rows that the backend itself served and re-checked (identity, hashes,
  parent context); the AI child supplies only chunk ids. It carries `document_number`, `document_title`, `article_number` / `clause_number` /
  `point_label`, a bounded `excerpt`, `source_url` (https, taken from the document metadata), `effective_from`, `corpus_version`, and the link
  to the contract clause (`finding_id` and/or `contract_article_number`, validated against the ledger).
- `applicability` is always `"not_verified"` and `source_check` is always `"source_snapshot_checked"` (the text matches the stored source
  snapshot, nothing more). `independent_citation_eligible` is neither read as a permission nor changed.
- A passage is omitted when its stored row cannot be re-checked, the document lacks `document_number`, `title` or an https `source_url`, the document
  is not `effective`, or the unit is an appendix, an amendment, a quoted amendment or a heading.
- Example (offline fixture, verbatim public law text): [review-v1.1.reference-passages.synthetic.json](examples/review-v1.1.reference-passages.synthetic.json).
  A true schema `1.2` would require changing the `contract_reviews.schema_version` CHECK (a new migration) and is not proposed here.

### 8.5. Report Payload Enums and Approved Contract Limits

When `report` is non-null (`ContractReviewReport`), it adheres to the following confirmed enums and approved project contract limits:

- **Enums:**
  - `overall_risk_level` (overall report level): `high`, `medium`, `low`, `undetermined`.  
    *Semantics:* Mandatory `undetermined` when available evidence is insufficient to evaluate risk reliably. Degraded input quality or limitations do not automatically force `undetermined` if sufficient evidence exists. Never default to `low` merely because information is missing.
  - `severity` (individual finding level): `high`, `medium`, `low`, `informational`. Strictly distinct from `overall_risk_level`.
  - `category` (finding level): `deposit`, `termination`, `rent_and_fees`, `repair_and_damages`, `party_obligations`, `contract_term`, `unusual_clause`, `other`.
  - `quote_status` (quote level): `verified` (matched without meaning-altering discrepancy), `uncertain` (cannot verify with certainty due to noisy/degraded OCR; never label `unavailable` just because OCR is poor), `unavailable` (clause/content is definitively absent from retrievable contract text after checking). When `unavailable`, quote `text` is strictly `null` or `""`.
  - `input_quality` (report level): `acceptable`, `degraded`, `unreadable`.

- **Approved Output Limits:**
  - *Report-level:* Maximum 30 findings; document summary 10–1,000 characters; overall report summary 20–1,500 characters.
  - *Finding-level:* Title 5–200 characters; explanation 20–2,000 characters; maximum 5 legal references; maximum 5 questions; maximum 5 suggested actions.
  - *Item-level:* Each question or suggested action maximum 300 characters; quoted contract text maximum 1,000 characters.
  - **Finding count enforcement:** A report may contain at most 30 findings. If an LLM candidate exceeds this limit, the backend rejects it and requests regeneration at most once, with an explicit instruction to remain within the limit. Automated truncation or silent dropping of findings is prohibited. If the regenerated candidate still exceeds the limit, it must not be persisted to `contract_reviews.result_json`. The review transitions to `failed` with `error_code="SCHEMA_VALIDATION_FAILED"` and `report=null`.

## 9. Standard HTTP status codes

- `400 Bad Request`: malformed request.
- `401 Unauthorized`: missing or invalid authentication.
- `403 Forbidden`: authenticated but not permitted.
- `404 Not Found`: resource unavailable or not accessible under the disclosure policy.
- `409 Conflict`: idempotency conflict or invalid state transition.
- `413 Content Too Large`: upload exceeds 20 MiB.
- `415 Unsupported Media Type`: unsupported or invalid file type.
- `422 Unprocessable Entity`: field or business-rule validation failure.
- `429 Too Many Requests`: rate limit exceeded.
- `500 Internal Server Error`: unexpected internal error.
- `503 Service Unavailable`: dependency unavailable or service cannot accept work.

Use `Retry-After` where retry timing is meaningful. Error responses must not expose stack traces, secrets, contract contents, or internal provider credentials.

Runtime HTTP application codes used by the implemented flows:

| HTTP | `error.code` examples |
| --- | --- |
| 400 | `INVALID_REQUEST`, `INVALID_MULTIPART` |
| 401 / 403 / 404 | `AUTHENTICATION_REQUIRED` / `FORBIDDEN` / `RESOURCE_NOT_ACCESSIBLE` |
| 409 | `IDEMPOTENCY_CONFLICT`, `CONTRACT_NOT_READY`, `INVALID_STATE` |
| 413 / 415 / 422 | `FILE_TOO_LARGE` or `REQUEST_TOO_LARGE` / `UNSUPPORTED_MEDIA_TYPE` / `EMPTY_FILE` or `VALIDATION_ERROR` |
| 429 | `RATE_LIMIT_EXCEEDED` |
| 500 / 503 | `INTERNAL_ERROR` / `DEPENDENCY_UNAVAILABLE` or `FEATURE_NOT_ENABLED` |

These are runtime observations, not new error identifiers. Review business codes in §8.4 are
inside the polling response and must not be interpreted as HTTP status codes.

## 10. API acceptance requirements

- Every resource-specific endpoint enforces ownership.
- Public responses contain only the current approved public version.
- Admin blocking cannot be overridden by landlord endpoints.
- Review creation is idempotent.
- Deletion blocks access before physical cleanup completes.
- Worker and review statuses remain consistent with `DATABASE.md` and `AI_INTERFACE_CONTRACT.md`.
- OpenAPI schemas and automated contract tests must be generated from the implemented API models and kept synchronized with this document.

## Bổ sung prototype sau pre-PR audit: owner media reload

GET `/api/v1/landlord/listings/{listing_id}/media?limit=20&offset=0` (verified landlord):
`listing_id, items: UploadedFile[], limit, offset, has_more`; limit 1–100, offset 0–10000.
Chỉ trả ready assets cùng owner/listing, thứ tự created_at rồi UUID; chủ khác/archived 404,
UUID/query sai 422, dùng error envelope hiện có. POST cùng path giữ response `file_id`.
Owner version `images[]` giữ snapshot `id`, thêm `media_id` nullable cho asset quản lý;
legacy metadata có thể null. Dùng media_id để attach, không dùng snapshot ID. Không trả
storage_path/owner_id, không thêm media_id vào public image DTO. Đây là DTO prototype cần
Frontend/nhóm trưởng duyệt, chưa tự coi là quyết định nhóm. Chi tiết workflow, migration
0011 và giới hạn: [MVP_AUDIT_FIXES](../backend/MVP_AUDIT_FIXES.md).
