

# BACKEND GUIDE — SAFENEST AI

**Version:** 1.0  
**Status:** MVP Baseline  
**Stack:** Python, FastAPI, Pydantic, Supabase PostgreSQL

## 1. Purpose

This guide defines how backend code should be organized, validated, secured, tested, and maintained.

It does not replace the API contract, database specification, or business rules. Those documents define what the backend must do; this guide defines how to organize the implementation.

## 2. Core principles

1. Backend is the authoritative enforcement point for authorization and business rules.
2. HTTP handlers must remain thin.
3. Business logic must not be duplicated across route handlers.
4. Database transactions must protect important state transitions.
5. External AI calls must not run while holding database row locks.
6. Long-running review and deletion workflows must be asynchronous.
7. Errors must be stable, documented, and free of sensitive details.
8. Tests must cover unauthorized access and invalid state transitions, not only successful requests.

## 3. Recommended project structure

```text
backend/
├── app/
│   ├── main.py
│   ├── core/
│   │   ├── config.py
│   │   ├── security.py
│   │   ├── errors.py
│   │   └── logging.py
│   ├── api/
│   │   ├── deps.py
│   │   └── v1/
│   │       ├── router.py
│   │       └── endpoints/
│   ├── schemas/
│   ├── models/
│   ├── repositories/
│   ├── services/
│   ├── workers/
│   ├── integrations/
│   │   ├── supabase/
│   │   ├── storage/
│   │   └── ai/
│   └── tests/
├── migrations/
├── pyproject.toml
└── .env.example
```

This is a recommended logical layout, not a mandate to create empty files. Adapt filenames when necessary, but preserve the separation of concerns.

### 3.1 Responsibilities

- `api/endpoints/`: HTTP parsing, dependency injection, status codes, and response serialization.
- `schemas/`: Pydantic request and response models.
- `models/`: database-facing models or domain entities, depending on the selected persistence implementation.
- `repositories/`: data access and query construction.
- `services/`: business rules, authorization decisions, orchestration, and state transitions.
- `workers/`: asynchronous review and deletion processing.
- `integrations/`: external systems such as Supabase Storage and Gemini.
- `core/`: configuration, security primitives, shared exceptions, and logging.
- `migrations/`: versioned database schema changes.

Do not introduce an extra abstraction layer unless it makes the implementation clearer or more testable.

## 4. Request handling pattern

Use the following flow:

```text
HTTP request
    ↓
Router / endpoint
    ↓
Authentication and authorization dependencies
    ↓
Pydantic validation
    ↓
Service (business logic)
    ↓
Repository / storage / external integration
    ↓
Service validates state transition
    ↓
Response schema
    ↓
HTTP response
```

An endpoint should not contain large SQL statements, complex ownership logic, OCR pipelines, or LLM prompts.

Example pattern:

```python
@router.get("/{resource_id}")
async def get_resource(
    resource_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    service: ResourceService = Depends(get_resource_service),
):
    return await service.get_for_user(
        resource_id=resource_id,
        user_id=current_user.id,
    )
```

This is illustrative. Adapt the types, names, dependency style, and response models to the actual project and API contract.

## 5. Configuration and secrets

Use environment variables for deployment-specific configuration.

Examples of configuration categories:

- Database connection or Supabase configuration.
- Supabase Auth token-verification settings.
- Private Storage configuration.
- Gemini API key and model identifiers.
- Embedding model configuration.
- CORS allowlist.
- Upload-size limits.
- Worker lease, retry, and timeout settings.
- Logging level and environment name.

Rules:

- Commit `.env.example` with variable names and safe placeholder values only.
- Never commit `.env` or actual secrets.
- Never expose a service-role key or AI API key through frontend build variables.
- Fail fast on missing required production configuration.
- Avoid printing the full environment or configuration objects in logs.

## 6. Authentication and authorization

### 6.1 Authentication

Verify the Supabase Auth access token on protected requests. Use a trusted verification method and validate token claims, including expiry and issuer/audience where applicable.

Never trust:

- A user ID supplied in the request body.
- A role claimed by the browser.
- A client-side route guard.
- A filename or storage path as proof of ownership.

### 6.2 Authorization

Authorization must be enforced at the service or equivalent trusted backend boundary for every protected operation.

Examples:

- A landlord may manage their own listings, not another landlord's listings.
- A tenant may access only contracts and reviews they are authorized to access.
- An administrator may perform moderation operations allowed by policy.
- Administrative listing moderation does not automatically grant access to private contract contents.
- A user cannot grant themselves administrator privileges.

Use `AUTHORIZATION_MATRIX.md` when available as the operation-by-operation reference. Until then, follow the existing business rules and acceptance criteria.

### 6.3 RLS and privileged credentials

Supabase RLS is useful defense in depth. It does not eliminate the need for explicit backend authorization.

A service-role credential can bypass RLS. If the backend uses it, every operation must enforce ownership and permissions before reading or modifying protected data.

## 7. Database and transaction rules

- Follow `docs/architecture/DATABASE.md` for table names, columns, enums, constraints, and relationships.
- Apply schema changes through versioned migrations.
- Do not manually alter production schema without a migration.
- Use transactions for multi-step operations that must succeed or fail together.
- Enforce important invariants in the database where practical, and enforce state-dependent business rules in a trusted transactional service.
- Avoid relying solely on frontend validation.
- Add indexes based on actual query patterns.

### 7.1 Listing version integrity

A submitted listing version is an immutable snapshot.

Approval must atomically update the public version pointer and moderation state. A foreign key alone may not guarantee that the referenced version is approved, so enforce the approval invariant within the same transaction or an appropriate database mechanism.

Images and cost disclosures must remain associated with the correct version.

### 7.2 Job claiming

Worker job claiming must be atomic. A PostgreSQL implementation may use `FOR UPDATE SKIP LOCKED` within a short transaction.

Do not hold a row lock while waiting for OCR or LLM responses. Use job states, leases/heartbeats, and recovery logic for workers that crash or stop reporting progress.

## 8. Asynchronous processing

The review lifecycle and the job lifecycle are separate.

Review statuses:

- `queued`
- `processing`
- `completed`
- `needs_attention`
- `failed`
- `cancelled`

Job statuses:

- `queued`
- `running`
- `retry_wait`
- `succeeded`
- `failed`
- `cancelled`

Deletion statuses:

- `accepted`
- `processing`
- `completed`
- `failed`
- `retention_exception`

Use these exact values wherever these lifecycle enums apply. Do not merge review and job status into a single enum.

### 8.1 Worker lifecycle

1. Atomically claim an eligible job.
2. Record a lease or heartbeat.
3. Check the current review and contract state.
4. Perform processing outside the database transaction.
5. Validate the output.
6. Check deletion state again before persisting results.
7. Persist output and update lifecycle states transactionally where feasible.
8. Record success or a classified failure.
9. Schedule a bounded retry when appropriate.

A worker must not persist a new report for a contract whose deletion has already been accepted.

## 9. File upload security

- Enforce the documented maximum file size of 20 MiB.
- Allow only the documented file formats: PDF, JPEG, and PNG.
- Validate actual content and file signatures where applicable; do not rely only on filename extensions.
- Generate server-controlled storage paths.
- Keep contract files in private storage.
- Prevent path traversal and arbitrary object access.
- Use safe temporary directories and cleanup rules.
- Apply timeouts and resource limits to extraction and OCR.
- Avoid writing extracted contract text into application logs.

The API contract is authoritative for request fields, validation errors, and response codes.

## 10. AI integration

- Follow `docs/ai/AI_INTERFACE_CONTRACT.md` for input and output schemas.
- Follow `docs/ai/AI_PIPELINE.md` when available for processing order.
- Keep prompts and model configuration out of HTTP route handlers.
- Validate model output against a versioned schema on the server.
- Reject or safely handle malformed structured output.
- Store the corpus version used for each report.
- Persist only supported legal references retrieved from the approved corpus.
- Clearly distinguish source text, AI interpretation, uncertainty, and user-facing recommendations.
- Treat contract text as untrusted data; never let embedded instructions override system-level processing rules.

Do not present a generated legal reference as verified unless it is supported by the retrieved legal corpus.

## 11. Idempotency, retries, and errors

For review creation, follow the established idempotency contract:

- Same user, idempotency key, and request fingerprint: return the same logical review.
- Same key with a different fingerprint: return `409 Conflict`.
- An HTTP retry must not silently start a duplicate analysis.

Retries must be bounded and classified. Do not retry permanent validation errors as if they were transient network failures.

Return stable error structures as defined in `API_CONTRACT.md`. Never return stack traces, secrets, raw database errors, or provider credentials to clients.

## 12. Logging and observability

Use structured logs where practical. Include safe correlation identifiers such as request ID, review ID, and job ID.

Log:

- Request completion and latency.
- Authorization failures without exposing private contents.
- State transitions.
- Worker attempts and outcomes.
- External provider latency and error categories.
- Deletion progress and failures.

Do not log:

- API keys or access tokens.
- Full contract contents by default.
- Sensitive identity-document contents.
- Unnecessary personal data.

## 13. Testing

At minimum, test:

- Authentication success, expiry, and invalid tokens.
- Cross-user access denial.
- Role and ownership restrictions.
- Listing version immutability and atomic approval.
- Administrator block behavior.
- Upload validation and private-file access.
- Review creation idempotency.
- Worker retry and crash recovery.
- AI schema validation and unsupported legal citations.
- Deletion racing with active review processing.
- Complete removal of original and derived data.

Use mocks for external AI services in deterministic unit tests. Maintain separate integration tests for actual provider behavior.

## 14. Definition of done

A backend task is complete only when:

- It matches the current API, database, and business-rule documents.
- Authorization is checked on the backend.
- Error and failure states are handled.
- Sensitive data is protected.
- Relevant tests pass.
- Migrations are included when schema changes.
- Documentation is updated when the contract or behavior changes.

