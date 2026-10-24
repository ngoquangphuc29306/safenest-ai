# SAFENEST AI — Data Retention and Deletion Policy

**Version:** 1.1  
**Status:** MVP baseline — legal and operational review required

## 1. Purpose

Define how SAFENEST AI protects sensitive files, limits access, deletes derived data, and avoids reintroducing deleted data during recovery.

This document defines product behavior, not a legal opinion on mandatory retention periods. Applicable legal requirements and provider configurations must be verified before release.

## 2. Data classes

### Public data
Approved public listing fields, public-version images, and intentionally published amenities/cost disclosures.

### Account data
User profile, role assignments, consent timestamps, and account metadata.

### Restricted verification data
Identity documents, rental verification documents, reviewer notes, and decisions.

### Restricted contract data
Original contracts, extracted text, OCR output, AI prompts/responses when explicitly retained, findings, embeddings, and intermediate files.

### Operational records
Job state, safe error codes, audit events, deletion requests, and aggregate metrics.

## 3. Access controls

- Use private Storage buckets for verification documents and contracts.
- Generate storage paths on the server.
- Check ownership and role before issuing signed download URLs.
- Do not expose service keys or AI-provider secrets in frontend code.
- Do not log contract contents, identity documents, access tokens, or secrets.
- Admin support access does not include contract contents by default.
- Exceptional access requires a documented purpose, authorized approval, minimal scope, and an audit trail.

## 4. Contract deletion lifecycle

### Stage 1 — Acceptance
When an authorized owner requests deletion:
- Create a deletion request (`data_deletion_requests`).
- Mark the contract `deletion_requested`.
- Block normal reads/downloads immediately; any API call to `GET /contracts/{contract_id}` or `GET /reviews/{review_id}` immediately returns 404 / `RESOURCE_NOT_ACCESSIBLE`, blocking access to `contract_reviews.result_json`. Immediate read-blocking takes effect immediately upon acceptance, independent of when physical background cleanup completes.
- Reject new review creation.
- Cancel or obsolete queued jobs.

### Stage 2 — Processing
- Mark the contract as `deleting`.
- Remove the original contract file from private Supabase Storage.
- Purge raw extracted PDF text, OCR outputs, and extraction records in `contract_extractions` and private storage paths.
- Purge stored AI reports (`contract_reviews.result_json`) and all associated review records in `contract_reviews` according to established retention procedures, without assuming unapproved database cascade behaviors.
- Remove derived embeddings, temporary cache files, and intermediate analysis copies.
- Workers must re-check contract deletion state immediately before persisting results to avoid recreating data after deletion acceptance.
- Retry transient storage/database failures with bounded retries and operational alerts.

### Stage 3 — Completion
Mark the request completed only after all required system-controlled components are processed successfully. Preserve only minimal deletion/audit metadata necessary to demonstrate that the workflow ran, without retaining deleted content.

If deletion cannot complete, expose a safe failure state and continue controlled retries or escalation. Do not report success prematurely.

### Cancellation
Once accepted, deletion cannot be cancelled through the MVP API.

## 5. Retention exceptions

An exception may be applied only when a verified legal or operational basis requires specific data to be retained.

Record:
- The basis and scope.
- The data elements retained.
- The authorized approver.
- The retention end date or review date.
- Access restrictions.
- The deletion plan once the exception ends.

Do not use a broad exception to retain an entire contract when only limited metadata is required.

## 6. Backups and recovery

Before production use:
- Document Supabase database and Storage backup behavior.
- Confirm actual backup retention settings and provider deletion guarantees.
- Define how the deletion ledger is reconciled after restore.
- Test restoring a backup containing a previously deleted contract.
- Ensure restore procedures reapply deletion tombstones before exposing restored data.
- Document residual backup retention and the time after which deleted content is no longer recoverable from retained backups.

The 30-day removal target is an internal operational objective pending confirmation that infrastructure settings can meet it. It is not a claim that every backup copy is physically erased within 30 days.

## 7. Derived data and providers

- Embeddings are derived sensitive data and are covered by deletion.
- OCR and LLM providers must be reviewed for data handling, retention, training use, and regional processing where applicable.
- Avoid sending unnecessary personal information to external providers.
- Provider-side copies must be handled according to the verified provider contract and configuration.
- Keep provider/model identifiers in operational metadata where needed, but do not log secrets.

## 8. Audit and logs

Audit records may retain actor, action, resource type, timestamps, reason, and outcome. They must not contain raw contract text, identity-document contents, or unnecessary sensitive data.

Audit retention duration must be configured after legal and operational review.

## 9. Release checklist

- [ ] Private Storage access verified.
- [ ] Cross-user access tests pass.
- [ ] Deletion blocks access immediately.
- [ ] Running worker cannot persist after deletion.
- [ ] Original and derived data are removed.
- [ ] Retry and failure recovery are tested.
- [ ] Backup restore cannot silently resurrect deleted data.
- [ ] Retention exceptions require approval and expiry/review dates.
- [ ] Provider data-handling settings verified.
- [ ] Legal review completed for retention, privacy notices, and applicable obligations.