# Trusted Legal Resolver Phase 2A — local prototype

Status: conditional technical prototype. NOT an approved numbered migration, legal
policy, production resolver, or end-to-end acceptance of AC-AI-07/08/10.

Base: `b7b60b36233955d55c2ac064295b967cf8072ac8`. Phase 1 remains documented in
[TRUSTED_LEGAL_RESOLVER.md](TRUSTED_LEGAL_RESOLVER.md). Its Phase 2 section describes
the earlier proposal; this document records the isolated prototype built afterward.

## Scope and defaults

- Production `ContractWorker`, CLI, report assembly, candidate policy, quote guards,
  IPC events and report/HTTP schema `1.0` are unchanged. `_no_references` stays default.
- New Python models, sealing helpers and RPC repository are opt-in internal code.
  Nothing imports the repository into application startup or the production worker.
- [SQL draft](../../backend/migrations/drafts/phase2a_citation_ledger.sql) is deliberately
  OUTSIDE the numbered migration chain. It refuses non-disposable database names,
  missing opt-in, missing 0014/corpus prerequisites, running jobs and unreleased executions.
- The historical vector draft is a prerequisite for the local prototype ONLY. It is
  not promoted or renumbered. Migrations 0001–0014 and vector draft are unchanged.
- Only `synthetic-reviewed-allowlist-v1` policy artifacts are interpreted. Real law,
  applicability dates, transitions, relevance/ranking and publication governance remain
  blocked. A synthetic allowlist is NOT a production legal policy.

## Typed evidence and canonical digest

`schemas/citation_evidence.py` separates frozen registry context, per-finding evidence,
per-reference anchors, complete ordered context chunks and the accepted finalization
outcome. It does not replace Phase 1 `RetrievalCandidate` or `ReviewedCitation`.

The bundle binds review/run/contract/corpus, report SHA-256 and protocol
`citation-evidence-v1`. Context pins both release UUIDs, artifact digests and approval
epochs at claim. Partial configuration is invalid. Finding and reference ordinals
must cover the report exactly, with limits 30 findings / 5 references per finding /
100 context chunks per reference. Duplicate reference identities/chunks are rejected.

`verified` requires nonempty evidence. `abstained` means configured without an accepted
citation. `not_configured` means no registry policy/manifest, including MOCK. A header
exists even with zero citations/findings; its derived `resolution_state` and `checked_at`
do not pretend that an empty outcome verifies a law. Configured MOCK citations are rejected.

Canonical encoding: complete typed JSON including nulls, UTF-8, sorted object keys,
preserved array order, compact separators, no floats/NaN. SHA-256 includes the protocol
version and report digest; the maximum canonical bundle size is 262,144 bytes. No new
NFC transformation is applied to source identities/labels: they must match the curated
snapshot exactly. Existing quote NFC/whitespace behavior remains unchanged.

Only IDs, ordinals, source/chunk hashes, public-law labels, safe corpus identifiers and
release metadata are stored. No raw contract text, prompts, personal queries, private
vectors, credentials or provider responses. A hash is a binding, not proof of legal truth.

## Draft database objects

| Object | Responsibility |
| --- | --- |
| `review_citation_attestations` | One immutable header per accepted report, complete bounded bundle, both digests, explicit resolution state and technical check time |
| `review_citation_evidence` | Ordered references per finding, exact source/corpus/hash, reviewed article/clause and observed epoch |
| `review_citation_evidence_chunks` | Ordered full context chunk IDs/hashes bound to the reference and document |
| private `review_citation_contexts` | Immutable per-run context inserted atomically with v3 claim |
| private `review_citation_receipts` | Parent-owned ACK binds report/evidence digests to the existing successful backend-validation call |
| private `legal_manifest_releases`, `legal_policy_releases` | Immutable content-addressed artifacts; owner-only approval with monotonic epoch |
| private `legal_source_approvals` | Sidecar epoch bumped when source status/reviewer metadata changes, including active → inactive → active |
| private `citation_protocol` | Owner-only test gate; opt-in runs always require v3, global enforcement blocks legacy claims/report finish |

Composite FKs bind accepted provenance `(review_id, run_id)`, run/review/contract/corpus,
document/corpus/source hash and chunk/document/corpus/hash. New supporting UNIQUE indexes
are added in the draft, not by editing older migrations. Reference uniqueness treats
NULL clause identities as equal. No FK points to mutable approval/status/epoch values.
Published snapshot guards remain intact; source-sidecar cascade only follows an otherwise
permitted draft-source deletion. Contract evidence never cascades from corpus deletion.

All nine new tables have RLS enabled and all table/column access denied to PUBLIC,
anon, authenticated and service_role. No admin reader is introduced. Service-role has
EXECUTE only on the fenced public RPCs; private helpers are revoked. SECURITY DEFINER
RPCs use an empty search path and qualified object names. The trusted service role/
database owner remains a security boundary; this is not protection against a compromised
Backend fabricating its own validation receipts or a superuser altering triggers.

## Claim, receipt, finalization and replay

1. `claim_review_job_v3` delegates to existing claim semantics and, in the same transaction,
   creates the immutable run context. It reads approved registry artifacts from the DB;
   it never accepts a context JSON object from a client or LLM.
2. Existing parent-owned 0014 component validation records the validated report digest.
   `record_citation_validation` adds a separate, fenced and idempotent ACK binding both
   digests to that validation call. Child/LLM metadata cannot supply this new receipt.
   Production IPC is deliberately unchanged; future wiring must enforce the same parent
   ownership and ACK ordering and needs separate approval.
3. `finish_review_job_v3` locks contract → review → job → run. It verifies identities,
   current execution/deletion fencing, receipt, report digest and exact evidence bijection.
4. Registry locks: policy → manifest, then all referenced documents sorted by UUID,
   then their sidecar epochs. Use `FOR SHARE`, not only FK `KEY SHARE`, so status/approval
   updates conflict. Child mutation triggers already take the source parent FOR UPDATE.
5. After waits, re-read approval/status/epoch, exact manifest entry, complete context,
   primary article/clause, document metadata/hashes and pinned embedding pipeline. A
   manifest must explicitly mark context complete. No cosine result establishes a citation.
6. Re-check wall-clock lease/execution after source locks using existing `clock_timestamp()`
   fence. No network, OCR, provider, embedding, Storage or HTTP work occurs under these locks.
7. Call the private 0014 finalizer, then insert header/references/chunks in the SAME
   transaction. Any later write failure rolls back report, provenance, run transition
   and evidence. Once writes start, a negative underlying ACK raises, rather than
   returning a misleading partial success.

Exact committed replay requires the same run, report, full bundle, both digests and
status/error. It creates no rows and does not re-publish a withdrawn source. Verification
is historical at acceptance; future user warnings about withdrawal need Lead approval.
Accepted deletion blocks even this replay. Conflicting evidence returns `conflict`.

Internal outcomes are `accepted`, `replayed`, `stale`, `deleted`, `source_changed`,
`conflict`. Invalid evidence/receipt raises a database validation error. DB timeout,
lost/malformed ACK and transport failure propagate as trusted pipeline failures, never
successful empty citations. No new HTTP error/status is invented. No additional LLM
regeneration is granted. Future worker integration must retain existing bounded retry
and PIPELINE_ERROR semantics; source changes currently do not auto-rewrite reports.

Legacy report finish is blocked for every v3 run, and globally if the owner enables
the protocol gate. Null-report failure/unreadable/retry-exhaustion paths remain available.
No historical evidence is backfilled. Old worker code is not silently switched to v3.

## Deletion, restore and operational limits

Purge order: citation chunks → references → headers → citation receipts → run contexts
→ existing 0014 provenance/calls/runs → existing contract purge. Immediate cancellation
can still clear report JSON; no constraint requires it to remain nonnull forever.
Existing execution barriers and opaque deletion tombstones are retained.

The synthetic restore drill keeps the database quarantined with no network/workers.
An application-schema dump requires pgvector in `extensions` beforehand, plus the
observed baseline schema USAGE that pg_dump does not fully reconstruct from initprivs.
It restores registry/evidence and replays externally newer deletion and negative source
state BEFORE any traffic. This does not prove hosted Auth/Storage/PITR, provider deletion,
backup retention, a multi-host reconciliation service or production recovery readiness.
No retention duration is chosen.

Curators must lock policy → manifest → documents in sorted order and never hold legal
locks while acquiring contract/review locks. Cross-contract work after withdrawal must
be dispatched after commit. Tests cover representative implicit trigger/FK interactions;
arbitrary owner SQL with inconsistent lock ordering can still deadlock. Normal database
timeouts/deadlocks require whole-transaction retry by future integration, never empty success.

## Local verification

From `backend` in a terminal with no real dotenv loaded:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; $env:PYTHONDONTWRITEBYTECODE='1'; .\.venv\Scripts\python.exe -B -m scripts.local_citation_phase2a
```

Runner requires Docker Desktop's exact local Linux named pipe and an ALREADY installed
`public.ecr.aws/supabase/postgres:17.11.0.006` image. It never pulls software or accepts a
cloud/target argument. It creates a UUID-named container with `--network none`, no ports,
no mounts and a dedicated PostgreSQL data directory, using synthetic roles/IDs only.
It does not attach to `safenest-vector-scratch`. Cleanup verifies the ownership label,
name, network mode and absence of mounts before removing that exact container.

Single-session smoke rolls back and explicitly verifies no contract/run/ledger fixtures
or injected trigger survive. Multi-session scenarios clone only databases created in
this container, commit synthetic fixtures to make them visible, then drop their owned
databases; container cleanup removes the remaining synthetic corpus. A single ROLLBACK
is never claimed to clean fixtures committed by other sessions.

Coverage includes independent ACL versus RLS checks, effective inherited/table/column
privileges, PUBLIC grants and RPC bypass, historical upgrade/no backfill, active-worker
installation refusal, report/evidence mismatch, source hashes/labels/epochs, registry ABA,
not_configured/abstention/MOCK, four injected write failures, exact/conflicting replay,
release/failure/unreadable/retry exhaustion, deletion purge and rollback post-check.

Real PostgreSQL concurrency tests observe `pg_stat_activity` lock waits rather than
assuming an ordering from sleeps: withdrawal before/after finish, duplicate finish,
lease expiry at parent/source waits, finish versus deletion, registry withdrawal,
child-trigger lock conflict, terminated finalizer backend, and multiple documents with
reversed report reference order. The short lease uses observed server time. Tests are
synthetic technical evidence, not legal acceptance or a concurrency proof for all workloads.

Python tests use fake RPCs. The local PostgreSQL runner is separate from pytest and from
HTTP/Auth/PostgREST/Storage service tests. Do not sum their checkpoint counts together.

Observed Phase 2A local checkpoint (2026-10-31): full pytest 941 passed, 0 failed,
0 skipped, one existing Starlette deprecation warning; targeted resolver/evidence/OpenAPI
131 passed (40 new Python cases). PostgreSQL runner completed 19 functional check groups
plus owned-container cleanup, including its rollback-only SQL smoke. Ruff, pip check,
compile of 163 app/script files, five module imports and OpenAPI consistency passed.
The runner applies the 14 numbered migrations, vector draft and new prototype locally;
it does not rerun the complete historical SQL smoke suite. No HTTP/services integration
or cloud/provider test was rerun in this phase. Earlier SQL/HTTP checkpoint counts are
not new Phase 2A evidence. These local results are not a GitHub CI run.

## Approval and rollout still required

Backend can propose the typed bindings, SQL constraints/ACLs, fencing, transaction
mechanics, replay, purge and safe failure implementation for review. They are not yet
approved as numbered migrations or production worker wiring.

AI must confirm evidence interface, complete context, pinned BKAI revision, segmentation,
chunking, inventory, retrieval/ranking and relevance. Lead/legal reviewer must approve
sources, curator authority, applicability/transition dates, publication/withdrawal and
historical-report display. Lead/Ops must approve retention, operational access,
multi-host behavior, backup reconciliation and cloud rollout.

Promotion requires a separately approved corpus foundation and new unused migration
numbers; do not reuse extraction migration 0003. Drain old workers AND prove execution
cleanup (lease expiry alone is insufficient), resolve unknown runs, apply reviewed
schema/protocol and roll out compatible parent ACK/v3 worker wiring under a separate
approval. Run local SQL/upgrade/concurrency/services integration first. DDL failure
rolls back transactionally. After deployment, use a forward backout that keeps accepted
history and fences; never reopen legacy evidence-free report writes to make rollback easy.
