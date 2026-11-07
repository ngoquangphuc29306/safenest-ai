# SAFENEST AI — AI Interface Contract

> 2026-10-29: runtime Pydantic tại `backend/app/schemas/reviews.py`, artifact
> [contract_review-1.0.json](schemas/contract_review-1.0.json) và [adapter/worker handoff](../backend/MVP_FRONTEND_AI_HANDOFF.md).
> Đã có prototype lifecycle/mock và test local; không phải actual RAG/LLM hoặc approval mới
> cho HTTP details. OCR dev được giữ nguyên; worker chưa nối persistence helper cũ.

**Version:** 1.1  
**Status:** MVP baseline  
**Schema version:** `1.0`

## 1. Purpose

Define the contract between the AI processing pipeline, worker, database, and API. LLM output is untrusted candidate data and must be validated before storage or display.

## 2. Pipeline

1. Validate file metadata and actual content.
2. Extract embedded PDF text using PyMuPDF when appropriate.
3. Use Gemini Vision OCR for JPEG/PNG and for a PDF whose embedded-text extraction is inadequate. In the current MVP router, the fallback applies to the whole PDF, not a mixed per-page document.
4. Assess extraction quality and page coverage.
5. Retrieve relevant passages from the versioned legal corpus.
6. Generate structured candidate findings using the configured LLM.
7. Validate schema, quotations, legal source IDs, clause metadata, and output limits.
8. Persist results only after checking that the contract remains accessible and is not being deleted.
9. Update review and job states independently.

The LLM provider and model identifier must be configurable. Model availability, pricing, data handling, and structured-output support must be verified before release.

## 3. Review status versus job status

Review status:
- `queued`
- `processing`
- `completed`
- `needs_attention`
- `failed`
- `cancelled`

Job status:
- `queued`
- `running`
- `retry_wait`
- `succeeded`
- `failed`
- `cancelled`

A job can be `succeeded` when processing completes correctly but the document is unreadable and the review is `needs_attention`.

## 4. Input quality

`input_quality` values:
- `acceptable`
- `degraded`
- `unreadable`

Quality assessment should consider:
- Whether text was extracted.
- Page coverage.
- OCR confidence where available.
- Broken or garbled text.
- Missing pages or unsupported document structure.
- Whether quotations can be traced to the extracted content.

Do not treat an OCR confidence score as proof of semantic correctness. If critical numbers, dates, parties, or deposit amounts are ambiguous, state the limitation and avoid definitive findings based on those values.

## 5. Three-Tier Schema Architecture

To prevent schema conflicts across API polling, database persistence, and LLM structured generation, the system standardizes on three distinct schema tiers:

```text
[HTTP Client / Frontend]
        ▲
        │  Tier 1: ContractReviewResponse (API Envelope)
        ▼
[FastAPI Endpoint: GET /reviews/{review_id}]
        ▲
        │  Tier 2: ContractReviewReport (Persisted in contract_reviews.result_json)
        ▼
[Backend Worker / Verification Pipeline]
        ▲
        │  Tier 3: LLMCandidateReport / LLMCandidateFinding (Candidate Output)
        ▼
[LLM: Gemini model selected by server-side configuration]
```

### 5.1. Tier 1 — API Response Envelope (`ContractReviewResponse`)
Used by FastAPI for client polling and status inspection. System fields (`review_id`, `status`, `error_code`, timestamps) reside here, outside the inner report.

```json
{
  "review_id": "uuid",
  "contract_id": "uuid",
  "status": "completed",
  "error_code": null,
  "created_at": "2026-10-24T00:00:00Z",
  "started_at": "2026-10-24T00:00:02Z",
  "completed_at": "2026-10-24T00:00:15Z",
  "report": { ... }
}
```

*Report nullability rule:* `report` is `null` when `status` is `queued`, `processing`, `failed`, or `cancelled`. When `status` is `needs_attention`, `report` may be `null` (if input is completely unreadable) or non-null (if input is degraded but partial analysis succeeded). When `status` is `completed`, `report` is strictly non-null.

### 5.2. Tier 2 — Validated Report Payload (`ContractReviewReport`)
Persisted in `contract_reviews.result_json` (JSONB). This document represents the authoritative, verified analysis. Full OCR text is **not** stored here; raw text is stored separately in `contract_extractions` or private object storage.

```json
{
  "schema_version": "1.0",
  "corpus_version": "corpus-2026-v1",
  "input_quality": "acceptable",
  "document_summary": "Tóm tắt khách quan nội dung hợp đồng dựa trên văn bản trích xuất.",
  "findings": [
    {
      "finding_id": "finding-1",
      "category": "deposit",
      "severity": "high",
      "title": "Mất toàn bộ tiền cọc khi chấm dứt hợp đồng trước hạn",
      "contract_quote": {
        "text": "Bên B chấm dứt hợp đồng trước thời hạn sẽ mất toàn bộ tiền đặt cọc.",
        "page": 2,
        "quote_status": "verified"
      },
      "explanation": "Điều khoản này không phân biệt lỗi và bất lợi nghiêm trọng cho người thuê.",
      "legal_references": [
        {
          "legal_document_id": "00000000-0000-0000-0000-000000000001",
          "document_number": "91/2015/QH13",
          "article_number": "Điều 328",
          "clause_number": "Khoản 2",
          "source_url": "https://example.gov.vn/legal/doc-placeholder",
          "corpus_version": "corpus-2026-v1"
        }
      ],
      "recommended_questions": [
        "Trường hợp bất khả kháng hoặc báo trước 30 ngày có được hoàn lại một phần cọc không?"
      ],
      "recommended_actions": [
        "Đề xuất bổ sung điều khoản báo trước 30 ngày để nhận lại tối thiểu 50% tiền cọc."
      ],
      "limitations": []
    }
  ],
  "overall_assessment": {
    "summary": "Hợp đồng có một số điều khoản bất lợi về tiền cọc và sửa chữa hư hỏng.",
    "overall_risk_level": "medium",
    "limitations": [
      "Trang 3 bị mờ một phần chữ ký và ngày hiệu lực."
    ]
  },
  "disclaimer": "Thông tin chỉ mang tính chất tham khảo, không phải tư vấn pháp lý chính thức."
}
```

> [!NOTE]
> All UUIDs, document IDs, URLs, and legal snippets in examples above are illustrative placeholders only. They do not represent production data or verified legal authorities.
> In the example above, `overall_risk_level="medium"` is compatible with the limitation ("Trang 3 bị mờ một phần chữ ký và ngày hiệu lực") because the remaining clearly extracted text from pages 1–2 provides sufficient reliable evidence to evaluate the primary deposit and repair risks.

### 5.3. Tier 3 — LLM Candidate Output Schema (`LLMCandidateReport` and `LLMCandidateFinding`)
Used exclusively with LLM structured generation (e.g. Gemini `response_schema`). The LLM is an untrusted candidate generator and has **no authority** over system IDs, verification statuses, or database foreign keys.

```json
{
  "document_summary": "string",
  "findings": [
    {
      "category": "deposit",
      "severity": "high",
      "title": "string",
      "quote_candidate_text": "string or null",
      "quote_candidate_page": 2,
      "explanation": "string",
      "cited_law_keywords": ["Điều 328", "tiền đặt cọc"],
      "recommended_questions": ["string"],
      "recommended_actions": ["string"],
      "limitations": ["string"]
    }
  ],
  "overall_summary": "string",
  "overall_limitations": ["string"]
}
```

### 5.4. Enums Specification

- `ReviewStatusEnum` (CONFIRMED):
  `queued`, `processing`, `completed`, `needs_attention`, `failed`, `cancelled`
- `JobStatusEnum` (CONFIRMED):
  `queued`, `running`, `retry_wait`, `succeeded`, `failed`, `cancelled`
- `InputQualityEnum` (CONFIRMED):
  `acceptable`, `degraded`, `unreadable`
- `FindingSeverityEnum` (CONFIRMED):
  `high`, `medium`, `low`, `informational`
  *(Applies to individual findings; strictly distinct from overall risk level).*
- `FindingCategoryEnum` (CONFIRMED):
  `deposit`, `termination`, `rent_and_fees`, `repair_and_damages`, `party_obligations`, `contract_term`, `unusual_clause`, `other`
- `QuoteStatusEnum` (CONFIRMED):
  `verified`, `uncertain`, `unavailable`
- `OverallRiskLevelEnum` (CONFIRMED):
  `high`, `medium`, `low`, `undetermined`
  *(Applies to the entire contract review in `overall_assessment.overall_risk_level`).*
  - **Semantics:**
    - `undetermined` is mandatory when available evidence is insufficient to evaluate overall risk reliably.
    - `input_quality="degraded"` does **not** automatically force `overall_risk_level="undetermined"` if the remaining readable text provides sufficient necessary evidence.
    - Similarly, the presence of a limitation or a blurred scan page does not automatically force `undetermined`; its actual impact on the sufficiency of evidence must be evaluated.
    - A contract must **never** be automatically classified as `low` merely because information is missing or the document cannot be assessed adequately.
    - Finding `severity` and `overall_risk_level` represent different concepts and must not be merged.

### 5.5. Evidence and Legal Verification Rules

#### Quote Verification (`quote_status`)
- **`verified`**: The candidate quote matches the extracted source text verbatim (or within acceptable normalization) and has no discrepancies that alter its meaning.
  > [!IMPORTANT]
  > A string-similarity score (e.g., $\ge 90\%$) is a search heuristic only, **NOT** a sufficient condition for legal verification. Verification must rigorously account for substantive discrepancies involving monetary amounts, dates, party names, negation qualifiers (e.g., "không", "chưa"), or any meaning-changing text. If such discrepancies exist or the quote cannot be located/verified reliably, the quote CANNOT be marked `verified`.
- **`uncertain`**: The text cannot be verified with certainty due to noisy/degraded OCR, ambiguous text, or insufficient evidence to confirm a match.
  > [!WARNING]
  > Never assign `unavailable` merely because OCR quality is too poor to locate the quote. If OCR is degraded or ambiguous, the quote status MUST be `uncertain`.
- **`unavailable`**: The clause, condition, or subject matter being analyzed is definitively absent from the retrievable contract text after checking through the appropriate verification pipeline (e.g. a finding highlighting that a deposit return clause or repair obligation is entirely missing from the contract).
  > [!CRITICAL]
  > When `quote_status == "unavailable"`, quote `text` MUST be `null` or empty string `""`. Backend validation MUST reject any attempt to synthesize or fabricate quote text.

#### Legal References Verification
- The LLM supplies search terms or candidate article references (`cited_law_keywords`). The LLM cannot independently establish authoritative legal citations.
- The retrieval pipeline queries the versioned legal corpus (`legal_chunks` and `legal_documents`).
- Legal references included in the final report must be resolved and validated by the backend against actual records in `legal_documents` where `legal_status = 'verified_active'`.
- The active `corpus_version` must be recorded in every `LegalReference` item and the report payload.
- If no matching verified statute exists in the corpus, `legal_references` must be empty `[]`. A finding without statutory violation must not have a fabricated legal citation.

### 5.6. Field Ownership and Producers

| Object / Field | Producer | Verification Responsibility |
|:---|:---|:---|
| `review_id`, `contract_id` | Backend (DB Engine) | Authoritative database primary/foreign keys |
| `status`, `error_code` | Backend (State Machine) | Authoritative lifecycle engine |
| `schema_version`, `corpus_version` | Backend (Worker) | Injected from deployed system configuration |
| `input_quality` | Worker (Extraction Pipeline) | Evaluated based on OCR confidence, page coverage, and text integrity |
| `findings[].finding_id` | Backend (Worker) | Sequentially generated (`finding-1`, `finding-2`...) |
| `findings[].contract_quote.text` | Extracted Text / OCR | Extracted from document; normalized by worker |
| `findings[].contract_quote.quote_status`| Backend (Worker) | Evaluated via fuzzy matching + critical value assertion against source text |
| `findings[].legal_references` | Retrieval Pipeline (RAG) | Resolved against `legal_documents` (`legal_status='verified_active'`) matching active `corpus_version` |
| `findings[].title`, `explanation` | LLM Candidate | Validated by worker for bounds and schema compliance |
| `findings[].category`, `severity` | LLM Candidate | Validated against confirmed enums |
| `overall_assessment.overall_risk_level` | Backend / LLM | Evaluated based on available evidence; set to `undetermined` only when evidence is insufficient (degraded quality or limitations do not automatically force `undetermined` if sufficient evidence exists) |
| `disclaimer` | Backend | Injected constant legal advisory notice |

## 6. Validation and Bounded Limits

### 6.1. Approved Output Limits (Project Contract Limits)

The following output limits are approved project contract limits and must be enforced consistently across AI validation, API schemas, database storage, and test assertions.

#### A. Report-Level Limits (Apply to the entire review report)
- **Maximum findings per contract review:** At most **30** findings (`max_length=30`). A report may contain fewer than 30 findings when fewer relevant issues are identified. The system must not fabricate findings merely to reach the limit.
- **Document summary (`document_summary`):** **10–1,000 characters** (`min_length=10, max_length=1000`).
- **Overall report summary (`overall_assessment.summary`):** **20–1,500 characters** (`min_length=20, max_length=1500`).

#### B. Finding-Level Limits (Apply to each individual finding)
- **Finding title (`title`):** **5–200 characters** (`min_length=5, max_length=200`).
- **Finding explanation (`explanation`):** **20–2,000 characters** (`min_length=20, max_length=2000`).
- **Maximum legal references per finding (`legal_references`):** At most **5** references (`max_length=5`).
- **Maximum questions per finding (`recommended_questions`):** At most **5** questions (`max_length=5`).
- **Maximum suggested actions per finding (`recommended_actions`):** At most **5** actions (`max_length=5`).

#### C. Item-Level & Evidence-Level Limits
- **Each question or suggested action:** **Maximum 300 characters** (`max_length=300`).
- **Quoted contract text (`contract_quote.text`):** **Maximum 1,000 characters** when present (`max_length=1000`).

#### D. Finding Count Enforcement and LLM Regeneration Policy
1. **Prompting directive:** The LLM prompt must explicitly direct the model to generate a maximum of 30 findings, prioritizing the highest-risk issues.
2. **Backend length validation:** The backend validation engine must inspect `len(candidate.findings)` before accepting any candidate report.
3. **Regeneration on over-limit (max 1 retry):** If candidate output exceeds 30 findings, the backend must reject the candidate and instruct the LLM to regenerate at most once (max 1 retry), with an explicit prompt instruction that the 30-finding ceiling cannot be exceeded.
4. **No automated truncation:** The backend must **not** automatically truncate or drop excess findings based on LLM-suggested severity.
5. **Persistence safeguard:** If the regenerated candidate still exceeds 30 findings, the candidate must **not** be saved to `contract_reviews.result_json`.
6. **Failure policy classification:** After the permitted regeneration retry is exhausted, the review transitions to `failed` with `error_code="SCHEMA_VALIDATION_FAILED"` and `report=null`; the invalid candidate is not persisted. This follows Decision Log D-15 and API_CONTRACT Section 8.4; it is not an open decision.

> [!IMPORTANT]
> Backend validation must enforce these exact limits. No additional limits may be invented without explicit Project Lead approval.

### 6.2. Structural Validation Rules

Backend Pydantic models must enforce:
1. `model_config = ConfigDict(extra="forbid")` to reject any hallucinated fields from LLM output.
2. Cross-field integrity:
   - If `quote_status == "unavailable"`, `text` must be `None` or `""`.
   - If `quote_status == "verified"`, `text` must not be empty.
   - If `legal_references` is populated, each item must match `corpus_version`.
3. Rejection of claims of absolute certainty: findings must be informational risk indicators, not definitive judicial decrees.

## 7. Retrieval and corpus

- Proposed model pending a separate architecture decision: `bkai-foundation-models/vietnamese-bi-encoder`; PostgreSQL + pgvector on Supabase with `vector(768)`. D-16 governs Gemini Vision OCR, not embeddings.
- Direct Sentence-Transformers input must be Vietnamese word-segmented. Ingestion and query encoding must use the same pinned revision and versioned preprocessing pipeline; segmenter/version, chunking and retrieval parameters remain proposals pending AI-team agreement.
- Keep model ID/revision, preprocessing version, segmenter/version, source/chunk hashes and corpus version in metadata. Do not compare vectors from different pipelines merely because both have 768 dimensions.
- The three-table design and permission boundary are proposed in [LEGAL_VECTOR_STORAGE.md](../backend/LEGAL_VECTOR_STORAGE.md); the user confirms the draft and smoke test passed in disposable local scratch only. It is not approved/deployed to cloud and does not implement the RAG pipeline.
- Combine vector retrieval with keyword search where exact legal phrases, article numbers, and clause identifiers matter.
- Retrieve only from documents approved for publication in the corpus.
- Track amendments, effective dates, source URLs, and verification status.
- If no reliable source is retrieved, explicitly report that a legal basis could not be verified.

## 8. Error handling and retries

Classify errors into:
- Invalid input/permanent file error.
- Low-quality extraction requiring attention.
- Transient provider/network error.
- Rate limit or temporary unavailability.
- Invalid model output/schema failure.
- Missing or inconsistent legal-source metadata.
- Cancellation/deletion.

Retry transient failures only, with bounded attempts and backoff. Do not retry permanent validation errors indefinitely. Never hold a database row lock during external provider calls.

## 9. Privacy and observability

- Do not log raw contract text, complete prompts, secrets, or provider credentials by default.
- Store only necessary request metadata and safe error codes.
- Restrict access to extracted text and generated reports.
- Re-check deletion/cancellation immediately before persistence.
- Delete private contract embeddings and all derived output when the source contract is deleted, subject to approved retention exceptions. The shared, curated public-law corpus is separate and must never contain uploaded contract text, personal data or contract-derived embeddings.

## 10. Evaluation before release

Create an evaluation set of at least 20–30 representative anonymized or synthetic Vietnamese contracts. Evaluate:
- OCR/extraction accuracy for names, dates, monetary values, and deposit terms.
- Citation precision and source validity.
- Quote traceability.
- Unsupported legal claims.
- Severity consistency.
- Schema-valid output rate.
- Latency, provider failures, and retry behavior.

Do not claim production-level legal accuracy from a small demonstration set.
