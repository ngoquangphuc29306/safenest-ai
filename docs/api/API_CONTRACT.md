# SAFENEST AI — API Contract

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

### `GET /contracts`
Lists only the caller's contracts that remain accessible.

### `GET /contracts/{contract_id}`
Returns metadata owned by the caller. It must not return full extracted text unless a separate authorized feature explicitly requires it.

### `POST /contracts/{contract_id}/reviews`
Requires the `Idempotency-Key` header.

Returns `202 Accepted` when a review is newly queued, with a response containing `review_id`, current review status, and a polling URL.

For a repeated key and matching fingerprint, return the existing review/current state. For a repeated key with a different fingerprint, return `409 Conflict`.

### `GET /reviews/{review_id}`
Returns the authenticated owner's review status and validated result when available. Do not return reports for a deleted contract.

### `DELETE /contracts/{contract_id}`
Canonical deletion endpoint. On acceptance:
- Block normal access immediately.
- Prevent new review creation.
- Cancel or obsolete queued work.
- Schedule deletion of original and derived data.
- Return `202 Accepted` with `deletion_request_id` and a status URL.

An accepted deletion cannot be cancelled through the MVP API.

### `GET /deletion-requests/{deletion_request_id}`
Returns deletion status to the authorized requester. It must not reveal another user's deletion request.

## 8. Review and deletion states

Review status:
- `queued`
- `processing`
- `completed`
- `needs_attention`
- `failed`
- `cancelled`

Job status:
- `queued`
- `running`
- `retry_wait`
- `succeeded`
- `failed`
- `cancelled`

Deletion status:
- `accepted`
- `processing`
- `completed`
- `failed`
- `retention_exception`

A successful job can result in a review status of `needs_attention` when the system correctly identifies unusable input.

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