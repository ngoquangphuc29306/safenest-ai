# SAFENEST AI — Decision Log

**Version:** 1.0  
**Status:** Baseline for MVP implementation  
**Last reviewed:** 2026-10-27 (D-16; earlier decisions retain their existing scope)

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

## D-15 — Three-Tier Schema Architecture, Approved Output Limits, and Zero-Trust AI Output Boundary

**Decision:** The contract-review data models and verification boundaries are strictly standardized across three tiers:
1. `ContractReviewResponse`: HTTP polling and delivery envelope containing `review_id`, `contract_id`, `status`, `error_code`, timestamps, and the report payload.
2. `ContractReviewReport`: Authoritative validated analysis report persisted in `contract_reviews.result_json` (JSONB).
3. `LLMCandidateReport` / `LLMCandidateFinding`: Untrusted candidate generation schema used exclusively for LLM structured output.

The Backend Worker is the sole authoritative producer of system identifiers (`review_id`, `finding_id`), quote verification assessment (`quote_status`), legal references resolved against active database records (`legal_documents` where `legal_status = 'verified_active'`), and lifecycle status. The LLM has zero authority to mark quotes as verified or mint legal references.

**Approved Project Contract Limits:**
- Report-level: Maximum 30 findings per contract review; document summary 10–1,000 characters; overall report summary 20–1,500 characters.
- Finding-level: Finding title 5–200 characters; explanation 20–2,000 characters; maximum 5 legal references; maximum 5 questions; maximum 5 suggested actions.
- Item-level: Each question or suggested action maximum 300 characters; quoted contract text maximum 1,000 characters.

**Finding Count Enforcement and LLM Regeneration Policy (Approved in this Task):**
- The LLM prompt must direct the model to generate at most 30 findings, prioritizing the highest-risk clauses.
- The backend must validate finding count before accepting any candidate report.
- If candidate output exceeds 30 findings, the backend must reject the candidate and trigger regeneration at most once (max 1 retry), with an explicit instruction to stay within the 30-finding ceiling.
- Automated truncation or silent dropping of findings according to LLM-suggested severity is strictly prohibited.
- If the regenerated candidate still exceeds 30 findings, the candidate must not be saved to `contract_reviews.result_json`.
- When the permitted regeneration retry is exhausted, use `failed` / `SCHEMA_VALIDATION_FAILED`, with `report=null` and no invalid-candidate persistence, as specified by this decision's Report Nullability and Error Code Matrix below.

**Overall Risk Level Semantics:**
- `overall_risk_level` enum contains exactly: `high`, `medium`, `low`, `undetermined`.
- `undetermined` is mandatory when available evidence is insufficient to assess overall risk reliably.
- `input_quality="degraded"` does not automatically force `overall_risk_level="undetermined"` if the remaining text provides sufficient necessary evidence.
- Similarly, the presence of a limitation or a blurred scan page does not automatically force `undetermined`; its impact on evidence must be evaluated.
- A contract must never default to `low` merely because information is missing or the document cannot be assessed adequately.
- Finding severity (`high`, `medium`, `low`, `informational`) is strictly separate from overall risk level.

**Quote Verification Invariant:**
- `verified`: Quote matches source text without discrepancies that alter legal meaning. String similarity ($\ge 90\%$) is a search heuristic only, not proof of quote verification. Substantive discrepancies in monetary amounts, dates, party names, or negation (e.g., "không", "chưa") strictly disqualify a quote from `verified`.
- `uncertain`: Quote cannot be verified with certainty due to noisy/degraded OCR or ambiguous text. The system must not assign `unavailable` merely because OCR quality is too poor to locate the quote.
- `unavailable`: The clause or subject matter is definitively absent from retrievable contract text after checking. When `quote_status == "unavailable"`, quote `text` must be `null` or empty string `""`.

**Report Nullability and Error Code Matrix:**
- When review status is `queued`, `processing`, `failed`, `cancelled`, or unreadable `needs_attention`, the API `report` payload is `null`.
- When review status is `completed` or degraded `needs_attention` with a usable partial analysis, the API `report` payload is non-null.
- Unreadable `needs_attention` uses `error_code="DOCUMENT_UNREADABLE"`.
- If LLM candidate validation still fails after the permitted regeneration retry, the review transitions to `failed`, uses `error_code="SCHEMA_VALIDATION_FAILED"`, returns `report=null`, and does not persist the invalid candidate.
- Standardized error codes for `failed` are `SCHEMA_VALIDATION_FAILED`, `LLM_TIMEOUT`, and `PIPELINE_ERROR`. The standardized code for `cancelled` is `REVIEW_CANCELLED`.
- Application-level error identifiers are distinct from HTTP status codes.

**Rationale for Schema Failure Classification:**
Exhausting the permitted LLM regeneration retry is treated as an unrecoverable technical processing failure, not as an input-quality issue requiring user attention. The system must not ask users to split their contracts solely because the LLM produced an invalid candidate.

**Deletion Read-Blocking Invariant:**
- Immediate read-blocking takes effect immediately upon deletion acceptance (`GET /contracts/{contract_id}` and `GET /reviews/{review_id}` return 404 / `RESOURCE_NOT_ACCESSIBLE`), independent of physical cleanup timing. Workers must re-check deletion state before persisting results.

**Reason:** Eliminate structural and naming conflicts between database columns and JSON payloads; enforce strict zero-trust boundary against LLM hallucinations; provide deterministic nullability contracts and bounded memory/execution guarantees for frontend integration and automated QA.

## D-16 — Vietnamese legal embeddings

**Decision confirmed by the user in the task on 2026-10-27:**
- Model ID: `bkai-foundation-models/vietnamese-bi-encoder`.
- Embedding dimension: 768.
- Vector storage: PostgreSQL + pgvector on Supabase.
- Purpose: semantic retrieval of shared Vietnamese public-law passages for RAG.

This supersedes the `dangvantuan/vietnamese-embedding` baseline previously in SYSTEM_ARCHITECTURE.
The historical README name `dek21` has no unambiguous model ID/revision in this repo. Preserve this note;
do not treat that name as an alias of BKAI or claim its origin has been resolved. Any external existing vectors
must be inventoried and re-embedded before switching pipelines; no such remote inventory was performed.

**Verified model requirement:** direct Sentence-Transformers usage requires word-segmented Vietnamese input;
the model card specifies 768 dimensions, mean pooling and a 256-token maximum sequence configuration.
Source: [publisher model card](https://huggingface.co/bkai-foundation-models/vietnamese-bi-encoder).

**Not yet approved:** pinned model revision, segmenter/version, preprocessing/token counting/chunking rules,
corpus release and legal verification process, normalization/cosine/hybrid tuning, ingestion identity/grants,
and the concrete schema/permission lifecycle. These are proposals in
[LEGAL_VECTOR_STORAGE.md](../backend/LEGAL_VECTOR_STORAGE.md) and the local **0003 draft**, not a deployment decision.
No OCR, LLM, retrieval endpoint or worker implementation is authorized by this decision.
