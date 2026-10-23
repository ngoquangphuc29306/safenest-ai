# SAFENEST AI — Decision Log

**Version:** 1.0  
**Status:** Baseline for MVP implementation  
**Last reviewed:** 2026-10-23

This document is the single source of truth for cross-document architectural and business decisions. PRD, database schema, API contract, AI interface, and acceptance criteria must conform to it.

## D-01 — Listing visibility is independent from admin blocking

**Decision:** Store landlord-controlled visibility separately from emergency admin blocking.

A listing is publicly visible only when:
- Its landlord visibility is `visible`.
- It is not blocked by an administrator.
- It has a current approved public version.
- It satisfies all other publication rules.

A landlord cannot remove an admin block. Only an authorized admin may clear it, with an audit record.

**Reason:** Prevent accidental exposure of content subject to moderation or safety restrictions.

## D-02 — Approved listing versions are immutable

**Decision:** Every submitted version contains a snapshot of listing content, images, and cost disclosures. Editing approved content requires a new version.

The previous approved version remains public while a new version awaits review, unless the listing is hidden or blocked.

Publishing a new version and updating the public-version pointer must be atomic.

**Reason:** Prevent changes to public information from bypassing moderation.

## D-03 — Verification processes are independent

**Decision:** Keep separate states and records for:
1. Landlord identity verification.
2. Rental-document verification for a specific listing.
3. Listing content moderation.

One process must never automatically imply completion of another.

A maximum of three submissions applies to each verification case. An admin reopening a case does not reset its submission counter.

## D-04 — Contract deletion has one canonical endpoint

**Decision:** Use `DELETE /api/v1/contracts/{contract_id}` to request deletion.

The request returns `202 Accepted` once accepted for processing. A separate deletion-request endpoint exposes progress.

Once accepted, a deletion request cannot be cancelled through the MVP API. Access is blocked immediately, and all associated source and derived data are scheduled for deletion.

Any retention exception requires a documented legal or operational basis, limited scope, an expiry/review date, and an authorized approver.

## D-05 — Review status and worker-job status are separate

**Decision:** `contract_reviews` represents the user-facing analysis lifecycle. `review_jobs` represents execution and retry lifecycle.

Workers claim jobs atomically. A worker must not hold a database row lock while waiting for an external AI/OCR service.

Workers must re-check deletion and cancellation state before persisting derived results.

## D-06 — Backend authorization is mandatory

**Decision:** Every protected endpoint checks authenticated identity, role, ownership, and resource state on the backend.

A user may have both `tenant` and `landlord` roles. Users cannot grant themselves `admin`.

If the backend uses a privileged Supabase service key, it must enforce authorization explicitly because the key may bypass RLS.

## D-07 — AI output is versioned and validated

**Decision:** AI output conforms to the versioned schema in `AI_INTERFACE_CONTRACT.md`. Backend validation is mandatory even when the LLM claims structured output.

Legal references may only be returned when supported by the versioned legal corpus and validated against retrieved source metadata.

The product provides informational risk analysis, not a definitive legal opinion.

## D-08 — Idempotency prevents duplicate review creation

**Decision:** A repeated request with the same user, idempotency key, resource type, and request fingerprint returns the existing result or current state.

Reusing the same key with a different fingerprint returns `409 Conflict`.

An HTTP retry must not implicitly start a second analysis.

## D-09 — Cost disclosure distinguishes unknown from zero

**Decision:** Each cost disclosure uses `specified`, `unknown`, or `not_applicable`.

`unknown` is never displayed or filtered as zero. Monetary amounts use a documented VND representation and validation rules.

## D-10 — Deletion includes derived data and recovery controls

**Decision:** Deletion covers the uploaded original, extracted text, OCR output, temporary files, embeddings, AI report, queued/running work, and associated cache copies under system control.

Backup retention and restoration must be documented and tested so deleted records are not silently reintroduced after restore.

The 30-day target in the retention policy is an operational objective, not a legal conclusion.

## D-11 — Contract contents are not available to admins by default

**Decision:** Routine admin moderation does not grant access to private contract contents. Exceptional access requires a defined purpose, authorization, minimal scope, and an audit trail.

## D-12 — Legal corpus publication is controlled

**Decision:** Engineering owns ingestion, metadata, versioning, and retrieval infrastructure. A designated legal reviewer or responsible subject-matter reviewer must verify source authenticity, effective status, and amendment history before publication.

Each report records the corpus version used.

## D-13 — MVP scope

Included:
- Authentication and roles.
- Room discovery and public listing details.
- Listing versioning and moderation.
- Independent verification workflows.
- Contract upload and asynchronous AI analysis.
- Review history, deletion, audit logs, and access controls.

Deferred:
- Payments and deposits.
- Realtime chat.
- Production-grade automated eKYC.
- Automated proof of property title or ownership.
- Native mobile application.
- Flood-risk mapping without validated data.

## D-14 — Conflict resolution

If another document conflicts with this log, this log takes precedence until an explicit decision update is approved. Implementation-specific details may extend these decisions but must not contradict them.