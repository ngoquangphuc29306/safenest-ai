# SAFENEST AI — Business Rules

**Version:** 1.1  
**Status:** MVP baseline  
**Authority:** `DECISION_LOG.md`

## BR-AUTH — Authentication and authorization

- BR-AUTH-01: All protected endpoints require a valid authenticated identity.
- BR-AUTH-02: A user may have both `tenant` and `landlord` roles.
- BR-AUTH-03: Users cannot grant themselves the `admin` role.
- BR-AUTH-04: Resource ownership is checked server-side on every read, update, download, and deletion operation.
- BR-AUTH-05: Privileged backend credentials must never be exposed to the frontend.
- BR-AUTH-06: Admin actions must be authorized and audited.

## BR-LIST — Listings and publication

- BR-LIST-01: Only the current approved public version of a listing can be shown publicly.
- BR-LIST-02: Every version snapshots its content, images, and cost disclosures.
- BR-LIST-03: Submitted and approved versions are immutable. Corrections require a new version.
- BR-LIST-04: A newly submitted version does not replace the current public version until approved.
- BR-LIST-05: If a new version is rejected, the previous public version remains available unless independently hidden or blocked.
- BR-LIST-06: A listing is public only when landlord visibility is `visible`, no admin block is active, and a valid approved public version exists.
- BR-LIST-07: A landlord cannot remove an admin emergency block.
- BR-LIST-08: Admin unblocking requires authorization and an audit record.
- BR-LIST-09: Listing approval does not guarantee the authenticity of every claim or the legal safety of the property.
- BR-LIST-10: Public API responses must not expose private verification documents, contract content, or landlord contact details by default.

## BR-COST — Cost disclosures

- BR-COST-01: Each cost has a disclosure status: `specified`, `unknown`, or `not_applicable`.
- BR-COST-02: `unknown` is not equivalent to zero.
- BR-COST-03: A specified monetary amount must be non-negative and stored in a documented VND representation.
- BR-COST-04: Rent, deposit, recurring fees, and one-time fees must be distinguishable.
- BR-COST-05: Filtering by rent must not silently treat additional fees as part of the base rent.

## BR-VER — Verification and moderation

- BR-VER-01: Landlord identity verification, rental-document verification, and listing moderation are separate workflows.
- BR-VER-02: Rental-document verification is tied to a specific listing.
- BR-VER-03: Each verification case allows at most three submissions. Admin reopening does not reset the counter.
- BR-VER-04: Admin decisions must include a reason for rejection or a request for more information.
- BR-VER-05: A badge appears only when the corresponding workflow has reached its approved state.
- BR-VER-06: Verification records and uploaded documents are private and accessible only to authorized parties.
- BR-VER-07: Verification status changes and administrative reopening are audited.

## BR-CONTACT — Contact disclosure

- BR-CONTACT-01: Contact details require an authenticated user and valid landlord consent.
- BR-CONTACT-02: Contact disclosure is rate-limited. Initial MVP default: 20 successful contact-detail views per account per hour.
- BR-CONTACT-03: The rate-limit window and counting semantics must be implemented consistently and documented.
- BR-CONTACT-04: Public listing endpoints never include private contact details.

## BR-AI — Contract review

- BR-AI-01: Supported uploads are PDF, JPEG, and PNG, with a maximum actual file size of 20 MiB.
- BR-AI-02: File type is validated using actual content and safe parsing, not just the extension.
- BR-AI-03: Review creation is asynchronous and idempotent.
- BR-AI-04: The report uses the versioned AI schema.
- BR-AI-05: Legal references must map to validated corpus documents and clauses.
- BR-AI-06: No legal source may be fabricated to fill a missing citation.
- BR-AI-07: Low-quality extraction must be surfaced as a warning or `needs_attention`.
- BR-AI-08: AI output is informational and does not provide a definitive legal conclusion.
- BR-AI-09: HTTP retry does not implicitly rerun a completed analysis.
- BR-AI-10: A deliberate re-analysis creates a new review with explicit user intent.
- BR-AI-11: User-facing review status and worker-job status are separate.

## BR-DATA — Privacy and deletion

- BR-DATA-01: Contracts and verification documents are stored in private storage.
- BR-DATA-02: Users can access only their own contracts and reports unless a narrowly defined, authorized exception applies.
- BR-DATA-03: Accepted deletion immediately blocks access and prevents new review work.
- BR-DATA-04: Deletion covers source files, extracted text, OCR output, embeddings, reports, intermediate files, and controlled cache copies.
- BR-DATA-05: An accepted deletion cannot be cancelled through the MVP API.
- BR-DATA-06: Any retention exception requires a documented basis, limited scope, expiry/review date, and approver.
- BR-DATA-07: Backup restoration must respect deletion records and must not silently resurrect deleted content.
- BR-DATA-08: Sensitive document content, tokens, and secrets must not be written to routine logs.

## BR-JOB — Worker execution

- BR-JOB-01: A job is claimed atomically so two workers cannot process it concurrently without explicit recovery ownership.
- BR-JOB-02: A database row lock must not be held while waiting for an external AI/OCR call.
- BR-JOB-03: Retries are bounded and distinguish transient errors from permanent errors.
- BR-JOB-04: Workers re-check cancellation and deletion state before persisting output.
- BR-JOB-05: Stale running jobs are recoverable under a documented lease/heartbeat policy.
- BR-JOB-06: Every terminal failure has a safe, actionable error code and an audit/operational record.

## BR-LEGAL — Legal corpus

- BR-LEGAL-01: Every published legal document has a source URL, document identifier, effective-date metadata, status, and corpus version.
- BR-LEGAL-02: Publication requires source and status verification by the designated reviewer.
- BR-LEGAL-03: Superseded or amended sources are tracked rather than silently overwritten.
- BR-LEGAL-04: Each AI review records the corpus version used.
- BR-LEGAL-05: If source validity cannot be established, the report must state the limitation.