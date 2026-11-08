# FRONTEND API INTEGRATION — SAFENEST AI

> P0-A runtime snapshot 2026-11-02, Backend `ec9d104`: **53 operations / 43 paths**.
> [MVP handoff](../backend/MVP_FRONTEND_AI_HANDOFF.md) mô tả DTO/flags/Auth/errors và worker mock v2;
> [final handoff](../backend/MVP_FINAL_HANDOFF.md) phân biệt kiểm thử mới, checkpoint cũ và phần chưa đạt.
> Các chi tiết prototype chưa được duyệt vẫn cần Frontend/Backend/Lead xác nhận; không đổi HTTP schema.

**Version:** 1.0  
**Status:** MVP Baseline  
**API prefix:** `/api/v1`  
**Audience:** Frontend and Backend developers

## 1. Purpose

This document defines how the React frontend communicates with the FastAPI backend.

It covers authentication headers, request handling, file uploads, asynchronous contract reviews, error handling, and integration testing.

**Important:** `docs/api/API_CONTRACT.md` remains the source of truth for endpoint paths, request fields, response schemas, status codes, and error formats. This document does not authorize new endpoints or modify existing contracts.

## 2. Integration principles

1. The frontend communicates with application business APIs through FastAPI.
2. Supabase Auth is used for authentication; FastAPI enforces application authorization.
3. All protected requests use the documented access-token mechanism.
4. API responses are validated or safely interpreted before being displayed.
5. Long-running operations use asynchronous workflows rather than holding HTTP requests open.
6. Retrying a request must not accidentally duplicate a mutation or AI analysis.
7. Sensitive file access and deletion remain controlled by the backend.

## 3. Base URL and configuration

Configure the backend base URL through the frontend's environment configuration.

Example variable names:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
```

Use the actual production API URL in the deployed environment. Never embed server-side credentials in frontend variables.

In a Vite application, variables prefixed with `VITE_` are exposed to browser code. Only put public configuration there.

The API client should combine the configured base URL with the endpoint paths documented in `API_CONTRACT.md`. Avoid hardcoding different base URLs across individual components.

In the example above the value is the **server origin**. Build one API prefix, for example
`API_BASE_URL = VITE_API_BASE_URL + "/api/v1"` after trimming a trailing slash, then call
`/contracts`, `/rooms`, etc. Do not add `/api/v1` twice. `/health` remains outside that prefix.

## 4. Centralized API client

Use one shared HTTP client to handle:

- Base URL construction.
- Authentication headers.
- JSON serialization.
- Multipart uploads.
- Response parsing.
- Network errors.
- API error normalization.
- Request correlation identifiers when supported.

Illustrative TypeScript structure:

```typescript
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
```

The implemented FastAPI error body is `{"error":{"code":"...","message":"...",
"request_id":"uuid","details":{}}}`. Preserve `error.code` and `error.request_id` for safe
support feedback. A network/proxy failure may have no JSON envelope; handle that separately.
The UUID is generated per error response, not a client correlation token or full worker trace.

Feature modules should call typed API functions instead of implementing `fetch()` independently in every component.

Example logical structure:

```text
services/api/
├── client.ts
├── errors.ts
├── auth.ts
├── listings.ts
├── contracts.ts
└── types.ts
```

These filenames are recommendations. Keep the actual structure consistent with the repository.

## 5. Authentication headers

For protected endpoints, obtain the current Supabase Auth access token through the configured auth client and attach it according to the backend's authentication contract.

Typical HTTP format:

```http
Authorization: Bearer <access_token>
```

Do not attach a token to an endpoint unless required by the contract.

Rules:

- Do not hardcode tokens.
- Do not accept a token from arbitrary user input.
- Do not send refresh tokens as ordinary API bearer tokens.
- Do not assume that a token is valid simply because the frontend has a cached session.
- Let the configured authentication integration manage session renewal.
- If renewal fails, return the user to an appropriate authentication state.
- Never log authorization headers.

A `401 Unauthorized` response generally indicates missing, invalid, or expired authentication. A `403 Forbidden` response indicates that the request is not permitted under the backend's authorization policy. Follow the exact error semantics defined by the backend.

## 6. Request and response formats

Follow the endpoint-specific contract.

### 6.1 JSON requests

For JSON endpoints:

- Set `Content-Type: application/json` when sending a JSON body.
- Serialize request objects using the expected field names.
- Do not send additional fields merely because they exist in frontend state.
- Handle validation failures using the documented error structure.

### 6.2 Multipart file uploads

For contract uploads:

- Use `FormData`.
- Append the file and any other fields required by the API contract.
- Do not manually set the multipart `Content-Type` header in browser `fetch()` calls; the browser must generate the boundary.
- Show upload progress or a pending state where supported by the chosen HTTP client.
- Handle cancellation of the network upload separately from cancellation of a server-side review.

Example:

```typescript
async function uploadContract(file: File, accessToken: string): Promise<Response> {
  const formData = new FormData();
  formData.append("file", file);

  return fetch(`${API_BASE_URL}/contracts`, {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}` },
    body: formData,
  });
}
```

Here `API_BASE_URL` includes `/api/v1` as defined in §3. Use the current user's Supabase Auth session
access_token; never use a service-role key, anon key, user ID or password as the token.
Send exactly the `file` field; do not send owner_id or a storage path. The backend
verifies the token with Auth and derives ownership. The shared client must not log the token.

The implemented upload response proposal contains contract_id, original_filename,
detected_content_type, size_bytes, deletion_status and created_at; no owner, Storage path
or download/public URL. Render the filename as plain text. The precise JSON fields and
extra parser safeguards are pending team agreement; see
[`CONTRACT_UPLOAD.md`](../backend/CONTRACT_UPLOAD.md).

Handle 201 as upload persistence only; it does not start AI review. Handle 401 by
refreshing/recovering the user session, 413 for the size limit, 415 for invalid/unsupported
documents and 422 for an empty/missing file. For 429 / RATE_LIMIT_EXCEEDED, surface the
safe envelope and respect the positive integer Retry-After header; a concurrency retry
delay does not guarantee an available slot. The dev implementation limits IP requests
before Auth, then verified-user requests and concurrent uploads before reading multipart.
See [`RATE_LIMIT.md`](../backend/RATE_LIMIT.md); counters reset on restart/reload and are
not shared across processes. Cross-origin CORS configuration must expose Retry-After
without broadening the approved origins. 400 indicates malformed multipart or extra
fields. Surface the safe API error envelope for 5xx; never automatically repeat POST on
a timeout, because a partial/ambiguous commit may require reconciliation. Do not invent
a download URL from the ID. Upload does not start review. Review/status/history/deletion
endpoints now exist behind the review gate; original-contract download/raw-OCR preview endpoints do not.

Manual dev results reported by the user: test-account sign-in and access-token copying
work; JPEG upload returned HTTP 201 with metadata `upload_status=ready` and `source.jpg`
visible in Storage; no token returned HTTP 401 / AUTHENTICATION_REQUIRED; text named
`fake.pdf` returned HTTP 415 / UNSUPPORTED_MEDIA_TYPE. Owner identity, absence of writes
on failed requests, valid PDF/PNG, empty/oversized files and full grants/RLS have not been
verified manually. See the upload guide for the distinction between mock tests and dev checks.

### 6.3 File validation

The frontend should validate the documented constraints before upload:

- Maximum file size: 20 MiB.
- Supported formats: PDF, JPEG, PNG.

Client-side validation is for usability only. The backend must independently validate file size, actual content, file type, and authorization.

## 7. Asynchronous contract-review workflow

Contract analysis is an asynchronous operation.

### 7.1 Request lifecycle

1. User selects a contract.
2. Frontend validates the basic file constraints.
3. Frontend submits the upload/review request according to `API_CONTRACT.md`.
4. Backend validates the request, creates the necessary records, and accepts the work.
5. The accepted request returns the documented asynchronous response, including the identifiers required for subsequent status checks.
6. Frontend polls the documented status endpoint.
7. Frontend stops polling when the review reaches a terminal state.
8. Frontend displays the completed report or the appropriate failure/attention state.

An accepted request does not mean the AI analysis has completed.

Current v2 prototype sequence (exact request/replay details remain subject to team sign-off):

1. `POST /api/v1/contracts`, multipart `file` + verified user bearer → `201 / ContractCreated`.
2. `POST /api/v1/contracts/{contract_id}/reviews`, JSON `{}`, `Idempotency-Key: <UUID v4>` →
   new `202`, replay `200`, both `ReviewAccepted` plus `Location` pointing to `status_url`.
3. `GET status_url` → `200 / ContractReviewResponse`; `queued`/`processing` have `report=null`.
4. `GET /api/v1/contracts/{contract_id}/reviews` reads owner-only history; it does not create work.
5. `DELETE /api/v1/contracts/{contract_id}` → `202 / DeletionAccepted`; poll its `status_url`.
   Contract/review reads become `404 / RESOURCE_NOT_ACCESSIBLE` as soon as deletion is accepted.

Review metadata/history/deletion require `MVP_REVIEW_API_ENABLED=true`; it defaults to `false`.
Verification and media have separate disabled-by-default gates. Disabled features return
`503 / FEATURE_NOT_ENABLED`; do not retry indefinitely or silently show empty data. Gate checks
can precede Auth on some routers. Enabling a flag does not prepare migrations, buckets or roles.
Required quota/corpus/private-bucket configuration is listed in the handoff; no policy defaults are added here.

MOCK AI reports clearly contain `[DEMO]` / `MOCK AI`, do not read/analyze the contract or call
OCR/RAG/LLM, and use `undetermined` risk. The standard mock returns a degraded `needs_attention`
report. Do not present it as legal advice, a verified citation or proof that real AI is connected.

### 7.2 Review lifecycle

Use the documented review statuses:

- `queued`
- `processing`
- `completed`
- `needs_attention`
- `failed`
- `cancelled`

Do not invent alternate spellings or merge these values with job statuses.

The worker's job lifecycle is separate:

- `queued`
- `running`
- `retry_wait`
- `succeeded`
- `failed`
- `cancelled`

The frontend should generally render review status, not expose internal worker implementation details unless the product explicitly requires them.

Use the [API nullability matrix](API_CONTRACT.md#84-status-error-code-and-report-nullability-matrix):
unreadable `needs_attention` has `DOCUMENT_UNREADABLE` and `report=null`; degraded usable
`needs_attention` has a report. `completed` has a report; `failed`/`cancelled` do not.
Business error codes such as `SCHEMA_VALIDATION_FAILED`, `LLM_TIMEOUT` and `PIPELINE_ERROR`
are distinct from HTTP failures. Candidate regeneration is bounded by Backend, not a UI retry loop.

### 7.3 Polling policy

- Poll the status endpoint defined in `API_CONTRACT.md`.
- Use a reasonable interval and increase it when repeated requests return no state change.
- Stop polling on terminal review states.
- Stop polling when the relevant component is unmounted or the user no longer needs live status updates.
- Handle temporary network errors without creating a new review.
- Allow the user to revisit an existing review through review history.
- Do not poll indefinitely after a terminal state.

A failed status request does not prove that the review failed. Distinguish transport errors from a backend-confirmed review failure.

## 8. Idempotency and duplicate requests

Follow the idempotency contract for review creation.

For a supported idempotency key:

- The same user, key, and request fingerprint must resolve to the same logical review.
- Reusing the same key with a different request fingerprint must return `409 Conflict`.
- Retrying an HTTP request must not silently trigger a second AI analysis.

Frontend responsibilities:

- Keep the same idempotency key when retrying the same logical operation.
- Generate a new key for a genuinely new operation.
- Prevent accidental repeated submission while a request is pending.
- Do not generate a new review merely because polling failed.
- Handle `409 Conflict` according to the API contract.

The backend remains responsible for enforcing idempotency.

## 9. Error handling

Normalize API errors in the shared client and let feature components decide how to present them.

Handle at least these categories:

| Category | Frontend behavior |
|---|---|
| Network failure | Explain that the server could not be reached; offer a safe retry. |
| `400 Bad Request` | Show the relevant validation or request error. |
| `401 Unauthorized` | Recover the authentication session or redirect to sign-in. |
| `403 Forbidden` | Explain that the operation is not permitted. |
| `404 Not Found` | Show the appropriate unavailable-resource state. |
| `409 Conflict` | Resolve the conflict according to the documented business rule. |
| `413 Payload Too Large` | Explain the file-size restriction. |
| `415 Unsupported Media Type` | Explain that actual document content is unsupported or invalid. |
| `422 Unprocessable Entity` | Display validation feedback using the actual response schema. |
| `429 Too Many Requests` | Respect retry guidance, including `Retry-After` when provided. |
| `5xx` | Show a generic service error and permit a safe retry where appropriate. |

The table describes common HTTP behavior. The backend's documented status codes and error schema take precedence.

Never render raw stack traces, SQL messages, internal file paths, or provider credentials.
Use the [runtime code reference](API_CONTRACT.md#9-standard-http-status-codes) for
`IDEMPOTENCY_CONFLICT`, `CONTRACT_NOT_READY`, `INVALID_STATE`, `EMPTY_FILE` and other implemented
codes. `429` has a positive integer `Retry-After`; `503 / FEATURE_NOT_ENABLED` is different from
dependency failure. Normal validation `details` does not currently provide field-by-field input errors.

## 10. Listing and moderation integration

When rendering listings:

- Use the public listing response returned by the backend.
- Do not reconstruct the current approved version from unrelated records.
- Preserve the distinction between landlord visibility and administrator blocking.
- Render moderation states supplied by the backend.
- Do not expose pending or rejected versions to public users unless the product contract explicitly permits it.
- Render each verification badge independently.

When a landlord submits an edit, the UI must not assume that the public listing changes immediately. The previous approved version remains public while the new version is awaiting review, unless independently hidden or blocked.

Runtime DTO details, still prototype where marked in the handoff:

- Lists use `items`, `limit`, `offset`, `has_more`, not `total`. Default limit 20, max 100;
  offset 0–10000. Stable ordering is not a frozen snapshot across changing data.
- `rent_vnd`/cost amounts are integer VND; `deposit_vnd=null` is not zero. `area_m2` can be a
  decimal string. Preserve `unknown` / `not_applicable`; no unapproved cost-unit conversion or total.
- `Room.images` contains metadata only. GET `/rooms/{id}/images` returns public snapshot
  `image_id` and relative `content_url`. Owner media upload returns asset `file_id`, used as
  `media_id` to attach to a draft; do not send the snapshot image ID instead.
- Moderation `needs_more_info` is currently a decision recorded against a rejected immutable
  version; the owner submits a new version. Do not PATCH the submitted snapshot.
- Admin verification endpoints require `type=identity|rental`; reopening does not reset the
  case's three-submission counter. Listing archive is not contract data erasure.

## 11. Deletion integration

The canonical contract-deletion endpoint is:

`DELETE /api/v1/contracts/{contract_id}`

The API returns `202` when the deletion request is accepted.

The frontend then uses:

`GET /api/v1/deletion-requests/{deletion_request_id}`

to check progress.

The deletion lifecycle is:

- `accepted`
- `processing`
- `completed`
- `failed`
- `retention_exception`

Frontend rules:

- Stop exposing the contract immediately after acceptance.
- Do not claim that all data has been removed until the backend reports completion.
- Do not offer cancellation through the MVP API after acceptance.
- Handle failed deletion and retention exceptions with an understandable status.
- Do not retry by creating a second unrelated deletion request unless the API contract instructs the client to do so.

The backend must remove the original contract and derived data, including extracted text, OCR output, embeddings, reports, intermediate artifacts, and applicable caches, according to `DATA_RETENTION.md`.

## 12. Private files and signed URLs

Current prototype returns **binary bytes**, not JSON containing a signed Storage URL:
verification documents and owner media require authorization, and public images must belong to
the current eligible public version. Content responses use `Cache-Control: no-store` and
`X-Content-Type-Options: nosniff`. Owner/admin preview should fetch with its bearer token and
consume the response as a blob; do not put tokens in image URLs. Revoke UI object URLs when done.
No signed-URL issuer or original-contract download API is implemented. The baseline signed-URL
convention versus proxy transport remains a team decision, not silently approved by this guide.

- Do not construct private Storage URLs from guessed object paths.
- Do not assume a file is accessible merely because the user knows its identifier.
- Use only the file-access mechanism explicitly authorized by the backend contract.
- Treat signed URLs as temporary credentials.
- Do not log signed URLs or place them in persistent analytics events.
- Do not store sensitive contract contents in browser storage as a convenience cache.

## 13. CORS and environments

The backend must configure CORS for the intended frontend origins.

- Use explicit production origins.
- Do not enable unrestricted production origins as a shortcut.
- Keep development and production configuration separate.
- Do not treat CORS as authorization; it is a browser access policy.
- Test requests that include the `Authorization` header and multipart bodies in the actual deployment configuration.

Runtime allows configured explicit origins, no cookie credentials, and exposes `Retry-After`
and `Location`; allowed request headers include `Authorization`, `Content-Type`, `Idempotency-Key`.
Test a preflight including the idempotency header. Local Uvicorn should use `--no-proxy-headers`
unless a trusted proxy policy is explicitly configured; do not trust arbitrary `X-Forwarded-For`.
Direct HTTP/CORS tests do not substitute for browser/session/proxy end-to-end acceptance.

## 14. API contract change process

When an endpoint or payload changes:

1. Update `API_CONTRACT.md`.
2. Check the corresponding business rules and database constraints.
3. Update the backend implementation and tests.
4. Update shared frontend types and API client functions.
5. Update affected screens and tests.
6. Verify backward compatibility or document a coordinated breaking change.
7. Update this integration guide only if the integration rules themselves change.

Do not independently rename fields in the frontend to work around a backend mismatch.

## 15. Integration test checklist

- [ ] Protected requests include the required access token.
- [ ] Invalid or expired sessions are handled correctly.
- [ ] `401` and `403` produce distinct UI states.
- [ ] JSON payloads match the documented schemas.
- [ ] Multipart uploads use the correct fields and boundary handling.
- [ ] Oversized and unsupported files are rejected.
- [ ] Review creation follows the asynchronous response contract.
- [ ] Polling stops on terminal review states.
- [ ] Retrying a review request does not create duplicate work.
- [ ] Listing versions and moderation states render correctly.
- [ ] Deletion hides content immediately after acceptance.
- [ ] Deletion completion is shown only after backend confirmation.
- [ ] Errors do not reveal sensitive server details.
- [ ] No privileged keys appear in browser bundles or network requests.

## 16. Definition of done

Frontend–Backend integration is complete when request and response schemas match `API_CONTRACT.md`, authentication and error handling are consistent, asynchronous workflows work end to end, and the critical security and lifecycle tests pass.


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
