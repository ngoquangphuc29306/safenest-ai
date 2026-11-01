# SAFENEST AI MVP Readiness

**Status:** Backend review orchestration is implemented and passes offline mocked end-to-end checks. The student-facing upload-to-report flow is **not demo-ready yet**: there is no review API/worker or frontend report screen, and this task did not call Gemini, Embedding 2 or Supabase.

## 1. What is already implemented

| Module | State |
|---|---|
| Contract upload and private storage | Existing authenticated upload service and private Storage integration |
| PDF/image extraction | Existing PyMuPDF plus Gemini OCR router and persisted extraction service. Earlier live OCR artifacts exist; OCR was not re-run here. |
| Clause segmentation | Existing multi-page segmentation, exact source segments, hashes, offsets and localized OCR blockers |
| Legal Query Generator v1 | Existing structured Gemini provider. Historical artifacts confirm successful use; no new Gemini request was made here. |
| Hybrid Retrieval | Existing `HybridRetrievalService` combines dense vector, lexical and exact lookup branches and performs RRF ranking; Supabase repository and Gemini Embedding 2 adapter already exist. No cloud retrieval was run here. |
| Source eligibility | Existing candidate → expanded candidate → validated evidence gates remain in force |
| Semantic Planner Lite | Opt-in and unchanged. Phase 1E found 3 grounded issues but 0 eligible Lite queries; those proposals are not used as retrieval queries. |
| Self-Correction | Added to the MVP coordinator as deterministic document grading and at most one source-anchored query expansion/retrieval retry. No additional LLM call. |
| Risk report | Added a deterministic report DTO/builder with exact contract source, source-matched AI issue suggestions, clarification questions, reference status and the required disclaimer. |

## 2. Integration implemented

Added `MvpContractReviewService` and its private report schema. `review_saved_contract()` reuses the existing owner-checked extraction service, then routes safe clauses through Generator v1 and the existing Hybrid Retrieval service. The explicit factory uses the configured Generator v1, Gemini Embedding 2, Supabase repository and a caller-supplied verified `VectorNamespace`; it does not construct or change a namespace.

The coordinator keeps each query bound to its contract, OCR run, clause, source identity and source segments. Generator v1 does not associate an individual query with a specific detected issue, so the report labels the relationship `clause_level_only` instead of inventing issue-to-query links. AI issue tags appear as suggestions only when a deterministic source phrase is present. Explanations and student questions use fixed templates and do not state that a clause is illegal.

Document grading checks term overlap against expanded source fragments. If no relevant validated evidence is found, the coordinator may append one exact topic phrase already present in the clause, while preserving the original query, then retrieve once more. It records root/parent query IDs and source provenance. If no safe phrase exists, a service fails, or evidence remains unavailable, it abstains. Only the existing `validate_expanded_evidence()` result becomes a report reference; retrieved candidates are counted and labeled unvalidated. Every reference says **“Chưa xác minh hiệu lực pháp lý”**. The report includes the required AI disclaimer and says its attention level is a clarification priority, not a legality score.

## 3. Offline end-to-end evidence

- Saved, source-verified Phase 1E Điều 6 was replayed through the new report builder using a mocked v1 generator and mocked retrieval. The source text was preserved; retrieval returned no candidates; the report ended at `insufficient_information` / `needs_review`, with no legal references. No contract text or generated query was copied to this document. A private metadata-only smoke summary is in the Git-ignored review directory.
- Targeted tests cover multiple issue tags in one clause, a source-grounded reference accepted by a mocked evidence validator, unvalidated retrieval candidates not becoming references, no-result abstention, at most one source-anchored retry with lineage, OCR uncertainty blocking generation/retrieval, and the existing saved-contract ownership/extraction entry point.
- Targeted result: **34 passed** across the MVP coordinator, query planner and retrieval regression tests.
- Full backend result: **773 passed**, with one existing Starlette `httpx` deprecation warning. Full backend Ruff, `pip check`, and `git diff --check` passed.
- External API usage for these checks: **0 Gemini, 0 Embedding, 0 Supabase**. These are mocked results, not proof of current cloud credentials, namespace contents or database availability.

## 4. What still prevents a student demo

1. No authenticated review endpoint or worker invokes this coordinator after upload. The API currently supports upload, not an upload-to-report review lifecycle.
2. No report persistence or frontend screen displays source clauses, clarification questions, retrieved candidates, validated references or law-status labels.
3. The application does not yet resolve an approved `VectorNamespace` for this service. The factory requires one explicitly so it cannot silently choose a different corpus snapshot or namespace.
4. The Phase 1E Lite output has no retrieval-eligible queries. The MVP path therefore relies on Generator v1; its current behavior has not been live-checked on the latest clause in this task.
5. The deterministic relevance threshold is an MVP heuristic, not a calibrated relevance metric. Human review is still needed for whole-clause issue completeness and query quality.

## 5. Minimum remaining work

1. Implement the agreed asynchronous review endpoint/worker lifecycle (`202`, idempotency, status polling, ownership checks, persistence and deletion-state rechecks). The current review API is specified but not implemented. Do not expose the service as a synchronous endpoint: that would diverge from the API contract and skip durable review state.
2. Supply the already-approved namespace from a verified manifest/configuration source and validate it against the Gemini Embedding 2 settings.
3. Get separate authorization for a small live run of Generator v1, Embedding 2 and read-only Supabase retrieval. Confirm the returned candidates and evidence states without changing corpus or eligibility policy.
4. Add a private report response/persistence path and frontend display with an explicit “Chưa xác minh hiệu lực pháp lý” label and the AI disclaimer.
5. Human-review a demo report. Do not present retrieved candidates as citations or unreviewed issue suggestions as legal findings.

## Constraints observed

No changes were made to `AI_PIPELINE.md`, corpus data, embedding model/namespace, migrations or evidence eligibility policy. Planner v1 remains the normal default; Lite stays opt-in. No commit or push was made.
