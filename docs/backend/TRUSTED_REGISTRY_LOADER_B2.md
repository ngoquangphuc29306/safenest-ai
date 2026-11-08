# Trusted Registry Loader — Phase 2B-B2

Local implementation based on `4acd4eab0d0c55d548a6fa01b4e28e526c83274a`.
Only synthetic corpus/policy is supported. No production worker/CLI wiring, numbered
migration, corpus promotion or cloud/provider call is added. B3–B5 remain pending.

Read with [B1](TRUSTED_LEGAL_RESOLVER_B1.md), [Phase 2A](TRUSTED_LEGAL_RESOLVER_PHASE2A.md),
[Phase 1](TRUSTED_LEGAL_RESOLVER.md), [AI contract](../ai/AI_INTERFACE_CONTRACT.md)
and D-12/D-15 in the [decision log](../architecture/DECISION_LOG.md).

## RPC and authority boundary

The supplemental [SQL draft](../../backend/migrations/drafts/phase2b_registry_loader.sql)
adds only `public.read_trusted_registry_b2(job_id, lease_token, execution_id)` and a
private response helper. Apply it explicitly after 0001–0014, vector draft and
Phase 2A, in an owned disposable database. No existing schema, function, RLS policy
or grant is changed. No migration 0015/0016 is created and no startup/CI runner is added.

The RPC has no run/review/contract/corpus selector. It derives the current attempt
and run from the job, then verifies review/contract/corpus relationships, active
execution, token, wall-clock lease, run outcome and contract deletion state.
Expected worker identity fields are assertions, not curation authority.

Locks follow contract → review → job → run → execution, then policy → manifest →
documents sorted by UUID → each source epoch. Policy/manifest/document SHARE locks
conflict with withdrawal/approval and existing parent locks in corpus-child triggers.
The RPC checks locked release/source state after waits and checks the wall-clock
execution fence again before returning a usable configured snapshot. No provider,
Storage, HTTP or other external work happens under these transaction locks.

It checks the frozen context, approved release UUID/digest/epoch/corpus, immutable
artifact hashes, source `verified_active`/reviewer metadata/approval epoch, full
manifest context including exception chunks, primary anchor, source/chunk metadata
and a matching pinned embedding row. It never returns embedding vectors, contract
text, storage paths, Auth email or raw metadata blobs from legal documents.

The source file itself is not downloaded/rehashed: its stored SHA-256 is bound to
the reviewed manifest and immutable document record. Chunk text IS rehashed. This
is technical snapshot validation, not proof of source authenticity or legal effect.

## Synthetic environment and limits

- Installation/runtime require `safenest.test_environment=disposable_local` and a
  database named `safenest_mvp_validation_<32 hex>`. Installation requires the owner
  session and refuses an existing RPC instead of silently replacing one.
- Python requires an explicit SDK client with a loopback endpoint; no singleton
  service client or dotenv is loaded. Supabase 2.33.0's `supabase_url` is `yarl.URL`;
  it is converted safely before endpoint validation. `APP_ENV=development` alone
  does not authorize a target. No key is read, printed or stored by the loader.
- The only interpreter is compiled Backend code for
  `synthetic-reviewed-allowlist-v1`. Corpus IDs must start with `demo-`, document
  markers must start with `[DEMO]`, and the host allowlist is `example.invalid`.
  Full source URLs must also match reviewed manifest references exactly. This is
  a synthetic test restriction, NOT an approved production official-source list.
- No `eval`, dynamic imports or executable policy from SQL. Synthetic applicability
  means membership in the approved test manifest only; it does not infer a real
  legal date, transitional rule, relevance judgment or legal conclusion.
- The protocol bounds 150 citations/sources, 100 chunks per citation, 1,000 distinct
  chunks, 512 KiB aggregate legal text and 1 MiB canonical payload. Source descriptive
  metadata is bounded before serialization. Oversize data fails, never truncates.
  These are technical read bounds, not new user retention/quota policy.

The local target checks prevent accidental cloud use in the supported harness;
they are not a security sandbox against a compromised Backend/database owner or
an operator redirecting a local proxy. Real curator authority remains unapproved.

## Python mapping and failure semantics

`schemas/legal_registry.py` defines the internal wire protocol. The repository
performs one SDK RPC and validates environment, shape, bounds and payload digest
BEFORE timestamp/date normalization. In particular, PostgreSQL `+00:00` and Pydantic
`Z` must not accidentally change the hash used for wire verification.

`TrustedRegistryLoader.load(scope)` verifies identity, release artifacts, full
inventory/counts, duplicate/conflicting entries, reviewed reference metadata,
source/chunk hashes, Unicode article/clause labels, null clause and pipeline.
It returns `LoadedRegistry(identity, snapshot)` with B1's `FrozenReviewIdentity`,
`FrozenCitationContext`, `ReviewedResolverSnapshot`, `ResolverPolicy`,
`EmbeddingPipeline`, `ReviewedCitation` and `ReviewedSourceApproval`.
Completeness is checked against the approved manifest, not inferred from prose.
B2 cannot prove that a curator included every real legal exception or chose the
correct article; real curation and applicability remain separate approval gates.

The snapshot is loaded once per explicit call; there is no approval cache or
additional DB/network read for each finding. A subsequent loader call re-reads
current approval state. Within one report, B1 uses the retained snapshot.
Freshness after the transaction is NOT guaranteed: B4 finalization v3 must revalidate
independently under its own lease/deletion/source locks.

| Observation | Behavior |
| --- | --- |
| Completely absent configuration in an otherwise fenced v3 context | `not_configured`, snapshot `None` |
| Missing/partial run context | `invalid_context` failure, never repaired from caller input |
| Withdrawn release/source | `release_withdrawn` / `source_changed` failure |
| Withdraw → reapprove ABA | Frozen release/source epoch mismatch; failure |
| Missing chunk or embedding matching the pinned pipeline | `incomplete_snapshot` failure |
| Wrong metadata/corpus/hash/pipeline | Snapshot/policy failure, no verified result |
| Malformed/truncated response or unsupported policy | Safe `RegistryReadError`, no empty success |
| Transport timeout vs database API error | Distinct `RegistryTransportError` vs safe database failure |

Reasons are internal pipeline classifications, not new HTTP/review error codes.
No report persistence or candidate-regeneration loop is introduced. B1 candidate
policy, quote verification, limitations, MOCK restrictions and report `1.0` remain.

## ACL/RLS

New functions use an empty `search_path` and qualified application identifiers.
The public RPC is SECURITY DEFINER, with a 5-second lock timeout. EXECUTE is revoked
from PUBLIC/anon/authenticated and granted only to service_role. The private helper
is not executable by service_role. Registry/corpus base-table and column grants are
not opened; existing RLS remains enabled. Service role's BYPASSRLS is not a defense:
base-table access is protected by ACL, and the RPC performs explicit source/fence checks.

SQL tests separately inspect PUBLIC ACL, effective/inherited table/column privileges,
RLS enablement, RPC grants and source filtering through the RPC. They do not claim
that a direct SELECT returned zero rows because of an RLS predicate: SELECT is denied.

## Tests and safe local command

Python tests use synthetic data and mocked RPCs; one uses the actual Supabase SDK
with HTTP MockTransport. They cover mapping into B1, identity/context/epochs/hashes,
missing/duplicate/truncated data, source review metadata, pipeline, dev guards,
timeout/DB errors, no cache/per-finding reads, MOCK and default runner admission.

The opt-in [runner](../../backend/scripts/local_registry_b2.py) reuses the Phase 2A
owned-container guards: exact Docker Desktop named pipe, existing image only,
`--network none`, no mounts/ports, unique container/database names, ownership-label
verification before cleanup. It cannot select an existing scratch/cloud target.
Only `--run` performs work; importing it or running without that flag does not start Docker.

From `backend`, in a separate terminal:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'; $env:PYTHONDONTWRITEBYTECODE='1'; .\.venv\Scripts\python.exe -B -m scripts.local_registry_b2 --run
```

The [fixture](../../backend/migrations/drafts/tests/phase2b_registry_fixture.sql) has
two reviewed chunks, including a synthetic exception. The
[SQL smoke](../../backend/migrations/drafts/tests/phase2b_registry_smoke.sql) rolls
back task/release mutations and checks no leaked contract/job/run or extra releases.
Concurrency scenarios use owned database clones and observe actual lock waits.
They test policy withdrawal, source withdrawal and lease expiry during a source wait.
The container and remaining synthetic baseline fixtures are removed afterward.

PostgreSQL 17.11 + pgvector 0.8.2 local execution has passed the B2 SQL smoke,
real-RPC Python mapping, three lock-wait scenarios, fixture post-check and owned cleanup.
These are direct PostgreSQL service-role RPC checks, NOT Auth/JWT, PostgREST schema
cache, Storage or complete upload→AI→report E2E. Full results are reported separately;
overlapping targeted/full suites are not added together.

Observed local checkpoint (2026-11-01, Windows Python 3.12.10): full pytest
1,085 passed, 0 failed, 0 skipped, with one Starlette/httpx deprecation warning.
The targeted suite passed 275 cases, including 77 new B2 cases; these overlap the
full suite. Ruff, pip check, in-memory compile of 172 Python files, eight module
imports and exact OpenAPI artifact comparison passed (43 paths, report `1.0`).
The disposable PostgreSQL run passed six B2 check groups: SQL negatives/ACL/rollback,
real-RPC mapping, policy withdrawal wait, source withdrawal wait, lease-expiry wait
and fixture post-check; owned-container cleanup also passed. Three existing setup/
upgrade checks passed separately. These are not additional independent pytest cases.

The initial negative article/clause fixture accidentally removed the primary anchor
before reaching the intended exception-metadata assertion. It was corrected to
modify the exception chunk; assertions were retained and primary-anchor coverage
was added separately. No old migration/draft was edited to make tests pass.

## Decisions and phases still pending

B3 must test real Auth/PostgREST/Storage and schema cache on an isolated full stack.
B4 must integrate claim/loader/parent receipt/finalization v3, bounded parent deadline
and retry handling; production worker/CLI still use `_no_references` and v2.
B5 cutover/drain, multi-host recovery/restore and backout remain unimplemented.
Lead/legal reviewer/AI/Ops must approve real sources, curator authority, temporal
applicability, BKAI revision/segmentation/chunking/ranking, retention and rollout.
No production-ready or legal-verification end-to-end acceptance is asserted.
