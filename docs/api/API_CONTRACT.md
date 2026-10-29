# SAFENEST AI — API Contract

> Implementation checkpoint 2026-10-29: [MVP handoff](../backend/MVP_FRONTEND_AI_HANDOFF.md)
> và [OpenAPI local snapshot](schemas/backend-mvp.openapi.json). Baseline bên dưới không tự
> phê duyệt exact DTO/extension mới; review, verification và media là prototype opt-in.
> [Final handoff](../backend/MVP_FINAL_HANDOFF.md) tách phần đã chạy local và các approval
> còn thiếu. Recovery upload 0009 là maintenance CLI, không thêm endpoint hoặc đổi DTO/API.

**Version:** 1.3  
**Base path:** `/api/v1`  
**Status:** MVP baseline

## 1. Conventions

- JSON request/response bodies unless uploading multipart files.
- UUID identifiers.
- Timestamps in ISO 8601 UTC.
- Field names use `snake_case`.
- Protected endpoints require a valid Supabase Auth JWT.
- Backend services enforce roles, ownership, resource state, and consent.
- Private file downloads use short-lived signed URLs only after authorization.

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

## 2. Common endpoints

### `GET /health`
Returns service health without secrets or sensitive infrastructure details.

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

### `GET /contracts/{contract_id}`
Returns metadata owned by the caller. It must not return full extracted text unless a separate authorized feature explicitly requires it.

### `POST /contracts/{contract_id}/reviews`
Week-1 interface handoff and pending implementation details are collected in
[`REVIEW_API_PROPOSAL.md`](REVIEW_API_PROPOSAL.md). The proposal explicitly separates
existing baseline decisions from items awaiting Backend/AI/Frontend agreement.
Review endpoints and report Pydantic models are not yet implemented in this backend;
implementation and worker integration belong to Week 2 in the team's checklist.

Requires the `Idempotency-Key` header.

Returns `202 Accepted` when a review is newly queued, with a response containing `review_id`, current review status, and a polling URL.

For a repeated key and matching fingerprint, return the existing review/current state. For a repeated key with a different fingerprint, return `409 Conflict`.

### `GET /reviews/{review_id}`
Returns the authenticated owner's review status and validated result via the `ContractReviewResponse` envelope schema (defined in `docs/ai/AI_INTERFACE_CONTRACT.md`).
- Returns HTTP 200 with current review status (`queued`, `processing`, `completed`, `needs_attention`, `failed`, `cancelled`).
- Does not return reports for a deleted contract (returns HTTP 404 or `RESOURCE_NOT_ACCESSIBLE`).
- Report payload (`report`) is present only on terminal valid analysis states as defined in the nullability matrix below.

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
