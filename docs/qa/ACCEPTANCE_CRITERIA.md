# SAFENEST AI — Acceptance Criteria

**Version:** 1.1  
**Status:** MVP baseline

All criteria must be verified by automated tests, documented manual tests, or both. A proposed performance target is not a measured result until tested in the specified environment.

## AC-AUTH — Authentication and authorization

- AC-AUTH-01: Unauthenticated requests to protected endpoints receive `401`.
- AC-AUTH-02: A user can hold both tenant and landlord roles.
- AC-AUTH-03: Attempts to self-assign admin through API requests or profile updates fail.
- AC-AUTH-04: User A cannot read, update, download, or delete User B's private resources by changing a UUID.
- AC-AUTH-05: Backend authorization remains effective when using a privileged Supabase server key.
- AC-AUTH-06: Routine admin moderation cannot access contract contents by default.

## AC-LIST — Listing publication and versioning

- AC-LIST-01: Public search returns only listings with a current approved public version, landlord visibility `visible`, and no admin block.
- AC-LIST-02: Public responses do not expose contact details, verification documents, private moderation notes, or contract content.
- AC-LIST-03: Editing an approved version is rejected; a new version is required.
- AC-LIST-04: Images and cost disclosures belong to a specific listing version.
- AC-LIST-05: A pending new version does not replace the currently approved public version.
- AC-LIST-06: Rejecting a new version does not remove the previous public version unless a separate visibility/block action requires it.
- AC-LIST-07: Public-version pointer updates are atomic and cannot point to another listing's version.
- AC-LIST-08: The database/service prevents publishing a non-approved version.
- AC-LIST-09: A landlord cannot clear an admin block by invoking the show endpoint.
- AC-LIST-10: Admin unblocking requires authorization and creates an audit record.
- AC-LIST-11: A `withdrawn` version cannot remain publicly referenced without an explicit valid publication transition.

## AC-COST — Cost disclosure

- AC-COST-01: `unknown` is displayed as unknown, never as zero.
- AC-COST-02: `not_applicable` is distinguishable from unknown.
- AC-COST-03: A specified monetary value is validated and represented exactly in VND.
- AC-COST-04: Rent filters use base rent and do not silently incorporate unrelated fees.

## AC-VER — Verification

- AC-VER-01: Identity verification, rental-document verification, and listing moderation have independent statuses.
- AC-VER-02: Rental-document verification belongs to a specific listing.
- AC-VER-03: A case cannot exceed three submissions.
- AC-VER-04: Reopening a case does not reset the submission counter.
- AC-VER-05: Rejection and request-for-information decisions include the required reason.
- AC-VER-06: Verification files are private and inaccessible to unauthorized users.
- AC-VER-07: Badges accurately reflect their corresponding completed workflow.

## AC-FILE — File upload

- AC-FILE-01: Valid PDF, JPEG, and PNG files up to 20 MiB can be accepted.
- AC-FILE-02: Files exceeding 20 MiB are rejected with `413`.
- AC-FILE-03: Unsupported or forged content types are rejected with `415` or an equivalent documented validation error.
- AC-FILE-04: Empty, malformed, or unprocessable files produce a safe, actionable result.
- AC-FILE-05: Client-supplied filename, MIME type, and storage path are not trusted.
- AC-FILE-06: Private file URLs are issued only after authorization.

## AC-AI — Review behavior and output

- AC-AI-01: Review creation is asynchronous and returns `202` when queued.
- AC-AI-02: Same idempotency key and fingerprint returns the same review.
- AC-AI-03: Same key with a different fingerprint returns `409`.
- AC-AI-04: Retrying a completed HTTP request does not start another analysis.
- AC-AI-05: Review status and job status are stored and transitioned independently.
- AC-AI-06: The backend rejects output with an unsupported schema version, invalid enum, unexpected extra fields (`extra="forbid"`), mismatched review ID, or invalid source reference.
- AC-AI-07: Every verified legal reference maps to an actual active corpus document (`legal_documents.legal_status = 'verified_active'`) and valid clause metadata.
- AC-AI-08: Unsupported legal references and fabricated quotations are not displayed as verified facts. When `quote_status == "unavailable"`, quote `text` is strictly null or empty string `""`.
- AC-AI-09: Low-quality OCR is surfaced as degraded/unreadable input or `needs_attention`.
- AC-AI-10: Missing legal retrieval results produce an explicit limitation, not a fabricated citation.
- AC-AI-11: Reports do not claim a definitive legal conclusion.
- AC-AI-12: Provider/model identifiers and corpus version can be traced for each report.
- AC-AI-13: Provider errors, rate limits, schema failures, and permanent input errors follow the documented retry classification.
- AC-AI-14: Three-Tier schema separation and status-nullability invariant: `ContractReviewResponse.report` is strictly `null` for `queued`, `processing`, `failed`, `cancelled`, and unreadable `needs_attention` (with `error_code="DOCUMENT_UNREADABLE"`); it is strictly non-null for `completed` and degraded `needs_attention` (with `input_quality="degraded"` and `overall_risk_level` evaluated from available evidence).
- AC-AI-15: Quote verification and status distinctions: A string-similarity match score (e.g., $\ge 90\%$) serves solely as a retrieval heuristic; any substantive discrepancy involving monetary amounts, dates, party names, negation qualifiers (e.g., 'không', 'chưa'), or meaning-altering text strictly prevents `quote_status="verified"` and requires `uncertain`. Noisy or degraded OCR must be marked `uncertain`; the system must not assign `unavailable` solely because OCR quality is inadequate. When `quote_status == "unavailable"`, the clause is confirmed absent from retrievable text after proper check, and quote `text` is strictly `null` or empty string `""`.
- AC-AI-16: Approved output limits and finding count retry enforcement: The backend validation engine strictly rejects candidate output violating approved contract limits (max 30 findings, `document_summary` 10–1,000 chars, `overall_assessment.summary` 20–1,500 chars, title 5–200 chars, explanation 20–2,000 chars, max 5 legal refs, max 5 questions, max 5 actions, each question/action max 300 chars, quote text max 1,000 chars). If candidate findings count exceeds 30, the backend rejects the candidate and triggers regeneration at most once (max 1 retry) with an explicit ceiling directive. The backend never automatically truncates or drops findings by severity. If the regenerated candidate still exceeds 30 findings, it is not persisted to `contract_reviews.result_json`.
- AC-AI-17: Overall risk level evaluation: `overall_risk_level` strictly belongs to enum `{high, medium, low, undetermined}`. When available evidence is insufficient to determine risk reliably, `overall_risk_level` must be `undetermined`, following Decision Log D-15. Degraded quality or isolated limitations (e.g., a blurred signature page) do not automatically force `undetermined` if the remaining text provides sufficient necessary evidence. An unreadable review has no report according to the nullability matrix; the system never defaults to `low` merely because information is missing.
- AC-AI-18: Schema validation retry exhaustion: If an LLM candidate violates the approved schema or output limits, the backend rejects it and requests at most one regeneration. If the regenerated candidate remains invalid, the review transitions to `failed`, returns `error_code="SCHEMA_VALIDATION_FAILED"` with `report=null`, and does not persist the invalid candidate in `contract_reviews.result_json`.
- AC-API-01: Error code consistency: Review error codes conform to the API contract. `DOCUMENT_UNREADABLE` is used for unreadable `needs_attention`; `SCHEMA_VALIDATION_FAILED`, `LLM_TIMEOUT`, and `PIPELINE_ERROR` are standardized codes for `failed`; `REVIEW_CANCELLED` is used for `cancelled`. Application error codes are not confused with HTTP status codes.


## AC-JOB — Worker reliability

- AC-JOB-01: Two workers cannot claim and execute the same job concurrently under normal operation.
- AC-JOB-02: External AI calls do not occur while a database row lock is held.
- AC-JOB-03: A worker crash leaves a recoverable job state after lease expiry.
- AC-JOB-04: Retries are bounded and permanent errors are not retried indefinitely.
- AC-JOB-05: A worker checks cancellation/deletion state before persisting extracted text, embeddings, or reports.
- AC-JOB-06: Terminal failures expose safe error codes without sensitive contents.

## AC-DEL — Deletion and retention

- AC-DEL-01: Only the owner or another explicitly authorized principal can request deletion.
- AC-DEL-02: Once deletion is accepted, normal access is blocked immediately; any subsequent API call to `GET /contracts/{contract_id}` or `GET /reviews/{review_id}` immediately returns 404 / `RESOURCE_NOT_ACCESSIBLE` before physical cleanup completes.
- AC-DEL-03: New reviews are rejected after deletion acceptance.
- AC-DEL-04: A running worker cannot persist new derived output after deletion is accepted.
- AC-DEL-05: Successful deletion covers the original, extracted text, OCR output, embeddings, reports, intermediate files, and controlled cache copies.
- AC-DEL-06: The API reports deletion completion only after all required steps succeed or a formally approved retention exception is recorded.
- AC-DEL-07: Failures are retried or escalated and are not silently marked complete.
- AC-DEL-08: Accepted deletion cannot be cancelled through the MVP API.
- AC-DEL-09: Backup restore procedures do not silently resurrect deleted content.
- AC-DEL-10: Retention exceptions include basis, scope, approver, and expiry/review date.

## AC-SEC — Privacy and audit

- AC-SEC-01: Routine logs contain no raw contract text, access tokens, secrets, or unnecessary personal data.
- AC-SEC-02: Administrative moderation, emergency blocking, verification decisions, and exceptional access are audited.
- AC-SEC-03: Private documents cannot be retrieved from public endpoints.
- AC-SEC-04: Signed file URLs are short-lived and issued only after ownership/permission checks.

## AC-PERF — Performance and quality evaluation

Initial targets for the documented demo environment:
- Search p95 below 2 seconds with a defined dataset and test setup.
- Test with at least 10 simulated concurrent users.
- Evaluate at least 20–30 anonymized or synthetic Vietnamese contracts.
- Report extraction accuracy, quote traceability, citation validity, schema-valid rate, latency, and provider failure rate.

Record the environment, dataset size, methodology, and actual measurements. Do not present these targets as achieved results without evidence.

## Definition of Done

A feature is complete only when:
1. Business rules are implemented server-side.
2. Database constraints and migrations are tested.
3. API schemas and errors are documented.
4. Positive and negative authorization cases pass.
5. Relevant acceptance criteria pass.
6. Logs and errors avoid exposing sensitive information.
7. Failure, retry, and recovery paths are tested where applicable.
8. Documentation is updated to match actual implementation.
