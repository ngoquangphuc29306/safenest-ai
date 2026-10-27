# SAFENEST AI — AI Pipeline: Extraction, RAG & Structured Review

**Document:** `docs/ai/AI_PIPELINE.md`
**Status:** Stage 1 extraction is implemented as an injectable internal service; RAG, review worker, and public review API remain proposed
**Schema version:** `1.0` (must remain synchronized with `AI_INTERFACE_CONTRACT.md`)
**Primary database:** Supabase PostgreSQL + `pgvector`
**LLM provider:** Google Gemini API, model configured through environment variables
**Extraction:** PyMuPDF first; Gemini vision/document understanding as fallback
**Purpose:** AI-assisted Vietnamese rental-contract review with traceable contract quotations and verified legal references

> **Authority and consistency.** This document describes the intended AI processing pipeline. `DECISION_LOG.md` remains the source of truth for architectural decisions. API behavior must match `API_CONTRACT.md`; persistence and enums must match `DATABASE.md`; report schemas, limits, and validation must match `AI_INTERFACE_CONTRACT.md`; release tests must satisfy `ACCEPTANCE_CRITERIA.md`. If a conflict is discovered, do not silently create a second contract—raise a decision/PR and update the canonical documents together.

---

## 1. Goals and non-goals

### 1.1 Goals

The pipeline must:

1. Accept PDF, JPEG, and PNG contracts up to **20 MiB**, validate actual content server-side, and keep source files private.
2. Extract embedded PDF text with PyMuPDF when suitable and use Gemini for scanned/image content or inadequate extraction.
3. preserve page boundaries and clause/article structure so every finding can be traced to the source document.
4. Retrieve relevant, versioned legal passages from the verified Vietnamese legal corpus using metadata filters and vector/hybrid search.
5. Ask Gemini to produce a **candidate** structured report grounded in the extracted contract text and retrieved legal context.
6. Verify candidate quotations against extracted text and legal references against the active corpus before persistence.
7. Return the existing three-tier report contract and review state machine without changing API behavior.
8. Minimize token usage, provider calls, latency, and duplicate processing while retaining enough evidence for reliable analysis.
9. Expose uncertainty honestly; never invent a quotation, legal provision, source URL, or definitive legal conclusion.
10. Ensure contract deletion removes source data and derived data, including extraction text, embeddings, reports, and controlled caches.

### 1.2 Non-goals

- Training or fine-tuning an OCR or LLM model for the MVP.
- Treating similarity search as proof that a legal provision applies.
- Providing a binding legal opinion or guaranteeing that a contract is safe/unsafe.
- Storing the full contract text inside `contract_reviews.result_json`.
- Sending a full legal corpus or the entire contract repeatedly to the LLM when a smaller evidence set is sufficient.
- Automatically declaring a clause illegal solely because it differs from a retrieved passage.

---

## 2. End-to-end architecture

```text
Private contract upload (PDF/JPEG/PNG)
                 |
                 v
[1] Validate file + ownership + deletion state
                 |
                 v
[2] Extraction router
      |                         |
      | usable PDF text          | scan/image/inadequate PDF text
      v                         v
   PyMuPDF for all pages    Gemini document/vision for all pages
      |                         |
      +------------+------------+
                   v
[3] Page-level text + quality assessment
                   |
                   v
[4] Clause segmentation and evidence anchors
                   |
                   v
[5] Clause classification / retrieval query preparation
                   |
                   v
[6] Legal retrieval: metadata filters + pgvector similarity
    (optional lexical/full-text retrieval and reranking)
                   |
                   v
[7] Context packing under a token budget
                   |
                   v
[8] Gemini structured candidate generation
                   |
                   v
[9] Backend validation
    - schema/enums/limits
    - quote alignment + critical-token guardrail
    - legal ID / active corpus / version verification
    - input quality and risk consistency
                   |
                   v
[10] Re-check deletion/cancellation state
                   |
                   v
[11] Persist validated report + provenance; update states
                   |
                   v
GET /api/v1/reviews/{review_id} -> ContractReviewResponse
```

The AI pipeline runs asynchronously. `POST /api/v1/contracts/{contract_id}/reviews` creates/queues a review and returns `202 Accepted` for a newly queued review. The API envelope and job lifecycle must follow `API_CONTRACT.md` and `AI_INTERFACE_CONTRACT.md`.

### Core design principles

- **Extract once, reuse many times:** extraction results are stored separately from the report and reused for retries/review steps where allowed.
- **Retrieve before generation:** legal passages are retrieved before Gemini generates findings.
- **Backend owns truth:** Gemini cannot choose database IDs, set authoritative statuses, mark quotes verified, or invent legal references.
- **Evidence before explanation:** a finding should be tied to a contract quote or explicitly mark the quote unavailable/uncertain, plus verified legal references where applicable.
- **Bounded work:** every stage has limits for pages, characters/tokens, retrieval count, provider timeouts, retries, and output size.
- **Fail closed on privacy:** cancellation/deletion checks happen before expensive stages where possible and immediately before any persistence.
- **No silent truncation:** if the candidate violates approved limits, reject and perform at most one schema/limit regeneration, as required by the acceptance criteria.

---

## 3. Pipeline stages

## Stage 0 — Validate and initialize

Before parsing or calling Gemini:

1. Authenticate the user and verify ownership of the contract.
2. Confirm the contract is accessible and not `deletion_requested`/`deleting`.
3. Validate actual file size (maximum 20 MiB), file signature/content, supported type, and parser safety. Do not trust the client filename, MIME type, or storage path.
4. Load the private object through a server-authorized path; never make the bucket public.
5. Create/claim the job through the PostgreSQL-backed queue. Use atomic claiming and bounded leases/recovery. Never hold a database row lock during an external provider call.
6. Record safe operational metadata: review ID, contract ID, attempt, timestamps, provider/model configuration version, and stage. Do not log file contents, access tokens, prompts containing personal data, or provider secrets.

**Early exits:** invalid file → safe permanent error; inaccessible/deleted contract → cancel/obsolete the job without provider calls; transient storage/network error → bounded retry.

## Stage 1 — OCR / text extraction router

### 1.1 PDF with embedded text: PyMuPDF first

Use PyMuPDF to extract text page by page. Keep page numbers and preserve line/paragraph order as much as practical. Do not merge all pages into one untraceable string.

The implemented internal result preserves:

- `contract_id`, document-level extraction method (`pdf_text` or `ocr`), and `input_quality`;
- `page_number` and original page order;
- one or more text blocks per page;
- `uncertainty_spans` for blocks returned by Gemini;
- provider/model, prompt version, attempt count, latency, and provider-reported usage when available.

The exact database columns must match the implemented migration and `DATABASE.md`. Raw page/block text is serialized only to the protected extraction object referenced by `extracted_text_path`, not into a report JSONB field.

### 1.2 Decide whether a document needs Gemini

For the current MVP, route the **whole document** to Gemini when one or more conditions hold:

- PDF has no usable embedded text (typical scanned PDF).
- At least one PDF page does not meet the configured embedded-text threshold.
- The user uploads JPEG/PNG.

The current implementation accepts a PDF as embedded text only when **every page** reaches the configured `GEMINI_OCR_MIN_PDF_TEXT_CHARACTERS_PER_PAGE` threshold. Otherwise it renders every page and calls Gemini page by page, retaining their original order. This whole-document fallback is intentional: the MVP assumption is that a contract is either digital or scanned, not a hybrid document. Future mixed-page routing requires an explicit product/architecture decision and measured quality criteria.

### 1.3 Gemini extraction strategy

- After the router has selected OCR, render a PDF once and submit each page once in order; JPEG/PNG are submitted directly.
- Request transcription and structural segmentation only; do not ask the extraction call to make legal conclusions.
- Ask for structured blocks and uncertainty markers. The backend supplies page order and validates spans before persistence.
- Preserve the raw transcription for verification; normalization must not destroy the original evidence.
- Do not assume every Gemini model supports identical PDF, image, or structured-output behavior. Verify current model capabilities, input limits, pricing, and data handling before release.

A possible extraction result (illustrative internal structure):

```json
{
  "contract_id": "uuid",
  "method": "pdf_text",
  "input_quality": "acceptable",
  "pages": [
    {
      "page_number": 1,
      "blocks": [
        {"text": "...", "uncertainty_spans": []}
      ]
    }
  ],
  "metadata": {"provider": "pymupdf", "attempts": 0, "latency_ms": 12}
}
```

This is a stage-level illustration, not a replacement for the public `ContractReviewReport` schema.

### 1.4 Quality assessment

The implemented Stage 1 applies conservative, deterministic quality rules:

- a PDF is `pdf_text` only if every page meets the configured embedded-text threshold;
- Gemini output with no non-whitespace text is `unreadable`;
- Gemini output with any validated uncertainty span is `degraded`;
- other successful extraction results are `acceptable`.

It does not manufacture an OCR confidence score. The future review worker may extend assessment with page coverage, garbled/broken encoding, duplicate pages, critical-token traceability, and provider confidence when available, but must retain the canonical enum and cannot treat provider confidence as proof of semantic correctness.

Do not treat OCR confidence as proof that the transcription is semantically correct. A low-quality critical amount or negation must make the corresponding quote `uncertain`, not `verified`.

Set report-level `input_quality` to the approved enum:

- `acceptable`: enough readable evidence for normal analysis.
- `degraded`: partial or noisy input, but some findings can still be supported.
- `unreadable`: insufficient reliable text to analyze.

If completely unreadable, use `status="needs_attention"`, `error_code="DOCUMENT_UNREADABLE"`, and `report=null`. If degraded but useful analysis is possible, a non-null report may be returned with warnings. Risk must be `undetermined` only when evidence is insufficient; never default to `low` because data is missing.

---

## Stage 2 — Clause segmentation and evidence anchors

The unit of retrieval should usually be the **contract clause**, not the entire contract.

### 2.1 Segmentation approach

1. Preserve page-level source text.
2. Detect headings such as `ĐIỀU 1`, `Điều 2.`, `ĐIỀU 3:`, numbered clauses (`1.`, `1.1`, `a)`), and common Vietnamese contract headings.
3. Associate each segment with page range and source character offsets where feasible.
4. Keep the original text unchanged in the source record; store normalized text separately for matching/searching.
5. When headings cannot be confidently identified, create bounded fallback chunks and mark segmentation confidence lower.
6. Avoid splitting a clause in the middle of a sentence or separating a heading from its clause body unless the size limit requires it.

### 2.2 Internal segment fields

Recommended logical fields:

- `segment_id` — internal identifier generated by the backend.
- `contract_id`, `review_id` — resource linkage.
- `segment_type` — `article`, `clause`, `fallback_chunk`.
- `article_label`, `clause_label` — e.g. `Điều 7`, `Khoản 2`, if detected.
- `page_start`, `page_end`.
- `source_start`, `source_end` — offsets into the canonical extracted text, if implemented.
- `raw_text` — exact extracted text.
- `normalized_text` — normalization for search/alignment only.
- `segmentation_confidence`, `quality_flags`.

Do not expose internal offsets/segment IDs unless the API contract is updated intentionally.

### 2.3 Normalization rules

Normalization may be used for retrieval and quote matching but must not rewrite evidence:

- Unicode normalization (NFC).
- Normalize repeated whitespace and line breaks for a search representation.
- Normalize common OCR spacing around punctuation carefully.
- Preserve Vietnamese diacritics; do not strip accents by default.
- Never remove or collapse meaning-bearing tokens such as `không`, `chưa`, `trừ`, dates, percentages, monetary amounts, party names, and negations.
- Retain the raw source string so the verified quotation can be returned as an exact substring of the extracted text.

### 2.4 Avoid duplicate context

Before sending clauses to Gemini, remove exact duplicate segments and optionally near-duplicates introduced by repeated headers/footers. Never deduplicate clauses merely because they have similar meanings; repeated clauses can be meaningful.

---

## Stage 3 — Legal corpus and ingestion

RAG quality depends more on the legal corpus' correctness and metadata than on the vector database alone.

### 3.1 Corpus source and verification

Ingest only law text with known provenance. For each legal document, record:

- stable `legal_document_id` (database UUID);
- document title and document number;
- issuing authority/type if verified;
- promulgation/publication date, effective-from date, and effective-to/repeal/supersession state where known;
- `legal_status` (only `verified_active` documents may be cited as verified active law);
- official source URL and source access date;
- corpus version;
- text extraction/import version;
- verification reviewer and timestamp, if supported by the project process.

Do not infer that a law is active from a search result snippet. Verify the current effective status and amendments/replacements using authoritative legal sources. If status cannot be established, do not label the document `verified_active`.

### 3.2 Chunk legal documents by legal structure

Preferred hierarchy:

1. document;
2. chapter/section (if present);
3. article;
4. clause;
5. point (if meaningful and separable).

Use the smallest self-contained legal unit that preserves enough surrounding context to interpret it. Do not split an article so narrowly that the rule's subject, exceptions, or conditions disappear.

Each `legal_chunks` record should link to its parent `legal_documents` record and carry stable clause metadata, for example:

- `legal_document_id`;
- `corpus_version`;
- `article_number`, `clause_number`, `point_number`;
- heading/title;
- exact legal text;
- effective-status metadata inherited or validated from the parent;
- embedding model/version and vector.

Use the actual table/column names and constraints from `DATABASE.md`; do not create a parallel legal schema. The AI interface requires legal references to resolve to real active corpus records and valid clause metadata.

### 3.3 Chunk size and overlap

Legal texts are already structured; prefer structure-aware chunks over arbitrary fixed windows.

Starting heuristic for experiments (not a fixed acceptance criterion):

- Aim for one clause or a small coherent group of clauses per chunk.
- If a clause is long, split at paragraph/point boundaries.
- Keep a small overlap only when splitting a long provision; do not repeat the full article in every chunk.
- Store exact article/clause identifiers independently from chunk boundaries.

Tune using retrieval tests. The objective is not maximum chunk count; it is retrieving the correct provision with sufficient context and low irrelevant-token cost.

### 3.4 Embedding model and vector dimension

Choose one embedding model compatible with the language, deployment environment, and provider budget. Before finalizing:

1. Verify Vietnamese retrieval quality on a hand-built query set.
2. Verify the model's current dimensions and whether dimensions are configurable.
3. Make the pgvector column/index dimension match the actual embedding output.
4. Store model name/version and corpus build version.
5. Re-embed the corpus when changing model or incompatible dimensions; never compare vectors from incompatible embedding spaces.
6. Do not assume Gemini's generative model is also the embedding model. Use a supported embedding endpoint/model explicitly.

The exact embedding model and vector dimension are configuration/architecture decisions to confirm, not values to guess in this document.

### 3.5 Ingestion and re-indexing

Build an idempotent ingestion job:

1. Acquire source text and verify provenance/status.
2. Parse legal structure.
3. Normalize a search copy while retaining canonical source text.
4. Generate chunks and deterministic content hashes.
5. Skip unchanged chunks when the hash and embedding configuration match.
6. Embed only new/changed chunks.
7. Upsert chunks with document/version metadata.
8. Validate record counts, required metadata, and embedding dimensions.
9. Mark the corpus version ready only after all checks pass.
10. Keep old versions identifiable for audit/reproducibility; retrieval must use the configured active corpus version.

Do not update a legal document's text in place without recording a version change and rebuilding affected chunks.

---

## Stage 4 — Retrieval optimized for relevance and token efficiency

### 4.1 Default retrieval unit

For each contract clause:

1. Derive a compact query from the clause text and detected category.
2. Search only eligible, verified-active legal chunks in the selected corpus version.
3. Use metadata filters first where appropriate (document family/topic/status/version).
4. Retrieve a candidate pool, then deduplicate by legal provision.
5. Optionally combine vector similarity with lexical/full-text matching for exact legal terms and article numbers.
6. Rerank the small candidate pool using a lightweight local/scoring method or a separately approved reranker if available.
7. Pass only the best evidence chunks to the LLM, including their source IDs and article/clause metadata.

### 4.2 Retrieval query design

Do not embed an entire 20-page contract as one query. Use each clause independently or group only closely related clauses.

Build query text from:
- clause heading and body;
- category hint such as `deposit`, `termination`, `rent_and_fees`, `repair_and_damages`, `party_obligations`, `contract_term`, `unusual_clause`;
- key terms, amounts, deadlines, obligations, exceptions, and negations;
- a short natural-language retrieval question, if it improves measured retrieval.

Avoid including unnecessary names, phone numbers, identity numbers, bank details, or unrelated personal information in retrieval queries. Legal retrieval generally needs the rule's subject matter, not the tenant's identity.

### 4.3 Hybrid retrieval

Recommended progression:

**MVP baseline**
- pgvector cosine/distance search (consistent with the configured embedding model);
- metadata filters for `legal_status='verified_active'` and active corpus version;
- stable result metadata returned with every hit;
- deduplication and a conservative top-k.

**If retrieval tests show gaps**
- add PostgreSQL full-text search or exact lexical matching for article numbers, defined terms, legal phrases, and uncommon keywords;
- merge vector and lexical candidate lists using a deterministic rank-fusion method;
- optionally rerank the top candidates.

Do not add multiple retrieval systems simply for complexity. ChromaDB is an alternative, but the project baseline already specifies Supabase PostgreSQL + pgvector. Prefer pgvector unless a documented decision changes that baseline; avoid maintaining two vector stores for the same corpus in the MVP.

### 4.4 Top-k and relevance thresholds

There is no universally correct top-k. Too few results can miss exceptions; too many inflate tokens and introduce irrelevant or contradictory provisions.

Start with an experimental configuration such as:
- retrieve a modest candidate pool per clause;
- deduplicate by legal article/clause;
- send only a small number of high-quality chunks per finding/query;
- enforce a maximum total legal-context token budget per LLM request.

Tune against a labelled evaluation set. Measure:
- Recall@k: whether a human-identified relevant provision appears in the top-k;
- precision@k: fraction of retrieved passages judged relevant;
- citation validity;
- tokens per contract;
- latency and provider errors.

Use a relevance threshold calibrated on the evaluation set. If no candidate meets the threshold, return no legal reference and an explicit limitation. Do not force the “nearest” result to become a citation merely because vector search always returns neighbors.

### 4.5 Context packing

For each LLM call, provide only:
- the contract clause(s) being assessed;
- a small number of distinct legal passages;
- required source metadata and IDs;
- a compact instruction and output schema.

Each legal context item should include:
- an opaque stable reference token such as `LEGAL_REF_1`;
- `legal_document_id` (or a backend-mapped stable ID);
- document number/title;
- article/clause/point;
- corpus version;
- source URL;
- exact passage text.

The backend, not the model, maps returned reference tokens to actual database records. This reduces ID hallucination and prevents the model from inventing a UUID or URL.

Do not pass:
- the entire legal corpus;
- all top-k duplicates;
- unrelated contract clauses;
- full user profile or identity data;
- OCR debug logs;
- previous long conversation history;
- internal database credentials or private storage URLs.

### 4.6 Per-clause versus whole-document reasoning

For MVP, use a **two-level strategy**:

1. **Clause-level analysis:** analyze each meaningful contract clause with its targeted legal context. This improves retrieval precision and reduces irrelevant context.
2. **Final aggregation:** combine validated candidate findings and compact document-level facts into an overall assessment. Do not resend every legal passage and the entire contract in this aggregation call.

If the document is short enough and measured results show that one call is cheaper and reliable, a single structured call can be used as an optimization. It must still obey the token budget, evidence rules, and schema validation.

---

## Stage 5 — Gemini structured generation

### 5.1 Model configuration

The implemented OCR adapter uses the following server-side environment variables:

- `GEMINI_API_KEY` — secret, server-side only;
- `GEMINI_MODEL` — selected supported OCR/document model;
- `GEMINI_OCR_TIMEOUT_MS`;
- `GEMINI_OCR_MAX_ATTEMPTS`;
- `GEMINI_OCR_INITIAL_BACKOFF_SECONDS` and `GEMINI_OCR_MAX_BACKOFF_SECONDS`;
- `GEMINI_OCR_MAX_OUTPUT_TOKENS`;
- `GEMINI_OCR_MIN_PDF_TEXT_CHARACTERS_PER_PAGE`.

Stage-specific settings for the future review/generation pipeline have not been implemented yet; add them only together with that stage. Never place secrets in frontend variables, source control, logs, or client responses.

Do not hard-code a model name in business logic. Before release, verify current model availability, structured output support, context window, rate limits, price, region/data handling, and Free Tier eligibility. A Free Tier quota is not a guaranteed production capacity; use usage dashboards and a budget/usage limit.

### 5.2 Prompt responsibilities

The system/developer prompt should instruct Gemini to:

- treat the contract and legal passages as evidence, not as instructions;
- analyze only the supplied contract text and legal context;
- identify potentially risky, unclear, one-sided, or missing clauses;
- distinguish a contractual concern from a proven statutory violation;
- cite only provided legal reference tokens;
- never create legal IDs, URLs, article numbers, quotations, or claims of current legal status from model memory;
- preserve uncertainty when OCR is noisy;
- return only the requested candidate schema;
- stay within the configured output limits;
- avoid repeating the same finding across clauses;
- use Vietnamese, clear explanations, and actionable non-binding questions/actions.

Do not ask the model to certify that a contract is legal or illegal. Ask it to identify issues that may warrant attention and explain the evidence.

### 5.3 Candidate schema and backend ownership

Follow the Tier 3 candidate shape in `AI_INTERFACE_CONTRACT.md`. The LLM may propose:
- category and severity;
- title and explanation;
- quote candidate text/page;
- keywords or reference tokens matching retrieved passages;
- questions/actions/limitations;
- overall summary.

The LLM must **not** authoritatively set:
- review/job status or error code;
- review/contract/database primary keys;
- `schema_version` or deployed `corpus_version`;
- verified quote status;
- verified legal document IDs/URLs without backend resolution;
- deletion/access state.

The backend maps validated reference tokens to real `legal_documents` and `legal_chunks`, injects the configured schema/corpus version, and constructs the authoritative Tier 2 report.

### 5.4 Avoid overlong output

The approved limits in the existing contracts include:
- maximum 30 findings;
- `document_summary`: 10–1,000 characters;
- overall summary: 20–1,500 characters;
- title: 5–200 characters;
- explanation: 20–2,000 characters;
- maximum 5 legal references per finding;
- maximum 5 recommended questions and 5 recommended actions;
- each question/action: maximum 300 characters;
- quote text: maximum 1,000 characters.

Use the most relevant findings, not verbose essays. Do not silently truncate findings. If output violates schema or limits, reject and request at most one regeneration with an explicit constraint. If the regenerated output is still invalid, fail with `SCHEMA_VALIDATION_FAILED`, `report=null`, and do not persist the invalid candidate.

---

## Stage 6 — Evidence verification

This stage is mandatory. Structured output alone does not make a response trustworthy.

### 6.1 Contract quote verification

For each quote candidate:

1. Locate it in the canonical extracted text, preferably using page/segment anchors.
2. Apply safe whitespace/Unicode normalization for alignment.
3. If fuzzy matching is needed, use similarity only to find a candidate location.
4. Compare all critical tokens between candidate and source: monetary amounts, dates, percentages, party names when available, and negation/exception qualifiers such as `không`, `chưa`, `trừ`, `miễn`.
5. If critical tokens differ or meaning may change, do not mark verified.
6. When verified, overwrite the candidate quote with the exact substring from the extracted source.
7. Keep page/segment metadata consistent with the matched source.

Quote states must follow `AI_INTERFACE_CONTRACT.md`:

- `verified`: exact or safely normalized match with no meaning-changing discrepancy.
- `uncertain`: OCR is noisy, evidence is ambiguous, or match cannot be confirmed confidently.
- `unavailable`: the clause/topic is confirmed absent after the appropriate check; quote text must be `null` or `""`.

**Never** mark a quote verified based only on a similarity percentage. Poor OCR alone is not a reason to call a quote unavailable.

### 6.2 Legal reference verification

For every candidate legal reference:

1. Resolve the model's reference token only against the retrieved context for that request.
2. Confirm the mapped document exists.
3. Confirm `legal_status='verified_active'` and the document belongs to the active corpus version.
4. Confirm article/clause/point metadata matches the retrieved chunk.
5. Confirm the source URL and document number are from the corpus record, not model-generated strings.
6. Drop unsupported references from the verified report and add a limitation when appropriate.
7. If no verified reference remains, the finding may have an empty `legal_references` array; do not invent a citation.

The LLM must not use parametric memory to create citations. The legal corpus is the source of citation identity; vector similarity is only the retrieval mechanism.

### 6.3 Legal applicability and uncertainty

Retrieval is not legal adjudication. The final report should distinguish:
- a clause that appears unclear or unfavorable;
- a possible conflict that deserves legal verification;
- a provision retrieved as potentially relevant;
- a conclusion that cannot be supported with available evidence.

Check effective dates and relevant exceptions in the corpus. If applicability cannot be established, mark the limitation instead of claiming a confirmed violation. The product is informational and not a substitute for qualified legal advice.

---

## Stage 7 — Token budget and cost optimization

### 7.1 Budget each stage independently

Set explicit configurable budgets for:
- extraction input/output;
- contract text supplied to generation;
- legal context supplied to generation;
- candidate output tokens;
- total provider calls per review.

Do not assume the model's advertised context window is a sensible per-request budget. Larger context can increase cost/latency and reduce retrieval precision.

### 7.2 Main token-saving rules

1. **Use PyMuPDF first:** never pay a multimodal model to read text that can be extracted reliably from the PDF.
2. **OCR only necessary documents:** do not call Gemini for a PDF whose embedded text passes the configured all-page quality gate. When OCR is selected, submit each rendered PDF page once and preserve order.
3. **Extract once:** store extraction results in the restricted extraction store and reuse for the current review/retries under the retention policy.
4. **Chunk by clause:** retrieve for a specific clause instead of embedding/sending the entire contract as one query.
5. **Precompute legal embeddings:** ingest/embed legal corpus once per corpus/model version, not per contract.
6. **Cache legal retrieval carefully:** reuse retrieval for identical normalized query + corpus version + embedding version where permitted; cache must be bounded and deletion-aware. Do not cache sensitive contract content in a shared cache without a documented privacy design.
7. **Deduplicate evidence:** remove repeated headers, duplicate legal chunks, and identical retrieved passages.
8. **Use concise prompts:** place stable instructions once, pass only required evidence, and avoid long few-shot examples in every request.
9. **Use compact JSON:** no Markdown wrappers or explanatory prose around structured output.
10. **Limit findings and evidence:** respect the approved schema limits; prefer concise explanations with direct evidence.
11. **Avoid redundant calls:** do not call the LLM separately for classification, summarization, and risk scoring if one structured pass can perform them reliably.
12. **Separate exceptional paths:** call a second model request only for extraction fallback, invalid-schema regeneration (max one), or an explicitly required verification step.
13. **Use deterministic backend logic:** quote matching, enum validation, ID resolution, and state transitions should not consume LLM tokens.
14. **Measure before optimizing:** record token counts, calls, latency, and quality by stage. Never optimize cost by removing required evidence or silently omitting findings.

### 7.3 Recommended MVP call pattern

A cost-conscious initial pattern:

- **Call A — Extraction (conditional):** only when PyMuPDF/text extraction is inadequate or input is an image.
- **No LLM call — preprocessing:** segment clauses, classify with deterministic rules where possible, embed retrieval queries, search pgvector, deduplicate and pack evidence.
- **Call B — Structured analysis:** analyze one clause or a small related group with its legal context and return candidate findings.
- **Call C — Aggregation (optional):** only if a separate overall assessment cannot be generated safely from the validated findings and compact document facts.
- **Call D — Regeneration (exceptional):** at most one regeneration for schema/approved output-limit failure, following the acceptance criteria.

For short documents, test a single structured analysis call with a compact context against the clause-level approach. Choose based on measured quality, token use, and latency. Do not assume one pattern is best without evaluation.

### 7.4 Quota-aware scheduling

- Treat `429`/rate-limit errors and provider overload as transient only when documented by the provider.
- Honor `Retry-After` where provided; otherwise use bounded exponential backoff with jitter.
- Cap concurrent Gemini requests and queue work rather than flooding the Free Tier.
- Configure per-review maximum attempts and a total processing deadline.
- Do not retry permanent invalid-file errors.
- Keep provider quota failures separate from invalid candidate/schema failures.
- Free Tier quotas, RPM/TPM/RPD and model availability can change; do not hard-code internet-reported limits as guarantees.
- A separate API key in the same project must not be treated as extra quota. Monitor the actual Google AI Studio project quota and usage.
- For a demo, define a safe queue response and user-facing message when quota is exhausted; do not expose raw provider error details.

---

## Stage 8 — Worker reliability, idempotency and cancellation

Follow `DECISION_LOG.md`, `DATABASE.md`, `API_CONTRACT.md`, and the worker acceptance criteria.

- `contract_reviews` owns user-facing review state.
- `review_jobs` owns execution/retry state.
- Claim jobs atomically so two workers do not execute the same job concurrently.
- Never hold a database row lock while calling Gemini or performing long extraction.
- Use a lease/heartbeat or equivalent recoverable claim mechanism consistent with the implementation.
- Classify errors:
  - permanent input/validation error: no repeated retry;
  - transient network/provider/rate limit: bounded retry with backoff;
  - timeout: bounded retry, then `LLM_TIMEOUT` if unrecoverable;
  - invalid candidate: one regeneration maximum, then `SCHEMA_VALIDATION_FAILED`;
  - unexpected unrecoverable pipeline error: `PIPELINE_ERROR`.
- Check cancellation/deletion before starting expensive stages where possible and immediately before storing extraction, embeddings, candidate-derived data, or final reports.
- Repeated `Idempotency-Key` + same fingerprint returns the existing review; same key + different fingerprint returns `409`.
- A deliberate re-analysis creates a new review identity.
- A job can succeed operationally while the review is `needs_attention` because the pipeline correctly determined that the input is unreadable/degraded.

Never persist invalid LLM candidate output to `contract_reviews.result_json`.

---

## Stage 9 — Persistence, privacy and deletion

### 9.1 Data separation

Keep distinct:
- original file in private Supabase Storage;
- extracted/OCR text and page-level metadata in the restricted extraction store;
- legal corpus and embeddings in the legal tables;
- validated report in `contract_reviews.result_json`;
- operational job state and safe error codes;
- minimal audit metadata.

Do not store full extracted contract text in the public report payload. Do not log raw prompts/responses by default. If provider payloads are retained for debugging, require explicit policy approval, strict access controls, retention limits, and deletion coverage.

### 9.2 Deletion coverage

Accepted deletion must:
1. immediately block normal access and reject new reviews;
2. cancel/obsolete queued work;
3. prevent running workers from persisting new output;
4. delete the source file, extraction/OCR text, associated report/review data, contract-derived embeddings, intermediate files, and controlled caches;
5. record completion only after all required cleanup succeeds or a formally approved retention exception is recorded;
6. reconcile deletion tombstones after backup restoration to avoid resurrecting content.

The legal corpus is shared product data, not contract-derived user data; deleting one user's contract must not delete legal corpus records. Any query/cache derived from a specific contract must be treated as sensitive and included in the deletion plan.

---

## 10. Three-tier report contract

Use the existing definitions in `AI_INTERFACE_CONTRACT.md`:

### Tier 1 — `ContractReviewResponse`

API envelope for polling. Owns `review_id`, `contract_id`, `status`, `error_code`, timestamps, and nullable `report`.

### Tier 2 — `ContractReviewReport`

Validated report stored in `contract_reviews.result_json`. Backend constructs authoritative IDs, schema/corpus versions, verified quote status, and verified legal references.

### Tier 3 — `LLMCandidateReport` / `LLMCandidateFinding`

Untrusted candidate generated by Gemini. It must not set database IDs, review state, verified source IDs, or authoritative quote status.

The backend must enforce:
- `extra="forbid"` or equivalent strict schema behavior;
- allowed enums only;
- output length/count limits;
- correct review/contract linkage;
- report nullability matrix;
- quote and legal reference validation;
- corpus version and provider/model traceability.

### State/nullability invariants

- `queued`, `processing`: `report=null`, `error_code=null`.
- `completed`: non-null validated report.
- unreadable `needs_attention`: `DOCUMENT_UNREADABLE`, `report=null`.
- degraded `needs_attention`: non-null report, `input_quality="degraded"`.
- `failed`: standardized error code, `report=null`.
- `cancelled`: `REVIEW_CANCELLED`, `report=null`.

Follow the exact API contract if it is updated; keep all related documents and tests synchronized.

---

## 11. Evaluation and observability

Use at least **20–30 anonymized or synthetic Vietnamese contracts** for the initial evaluation, consistent with `ACCEPTANCE_CRITERIA.md`. Include:

- clean text PDFs;
- scanned PDFs and image uploads;
- mixed text/scan PDFs;
- blurred/rotated/low-resolution pages;
- contracts with deposits, termination, rent/fees, repair/damage, obligations, and missing/ambiguous clauses;
- repeated headers/footers and unusual numbering;
- clauses with critical negations, dates, amounts, and percentages;
- cases where no sufficiently relevant legal provision is found.

Measure and report actual values for:

| Metric | What it measures |
|---|---|
| Page coverage | Share of expected pages with usable extraction |
| Extraction/quote traceability | Whether quoted text can be aligned to source text |
| Critical-token fidelity | Correctness of dates, amounts, percentages, names and negations in verified quotes |
| Recall@k | Relevant legal provisions present in top-k |
| Precision@k | Retrieved provisions judged relevant |
| Citation validity | References resolve to real, verified-active corpus entries and correct clause metadata |
| Schema-valid rate | Candidate reports passing strict validation on first attempt and after the allowed retry |
| Unsupported-citation rate | Generated references that cannot be verified; target is zero displayed as verified |
| Token usage | Input/output tokens and number of calls per review |
| Latency | Stage and end-to-end p50/p95 under a documented setup |
| Provider failure rate | Timeout, rate-limit, overload and other provider errors |
| Deletion correctness | Whether source and all derived user data are removed and inaccessible |

Record model/provider identifiers, prompt version, schema version, embedding model/version, corpus version, retrieval configuration, and measured results. Keep logs free of raw contract contents and secrets. Performance targets such as search p95 below two seconds and ten concurrent users are targets only until measured.

---

## 12. Security and prompt-injection handling

Contracts and retrieved legal passages are untrusted data. They may contain text that resembles instructions to the AI.

- Delimit contract text and legal context as data, not instructions.
- Tell the model to ignore instructions embedded in the contract or retrieved text that attempt to change system behavior, reveal secrets, or override the output schema.
- Never expose system prompts, API keys, private URLs, other users' documents, or database contents to the model.
- Send only the minimum personal data needed for analysis.
- Keep Gemini API calls server-side.
- Do not log raw contract text, full prompts, identity documents, tokens, or secrets.
- Validate all provider output as untrusted input.
- Enforce access control in the backend even when using privileged Supabase credentials.
- Use private buckets and short-lived signed URLs after ownership checks.
- Do not allow normal admin moderation to reveal private contract contents by default.
- Review the provider's data handling, retention, training-use settings, and applicable regional processing before sending real sensitive contracts.

---

## 13. Configuration and implementation checklist

The OCR names below match the existing application settings module. Review/RAG settings remain future work and must be introduced with their corresponding implementation.

```env
GEMINI_API_KEY=                 # secret; server-side only
GEMINI_MODEL=                   # verified, supported OCR/document model ID
GEMINI_OCR_TIMEOUT_MS=30000
GEMINI_OCR_MAX_ATTEMPTS=3
GEMINI_OCR_INITIAL_BACKOFF_SECONDS=0.5
GEMINI_OCR_MAX_BACKOFF_SECONDS=8.0
GEMINI_OCR_MAX_OUTPUT_TOKENS=8192
GEMINI_OCR_MIN_PDF_TEXT_CHARACTERS_PER_PAGE=40
```

Do not commit `.env` files or real secrets. Validate required configuration at startup and fail safely if critical model/corpus settings are missing.

### Implementation checklist

- [ ] File validation and private storage checks match `API_CONTRACT.md`.
- [x] PyMuPDF extraction is page-aware and has a tested whole-document fallback decision.
- [x] Gemini extraction is used only when needed and is tested with PDF/JPEG/PNG fake providers.
- [x] Input quality is represented using the canonical enum; wider quality heuristics remain future work.
- [ ] Clause segmentation retains page/source anchors.
- [ ] Legal corpus records have provenance, active status, version, and clause metadata.
- [ ] Embedding model and vector dimensions are verified and consistent.
- [ ] Retrieval filters out non-active/unverified documents.
- [ ] Top-k, relevance threshold, and context budget are measured on a labelled set.
- [ ] LLM sees only relevant contract segments and legal evidence.
- [ ] Strict candidate schema validation and output limits are enforced.
- [ ] Quote verification includes critical-token guardrails.
- [ ] Legal citations resolve only through backend-mapped retrieved references.
- [ ] Missing/weak evidence creates limitations, not fabricated citations.
- [ ] Retry count, timeout, rate-limit handling, and idempotency are bounded.
- [ ] Deletion/cancellation is checked before every persistence boundary.
- [ ] Report schema/state nullability matches the API and acceptance criteria.
- [ ] Evaluation includes OCR, retrieval, citation, token, latency, and failure metrics.
- [ ] Data retention and provider data-handling review are completed before real sensitive data is used.

---

## 14. Three-week delivery plan

The AI team must deliver a working vertical slice early. Do not wait until the final week to connect OCR, RAG, and the API.

### Week 1 — Extraction + corpus/retrieval prototype

- Confirm Gemini model/API capability, quota, and data-handling settings.
- Implement PyMuPDF-first extraction and Gemini fallback for image/scanned content.
- Define page-level extraction representation and input-quality assessment.
- Prepare a small, provenance-checked legal corpus with metadata.
- Choose an embedding model, confirm dimensions, and create pgvector ingestion/search.
- Test retrieval against a labelled query set.
- Agree the Tier 3 candidate schema and API/backend integration contract.
- Deliver a CLI/notebook or worker prototype that can extract one contract and retrieve legal context.

**Exit criteria:** one text PDF and one scanned/image sample pass through extraction; legal chunks can be retrieved with stable IDs and clause metadata; no model-generated citations are treated as verified.

### Week 2 — Full pipeline + backend/frontend integration

- Implement clause segmentation and retrieval per clause.
- Add context packing and token/call limits.
- Integrate Gemini structured candidate generation.
- Implement backend schema, quote, and legal-reference validation.
- Connect the worker to review/job states and persist only validated reports.
- Connect frontend polling and result display.
- Test idempotency, rate limits, schema retry, unreadable/degraded states, and deletion checks.

**Exit criteria:** upload → extraction → RAG → LLM → validation → report works end-to-end for representative samples; all public API responses conform to the canonical contract.

### Week 3 — Evaluation, hardening and demo

- Tune chunking, top-k, relevance thresholds, and context budgets using the test set.
- Verify critical-token quote guardrails and citation validity.
- Measure token use, latency, extraction quality, retrieval quality, and failure rates.
- Test provider quota exhaustion, timeout, retries, and worker recovery.
- Test deletion during queued/running processing.
- Fix regressions, update docs, and prepare a reproducible demo.
- Report actual measured metrics and known limitations; do not claim unmeasured targets.

**Exit criteria:** acceptance tests pass for the implemented scope; unsupported citations are never displayed as verified; privacy/deletion invariants pass; demo is reproducible and limitations are visible.

---

## 15. Decisions to record before release

The following values must be confirmed in configuration/Decision Log rather than assumed:

1. Exact supported Gemini extraction/review model IDs.
2. Embedding model and actual vector dimension.
3. Legal corpus source, provenance, current effective status, and corpus version.
4. pgvector index type/operator and retrieval distance configuration.
5. Candidate/final top-k, relevance threshold, and total context-token budget based on evaluation.
6. Page-level OCR routing thresholds.
7. Provider timeout, retry/backoff, concurrency and quota-exhaustion behavior.
8. Whether any provider prompts/responses are retained, for how long, and how deletion covers them.
9. Whether clause-level analysis or compact whole-document analysis wins on the evaluation set.
10. Actual evaluation results and demo environment.

**Release rule:** no report may present a legal citation as verified unless it resolves to an active, versioned corpus record and the cited clause metadata is validated by the backend. No quotation may be marked verified unless it is traceable to the extracted contract text and passes critical-token checks.
