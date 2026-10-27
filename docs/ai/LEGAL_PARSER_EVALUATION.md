# Legal Parser Evaluation

This offline evaluation milestone implements a technical HTML-to-AST parser only. It does not
verify legal sources/status, create chunks, call Gemini, create embeddings, or write to Supabase.
It follows the legal-corpus preparation boundary in `AI_PIPELINE.md` without changing that file.

## Run locally

From `backend` with the virtual environment installed:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m scripts.legal_parser_evaluate parse-fixtures `
  --input app/tests/ai/legal_parser/fixtures/raw_html --output .tmp/legal-parser/predictions
.\.venv\Scripts\python.exe -m scripts.legal_parser_evaluate export-drafts `
  --input app/tests/ai/legal_parser/fixtures/raw_html --output .tmp/legal-parser/drafts
.\.venv\Scripts\python.exe -m scripts.legal_parser_evaluate evaluate `
  --predictions .tmp/legal-parser/predictions --gold .tmp/legal-parser/drafts --output .tmp/legal-parser/report
```

Draft annotations deliberately produce no authoritative accuracy metric. A human reviewer must
change `review_status` to `approved`, verify the exact source hash, structural boundaries, scopes,
parents, quotation boundaries and tables before such metrics are valid.

## Fidelity and review gates

The parser preserves raw input digest, DOM path, deterministic canonical-text spans, every visible
base block, table row/cell/span metadata and source-block ownership. Canonical text is a versioned
serialization; it is not a claim of byte-exact HTML fidelity. Any invalid AST edge, cycle, missing
or duplicate block ownership is rejected. Ambiguous hierarchy, repeated article numbers, tables,
and unresolved quotes remain `needs_review`.

The supplied 20 raw fixtures do not include a trustworthy mapping from filenames/hashes to the
named source IDs in the task or the historical v0.3 result archive. The runner therefore uses
fixture stems as opaque IDs and never labels them as `132934`, `130974`, `134516`, `135139`,
`137463`, or `129591`. Synthetic regression tests exercise those structural scenarios only.
