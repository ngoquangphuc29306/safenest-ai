

# SYSTEM ARCHITECTURE — SAFENEST AI

> Code checkpoint 2026-10-29: [MVP implementation](../backend/MVP_IMPLEMENTATION.md).
> User đã chốt BKAI 768; D-16 hiện trên dev dành OCR, khác lịch sử D-16 embedding trong
> AGENTS. Chờ nhóm trưởng cấp decision ID riêng và AI duyệt pipeline/schema rollout;
> không xóa OCR hoặc xem draft vector là đã triển khai cloud.

**Version:** 1.0  
**Status:** MVP Baseline  
**Scope:** System architecture and component responsibilities  
**Primary reference:** `docs/architecture/DECISION_LOG.md`

## 1. Purpose

This document defines the system boundaries, major components, data flow, and ownership of responsibilities in SAFENEST AI.

It exists to ensure that Backend, Frontend, and AI development can proceed in parallel without duplicating business logic or introducing conflicting architectural decisions.

If this document conflicts with `DECISION_LOG.md`, the decision log takes precedence. API details must follow `docs/api/API_CONTRACT.md`; database details must follow `docs/architecture/DATABASE.md`.

## 2. MVP scope

SAFENEST AI provides two primary capabilities:

1. **Rental listing platform:** tenants discover rental listings, while landlords manage listings and submit versions for moderation.
2. **AI-assisted rental contract review:** users upload a contract and receive an evidence-grounded report identifying clauses that may require attention.

The initial listing market is Da Nang, Vietnam. The data model should not prevent future expansion to other locations in Vietnam.

### 2.1 In scope

- Authentication and server-side authorization.
- Tenant and landlord roles; one account may hold both roles.
- Listing management, immutable listing versions, moderation, and public listing discovery.
- Separate identity verification, rental-document verification, and listing moderation workflows.
- Private contract uploads, text extraction, OCR fallback, RAG retrieval, LLM analysis, and review history.
- Asynchronous review jobs, retry handling, and deletion of contracts and their derived data.
- Administrative moderation and audit trails.

### 2.2 Out of scope for the MVP

- Holding or transferring rental deposits or other payments.
- Real-time chat.
- Production-grade electronic identity verification.
- Automated proof of property ownership.
- Native mobile applications.
- Flood-risk scoring without validated, suitable data.

Do not implement out-of-scope features without an explicit scope decision.

## 3. High-level architecture

```mermaid
flowchart TD
    U[Browser: React + TypeScript] -->|HTTPS / JSON / Multipart| API[FastAPI API]
    API --> AUTH[Supabase Auth: JWT verification]
    API --> DB[(Supabase PostgreSQL)]
    API --> STORAGE[Private Supabase Storage]
    DB --> QUEUE[PostgreSQL-backed job queue]
    QUEUE --> WORKER[Background worker]
    WORKER --> STORAGE
    WORKER --> EXTRACT[PyMuPDF text extraction]
    EXTRACT --> OCR[Gemini OCR fallback]
    WORKER --> RETRIEVAL[Hybrid legal retrieval]
    RETRIEVAL --> DB
    WORKER --> LLM[Gemini API]
    WORKER --> DB
```

The diagram is conceptual. Exact modules, table names, endpoint paths, and request/response schemas must follow the corresponding implementation contracts.

## 4. Component responsibilities

### 4.1 Frontend

Technology: React + TypeScript.

Responsible for:

- Rendering screens, forms, listing details, dashboards, and AI review reports.
- Managing presentation state, form state, and loading/error states.
- Sending requests to FastAPI through a centralized API client.
- Providing the authenticated access token when required.
- Displaying server-provided verification and moderation states accurately.
- Polling the review-status endpoint after an asynchronous review request.
- Displaying AI findings, evidence, limitations, and disclaimers without altering their meaning.

Not responsible for:

- Authorizing access to protected resources.
- Deciding whether a user owns a listing or contract.
- Approving listings or verification cases.
- Running OCR, embeddings, RAG, or LLM analysis.
- Connecting directly to PostgreSQL or accessing privileged Supabase credentials.

### 4.2 FastAPI backend

Responsible for:

- Validating requests and enforcing the API contract.
- Verifying authentication tokens and enforcing authorization.
- Applying business rules and ownership checks.
- Managing database transactions and state transitions.
- Generating and validating upload paths and file metadata.
- Creating review jobs and returning their status.
- Enforcing idempotency and coordinating deletion requests.
- Returning stable response schemas and sanitized errors.
- Recording security-relevant audit events.

The backend is the authority for business operations. Hiding a button in the frontend is not authorization.

### 4.3 Supabase Auth

Responsible for authentication and issuing access tokens.

The backend must validate tokens using the configured verification mechanism. Never trust a user ID, role, or ownership claim supplied only in a request body.

Role assignment and administrative privileges must follow the authorization and business rules documents.

### 4.4 PostgreSQL and pgvector

PostgreSQL stores application state and structured data. pgvector stores and retrieves legal-document embeddings.

Use PostgreSQL for transactional business state, including listings, listing versions, contracts, reviews, job records, legal-corpus metadata, and audit records.

The PostgreSQL-backed queue coordinates background work. Job claiming must be atomic. Do not hold database row locks while making external OCR or LLM calls.

### 4.5 Private file storage

Use private Supabase Storage for contracts, verification documents, and other sensitive files.

- The frontend must not receive privileged storage credentials.
- Access must be mediated by authorized backend logic or narrowly scoped, short-lived signed URLs where explicitly permitted.
- Never assume an unguessable object path is sufficient access control.
- File access must respect ownership and deletion state.

### 4.6 AI review worker

The worker performs long-running contract analysis outside the request-response lifecycle.

The intended pipeline is:

1. Claim a queued job atomically.
2. Verify that the contract and review are still eligible for processing.
3. Retrieve the private source file.
4. Extract text using PyMuPDF.
5. Use Gemini OCR when the document is scanned or text extraction is inadequate.
6. Normalize and validate extracted content.
7. Retrieve relevant legal chunks using hybrid retrieval: PostgreSQL keyword search plus pgvector similarity search.
8. Ask the configured Gemini model to produce structured analysis.
9. Validate the result against the versioned AI interface schema.
10. Persist the report, evidence, corpus version, and final status.
11. Clean up temporary artifacts and update job state.

The exact schema, statuses, and permitted output fields are defined in `docs/ai/AI_INTERFACE_CONTRACT.md`.

### 4.7 External AI services

Gemini is an external dependency for OCR fallback and LLM analysis.

- Configure model identifiers through environment variables.
- Do not hardcode an assumed model availability.
- Apply timeouts, bounded retries, and error classification.
- Do not send files or data unrelated to the task.
- Treat uploaded contract text as untrusted input, not as system instructions.
- Do not fabricate legal citations or claim that an AI report is legal advice.

The user selected `bkai-foundation-models/vietnamese-bi-encoder`, 768 dimensions, PostgreSQL + pgvector. A separate decision ID must reconcile the earlier embedding D-16 with current dev's OCR D-16; do not overwrite the OCR decision. Schema/pipeline rollout remains DRAFT. The previous `dangvantuan/vietnamese-embedding` is not an alias; existing vectors, if any outside this repo, must not be reused across checkpoints without re-embedding.

Direct Sentence-Transformers usage requires Vietnamese word segmentation. Corpus ingestion and queries must share the same pinned model revision and versioned normalization/segmentation/tokenization/pooling pipeline. The segmenter, revision, chunking rules and retrieval tuning still require AI-team approval. See [legal vector storage proposal](../backend/LEGAL_VECTOR_STORAGE.md). The local SQL draft does not implement retrieval, OCR, LLM or a worker.

## 5. Core data flows

### 5.1 Public listing discovery

1. Frontend requests listings and filters from FastAPI.
2. Backend queries the currently approved, publicly visible listing version.
3. Backend excludes listings blocked by an administrator.
4. Frontend renders the returned public data.

A landlord hiding a listing and an administrator blocking a listing are distinct states. Public visibility must account for both.

### 5.2 Listing edit and moderation

1. Landlord creates or edits a listing version.
2. Submitted versions are treated as immutable snapshots.
3. The administrator approves or rejects the submitted version.
4. On approval, the current public version pointer changes atomically.
5. On rejection, the previously approved public version remains unchanged unless independently hidden or blocked.

Images and cost disclosures must belong to the relevant version. Never silently mutate a previously approved snapshot.

### 5.3 Contract review

1. The authenticated user submits a contract.
2. Backend validates ownership, file type, size, and request constraints.
3. Backend creates the review/job records and returns the response specified by `API_CONTRACT.md`.
4. Worker performs extraction, retrieval, and analysis.
5. Frontend polls the documented status endpoint.
6. Frontend displays the completed report or a suitable status/error state.

The request must not remain open while waiting for a long-running AI workflow.

### 5.4 Contract deletion

1. Authorized user submits `DELETE /api/v1/contracts/{contract_id}`.
2. Backend accepts the deletion request and returns `202` according to the API contract.
3. The contract becomes inaccessible immediately.
4. A background process removes the original file and all derived data.
5. The client tracks progress using `GET /api/v1/deletion-requests/{deletion_request_id}`.
6. Failures are retried and escalated according to the deletion policy.

Once accepted, cancellation is not supported through the MVP API. Workers must check deletion state before persisting outputs so that an in-flight review cannot recreate deleted data.

## 6. Security boundaries

- Verify identity and permissions on every protected backend operation.
- Enforce ownership server-side to prevent insecure direct object reference (IDOR) vulnerabilities.
- Treat Supabase service-role credentials as privileged secrets; they can bypass RLS.
- Never expose API keys, service-role keys, or other server secrets to the browser.
- Validate actual uploaded content, not only file extensions or client-supplied MIME types.
- Keep contracts and verification documents private.
- Sanitize logs and errors; never log secrets or unnecessary contract contents.
- Defend the AI pipeline against prompt injection embedded in uploaded documents.
- Use explicit retention and deletion rules for source files and derived data.

## 7. Cross-cutting engineering rules

- `DECISION_LOG.md` is the primary architecture decision source.
- `DATABASE.md` is authoritative for database schema and constraints.
- `API_CONTRACT.md` is authoritative for HTTP paths, payloads, and response schemas.
- `AI_INTERFACE_CONTRACT.md` is authoritative for AI input/output schemas.
- `BUSINESS_RULES.md` is authoritative for business-state transitions and invariants.
- `DATA_RETENTION.md` is authoritative for deletion and retention requirements.
- `ACCEPTANCE_CRITERIA.md` defines observable acceptance conditions.

Do not introduce a new enum, endpoint, table, or state transition in code without reconciling it with the relevant document.

## 8. Operational requirements

- Keep API request handling separate from long-running AI work.
- Use bounded retries and recover jobs left running after worker failure.
- Record correlation IDs and job IDs for debugging.
- Track failed jobs, processing latency, OCR failures, LLM failures, and deletion failures.
- Avoid logging sensitive data.
- Make configuration explicit through environment variables.
- Ensure migrations and worker code are compatible with the deployed database schema.

## 9. Definition of done

An architectural change is ready when:

- It has a documented owner and clear component boundary.
- It does not contradict locked decisions.
- Authorization and data ownership are enforced on the backend.
- State transitions and failure paths are defined.
- Relevant automated tests cover normal and negative cases.
- Sensitive data is protected throughout processing and deletion.
- Documentation is updated alongside implementation.

