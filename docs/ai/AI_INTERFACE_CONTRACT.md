# SAFENEST AI — AI Interface Contract

**Version:** 1.1  
**Status:** MVP baseline  
**Schema version:** `1.0`

## 1. Purpose

Define the contract between the AI processing pipeline, worker, database, and API. LLM output is untrusted candidate data and must be validated before storage or display.

## 2. Pipeline

1. Validate file metadata and actual content.
2. Extract embedded PDF text using PyMuPDF when appropriate.
3. Use OCR for scanned pages or inadequate text extraction.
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

## 5. Output schema

The following is the logical response contract. The implementation must define strict Pydantic models and JSON Schema, including required fields, enum values, string limits, and array limits.

```json
{
  "schema_version": "1.0",
  "review_id": "uuid",
  "status": "completed",
  "document_summary": "Short summary grounded in extracted text",
  "input_quality": "acceptable",
  "findings": [
    {
      "finding_id": "string",
      "category": "deposit",
      "severity": "medium",
      "title": "Short finding title",
      "contract_quote": {
        "text": "Verbatim extracted text",
        "page": 2,
        "quote_status": "verified"
      },
      "explanation": "Explanation of the issue and uncertainty",
      "legal_references": [
        {
          "legal_document_id": "uuid",
          "document_number": "verified identifier",
          "article_number": "verified article",
          "clause_number": null,
          "source_url": "https://official-source.example",
          "corpus_version": "version-id"
        }
      ],
      "recommended_questions": [
        "Question the tenant can ask the landlord"
      ],
      "recommended_actions": [
        "Practical action to consider"
      ],
      "limitations": []
    }
  ],
  "overall_assessment": {
    "summary": "Non-definitive assessment",
    "limitations": []
  },
  "disclaimer": "Informational assistance only; not legal advice."
}
```

The example illustrates structure only. Example URLs and identifiers must never be stored as real citations. The implementation must validate source URLs and IDs against actual retrieved corpus records.

### Enums

`severity`:
- `high`
- `medium`
- `low`
- `informational`

`category`:
- `deposit`
- `termination`
- `rent_and_fees`
- `repair_and_damages`
- `party_obligations`
- `contract_term`
- `unusual_clause`
- `other`

`quote_status`:
- `verified`
- `uncertain`
- `unavailable`

A finding requiring a legal citation must not claim a verified legal basis when the citation is missing or invalid. A non-legal practical observation may be returned without a legal citation if clearly labeled.

## 6. Validation requirements

Backend validation must check:
- Exact supported `schema_version`.
- Matching `review_id`.
- Valid enums and bounded field lengths.
- Maximum finding count and maximum text sizes.
- Valid page numbers where known.
- Quotations against extracted source text, allowing only documented normalization.
- Every legal document ID exists in the corpus version used.
- Article/clause metadata belongs to the referenced document.
- Source URL and corpus version match stored metadata.
- No fabricated citations or unsupported claims of legal certainty.

If a quotation cannot be verified, mark it uncertain or omit it. Do not silently rewrite it into a purported verbatim quote.

## 7. Retrieval and corpus

- Use the configured Vietnamese embedding model and matching 768-dimensional vector schema.
- Keep embedding model identity and corpus version in metadata.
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
- Delete embeddings and all derived output when the source contract is deleted, subject to approved retention exceptions.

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