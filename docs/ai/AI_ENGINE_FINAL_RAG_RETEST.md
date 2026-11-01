# AI Engine — Final Gemini RAG Reasoning Retest

## Live result

API owner approved one saved-clause run. It completed with one `count_tokens` and one `generate_content` request, no retry, on `gemini-3.5-flash-lite`. No OCR, Query Generator, Embedding, Retrieval or Supabase call was made. The first invocation stopped before any API request because the model environment variable was absent; the approved model was set only in the run process and the second invocation proceeded.

The generation returned a completed candidate (`finish_reason=STOP`) and passed `GeminiReasoningCandidate` Pydantic parsing. The provider does not expose an HTTP status for successful responses in the saved telemetry, so this report records response acceptance/finish reason without asserting a numeric HTTP status.

| Metric | Result |
|---|---:|
| Requests | 2: 1 token count + 1 generation |
| Retries | 0 |
| Latency | 4,211 ms |
| Input/output tokens | 729 / 736 |
| Legal notes proposed | 1 |
| Legal observations accepted | 0 |
| Legal notes rejected | 1 |
| Validator code | `reasoning_reference_quote_invalid` |
| Estimated Gemini cost | USD 0.00205870 generation; USD 0.00227740 including conservative token-count input charge |

Gemini used a substantive reference: the note’s exact quote matched the second excerpt and its reference index was in range. The quote did not appear verbatim inside the separate `observation` field, which the existing validator requires. The observation passed the Vietnamese-language heuristic; unsupported identifiers, unsupported numbers and the presupposition check were not the rejection cause. The report does not weaken this validator or claim the note was approved.

## Preflight and selector correction

Saved clause identity, OCR run identity, original image hashes, page/block offsets, source hashes and grounded issue spans passed offline verification. The source-check record showed five PASS contexts and zero failures. The two excerpts retained corpus document, scope, source hash, span and unverified legal-status identity.

The live run revealed a gap in the first preflight: excerpt 0 was a standalone `Điều` article heading, while excerpt 1 was substantive. Thus the live request did **not** contain two substantive excerpts, though Gemini quoted the substantive one. The selector previously excluded chapter/section headings but did not recognize standalone article headings. I corrected that filter and added a regression test. Offline replay on the same saved references now selects two substantive excerpts, each matching the accepted query; this corrected pair has not been sent to Gemini.

The existing prompt already instructed Gemini to include the exact quote inside `observation`; this run shows the model did not comply. No prompt or validation change was made based on this single response. The full raw proposal is preserved privately so human review can assess the proposed note.

## Private artifacts and review

The live run is stored under `backend/tests/fixtures/contracts/review_output/2.0-2.2/final_rag_retest/raglive20261101b/` (git-ignored): raw proposal, exact excerpts sent, preflight manifest, durable request ledger, sanitized result, evaluation summary and blank human-review decisions. Original Phase E artifacts were not overwritten.

Human decisions remain blank. The source-backed quote is traceable to the selected excerpt, but the rejected observation is not a reportable legal observation. Legal validity, applicability and usefulness for a student remain unapproved; the references retain their “Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng” label.

## Verification and next step

- Targeted backend tests: **58 passed** across retrieval selection, reasoning, page continuation and provider raw-response capture.
- Ruff: PASS. `git diff --check`: PASS (repository line-ending warnings only).
- The corrected selector has offline coverage. A separate, one-generation live check would be needed to verify Gemini behavior with the corrected pair and any revised prompt; the prior approval budget is fully used, so no such request was sent.

No claim is made about legal correctness or whole-clause completeness.
