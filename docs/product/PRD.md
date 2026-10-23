# SAFENEST AI — Product Requirements Document

**Version:** 1.2  
**Status:** MVP baseline  
**Target submission date:** 2026-11-19  
**Initial market:** Đà Nẵng, Việt Nam

## 1. Product overview

SAFENEST AI is a student-oriented rental discovery platform combining structured room listings, transparent cost disclosures, independent verification workflows, and AI-assisted rental contract review.

The platform aims to reduce information asymmetry in room hunting and help users identify clauses that deserve clarification before signing or paying a deposit.

AI output is informational and is not a substitute for advice from a qualified legal professional.

## 2. Problem statement

Students may encounter:
- Incomplete or misleading rental information.
- Unclear deposits and additional charges.
- Difficulty distinguishing listing moderation from landlord or rental-document verification.
- Contracts containing ambiguous, unusual, or potentially risky clauses.
- Difficulty locating relevant legal sources and preparing questions for a landlord.

## 3. Target users

### Tenant
Searches for accommodation, compares disclosed costs, contacts landlords, and uploads a contract for AI-assisted review.

### Landlord
Creates and manages listings, submits listing versions for moderation, provides verification documents, and responds to prospective tenants.

### Administrator
Moderates listing versions, manages verification cases, handles reports and safety incidents, and maintains auditability. Admin status does not grant default access to private contract contents.

## 4. Goals and non-goals

### Goals
- Provide searchable listings with consistent cost fields.
- Prevent unapproved edits from silently changing approved public content.
- Clearly distinguish identity verification, rental-document verification, and content moderation.
- Deliver asynchronous contract analysis with traceable quotations and legal sources.
- Enforce ownership, authorization, privacy, deletion, and audit requirements.
- Evaluate the quality of OCR, retrieval, and generated findings using a defined test set.

### Non-goals for MVP
- Guarantee that a landlord, property, or contract is legally safe.
- Automatically establish legal ownership of a property.
- Execute payments or hold deposits.
- Provide a substitute for professional legal advice.
- Build realtime chat or native mobile apps.

## 5. Functional requirements

### FR-01 — Authentication and roles
- Support email/password and Google OAuth where configured.
- A user may hold both tenant and landlord roles.
- Admin privileges are provisioned through a controlled administrative process, never self-assigned.
- Backend authorization is mandatory.

### FR-02 — Listing discovery
- Users can search and filter published listings by available location, rent, area, deposit, availability, and amenities.
- Users can sort by rent and publication recency.
- Public responses contain only approved public-version data and do not expose private verification documents or landlord contact details.

### FR-03 — Listing management
- Landlords can create drafts, submit versions for moderation, and manage their own listings.
- Submitted versions are immutable.
- A new version does not replace the current public version until approved.
- Landlord hiding and admin emergency blocking are independent.

### FR-04 — Verification
- Identity verification, rental-document verification, and listing moderation are separate workflows.
- Each workflow has explicit statuses, reviewer decisions, and audit records.
- Verification badges must accurately describe the process completed.
- No badge implies a guarantee of legal safety.

### FR-05 — Contact disclosure
- Contact details require authentication, landlord consent, and rate limiting.
- Public listing APIs do not return private contact details by default.

### FR-06 — Contract upload and review
- Accept PDF, JPEG, and PNG files up to 20 MiB.
- Validate actual file content, not just extension or client-supplied MIME type.
- Extract embedded text first; use OCR when needed.
- Review processing is asynchronous.
- The result includes input-quality warnings, findings, quotations, source-backed legal references when available, questions, and recommended actions.
- If document quality or source retrieval is insufficient, the system must communicate the limitation.

### FR-07 — Review history
- Users may access only their own contracts and review results.
- Retried HTTP requests must not create duplicate reviews.
- A deliberate new analysis is a separate, explicit user action.

### FR-08 — Deletion
- Accepted deletion requests immediately block access and prevent new analysis.
- Deletion includes source files and derived data under system control.
- Deletion status is queryable.
- Backup recovery must not silently reintroduce deleted data.

## 6. User-visible AI limitations

The AI must:
- Distinguish extracted contract text from interpretation.
- Avoid fabricating legal provisions, quotations, or URLs.
- Identify uncertain OCR output.
- Avoid asserting that a contract is definitively legal or illegal.
- Explain when a conclusion cannot be supported by available text or legal sources.
- Encourage users to verify ambiguous findings and seek qualified advice for high-impact decisions.

## 7. Non-functional requirements

- Enforce authentication, authorization, ownership, and private storage.
- Keep secrets out of the frontend and logs.
- Use auditable moderation and verification actions.
- Support bounded retries and recovery of stuck jobs.
- Record source and corpus version for AI findings.
- Benchmark search latency and AI quality in a defined environment before claiming measured performance.

## 8. Success metrics

Proposed MVP evaluation targets, not measured claims:
- Room search p95 below 2 seconds in the documented demo environment.
- Correct access-control outcomes for all defined negative authorization tests.
- No fabricated legal references in the curated contract evaluation set.
- Measured extraction and finding quality across at least 20–30 representative, anonymized or synthetic contracts.
- Correct idempotency, retry, and deletion behavior under concurrency tests.

## 9. MVP scope boundaries

The initial listing dataset targets Đà Nẵng, while the data model should support expansion across Việt Nam. Features not listed in the MVP requirements are deferred unless explicitly approved in the Decision Log.

## 10. Dependencies and risks

- Availability and cost of OCR/LLM services.
- Accuracy of Vietnamese legal text extraction and retrieval.
- Currentness and provenance of legal sources.
- Personal-data protection and file retention requirements.
- Quality and authenticity of landlord-provided information.
- Operational reliability of asynchronous jobs and deletion workflows.

## 11. Release criteria

The MVP is not ready for demonstration with real sensitive documents until:
- Core authorization tests pass.
- Private file access is verified.
- Listing-version and emergency-block behavior is correct.
- AI output schema and source validation pass.
- Deletion and backup recovery procedures have been tested.
- Legal disclaimers and data-handling notices are visible to users.