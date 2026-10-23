# SAFENEST AI — User Flows

**Version:** 1.2  
**Status:** MVP baseline

## FLOW-AUTH-01 — Sign in

1. User signs in with email/password or configured Google OAuth.
2. Backend verifies the identity.
3. The application loads the user's server-authorized roles.
4. A user may switch between tenant and landlord experiences if both roles are assigned.
5. Admin access is available only to provisioned administrators.

Failure states: invalid credentials, expired session, OAuth configuration error, or unavailable authentication service.

## FLOW-AUTH-02 — Role and ownership enforcement

1. User requests a protected action.
2. Backend authenticates the caller.
3. Backend checks the required role, ownership, consent, and resource state.
4. The action is allowed or rejected with a safe error.

Changing an identifier in a URL or request body must never grant access to another user's resources.

## FLOW-ROOM-01 — Search and view a room

1. User searches or applies filters.
2. API returns only publicly visible listings and their current approved versions.
3. User opens a listing and reviews disclosed rent, deposit, fees, location, amenities, and availability.
4. Unknown fees appear as “Chưa có thông tin” or equivalent, never as zero.
5. Private documents and internal moderation details remain hidden.

## FLOW-CONTACT-01 — Reveal landlord contact details

1. User signs in.
2. Backend verifies that the landlord has valid consent to disclose the contact details.
3. Rate-limit check runs.
4. If allowed, the API returns permitted contact fields.
5. If blocked, the API returns a safe rate-limit response and retry guidance.

Public listing responses never include contact details by default.

## FLOW-LIST-01 — Create and submit a listing

1. Landlord creates a draft.
2. Landlord enters listing details, costs, amenities, and images.
3. Backend validates data and associates all images/costs with the draft version.
4. Landlord submits the version.
5. The version becomes immutable and enters `pending_review`.
6. The existing approved public version, if any, remains public unless independently hidden or blocked.

## FLOW-LIST-02 — Moderate a version

1. Admin opens the moderation queue.
2. Admin reviews the submitted version.
3. Admin approves, rejects, or requests more information with an appropriate reason.
4. On approval, the backend atomically sets the version to `approved` and updates the public-version pointer if publication is permitted.
5. On rejection, the prior public version remains unchanged.
6. Every decision is audited.

## FLOW-LIST-03 — Hide, show, or emergency-block

- Landlord hide sets `landlord_visibility = hidden`.
- Landlord show sets `landlord_visibility = visible` but cannot clear an admin block.
- Admin emergency hide sets the independent admin block and records actor, time, and reason.
- Admin emergency unhide clears only the admin block after authorization and audit logging.
- A listing becomes public only when all publication conditions are satisfied.

## FLOW-VER-01 — Submit verification documents

1. Landlord starts the relevant identity or rental-document verification case.
2. Rental-document verification is linked to a specific listing.
3. User uploads files to private storage.
4. Backend validates ownership, size, and content type.
5. User submits the case.
6. Submission count increments; maximum is three per case.
7. Admin reviews and records a decision.
8. Reopening a case does not reset the submission counter.

Identity verification, rental-document verification, and listing moderation produce separate statuses and badges.

## FLOW-AI-01 — Upload and review a contract

1. User uploads a PDF, JPEG, or PNG no larger than 20 MiB.
2. Backend validates the actual file and stores it privately.
3. User requests analysis with an idempotency key.
4. API creates or returns the existing review and responds asynchronously.
5. Worker claims the job atomically.
6. Worker checks deletion/cancellation state.
7. The system extracts PDF text; OCR is used when required.
8. Input quality is assessed.
9. Legal retrieval searches the versioned corpus.
10. The LLM generates structured candidate findings.
11. Backend validates schema, quotations, source identifiers, and legal metadata.
12. The report becomes `completed`, `needs_attention`, or `failed` as appropriate.
13. User polls the review endpoint to retrieve the result.

## FLOW-AI-02 — Poor input or unavailable sources

- If the file cannot be parsed, the user receives a safe failure or actionable file-quality status.
- If OCR quality is low, the report marks the input as degraded or unreadable.
- If legal retrieval is insufficient, the report explicitly states that a legal basis could not be verified.
- The system must not invent a quotation, legal provision, or source URL.
- A worker may complete successfully while the review result is `needs_attention`.

## FLOW-AI-03 — Retry and re-analysis

- A client retry with the same idempotency key and request fingerprint returns the existing review.
- The same key with a different fingerprint is rejected.
- Transient worker errors retry within the configured limit.
- A deliberate re-analysis is an explicit new request with a new review identity.

## FLOW-DEL-01 — Delete a contract

1. Owner requests deletion.
2. Backend checks ownership and records an accepted deletion request.
3. Access to the contract and report is blocked immediately.
4. New reviews are rejected.
5. Queued jobs are cancelled or marked obsolete.
6. Running workers check deletion state before storing output.
7. Deletion worker removes the original file, OCR/extraction data, embeddings, reports, intermediate files, and controlled cache copies.
8. Failures are retried and exposed as a safe deletion status.
9. Completion is recorded only when the required deletion steps are satisfied.
10. Backup restoration follows the deletion ledger to avoid resurrection.

Accepted deletion cannot be cancelled through the MVP API. Any legally justified retention exception is documented and limited to the necessary data.

## FLOW-ADMIN-01 — Admin safety operations

1. Admin authenticates with a provisioned role.
2. Admin views listing moderation or verification queues.
3. Admin performs an authorized action and supplies a reason when required.
4. Backend checks state transitions and permissions.
5. The action is audited.
6. Routine moderation does not grant default access to private contract contents.

## General failure handling

- Errors are safe and actionable.
- Sensitive contents and secrets are not included in logs.
- Repeated requests do not create duplicate resources.
- State transitions are enforced server-side and reflected in acceptance tests.