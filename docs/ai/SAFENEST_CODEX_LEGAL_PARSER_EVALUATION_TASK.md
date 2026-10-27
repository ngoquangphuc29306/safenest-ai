# SAFENEST AI — Codex Implementation Task: Legal Parser Evaluation & Hardening

**Task ID:** `LEGAL-PARSER-EVAL-001`  
**Status:** Ready for implementation (evaluation milestone only)  
**Owner approval required for:** changes to API/database contracts, policy thresholds, or legal-source verification rules  
**Scope:** Evaluate and harden the existing Legal HTML Parser v0.3 using labelled gold data; prepare a safe handoff for later hierarchical chunking. **Do not implement embeddings/pgvector/retrieval in this task.**

## 1. Role and goal

Act as a Senior AI Engineer and Senior Python/Backend Engineer. Implement a **reproducible Legal Parser Evaluation Suite** for SAFENEST's Vietnamese-law corpus. A parser that emits valid JSON is not necessarily correct; its hierarchy, quoted amendments, document scopes, tables, and source text must be objectively checked before use in Legal RAG.

**Primary deliverable:** code, annotation fixtures, evaluation CLI/reports, regression tests, and a short evaluation guide. Do not stop after a plan; make and test changes in the repository if the required source files are available.

## 2. Mandatory reading and authority

Before touching code:

1. Read root `AGENTS.md`.
2. Read **unchanged** `docs/ai/AI_PIPELINE.md`, especially Stage 3 (Legal corpus & ingestion) and Stage 4 (retrieval).
3. Read `docs/ai/LEGAL_HTML_PARSER_SPEC.md` if present (otherwise locate the supplied `SAFENEST_LEGAL_HTML_PARSER_SPEC.md`).
4. Read `docs/architecture/DECISION_LOG.md`, `docs/ai/AI_INTERFACE_CONTRACT.md`, `docs/architecture/DATABASE.md` or the actual database contract location, and relevant testing conventions.
5. Inspect actual codebase to locate existing dataset adapters, parser, CLI, test framework, and output schemas.

**Precedence:** approved project decisions/contracts > this task > suggestions. Do not silently edit `AI_PIPELINE.md` or invent database tables, enums, statuses, public endpoints, or legal validity rules. Explain inconsistencies before changing conflicting behavior.

## 3. Known experiment and baseline facts

- Dataset candidate: `th1nhng0/vietnamese-legal-documents` (`metadata`, `content`, `relationships`); parser operates on `content_html`, joined on stable dataset ID where available.
- Available local prototype artifacts (copy into a safe local dev/test fixture area if not already in repository):
  - `safenest_legal_parser_v03.py`
  - `raw_html_files.zip` (20 raw HTML fixtures)
  - `SAFENEST_Legal_Parser_v03_results_sample.zip` (v0.3 JSON + summary)
  - `SAFENEST_LEGAL_HTML_PARSER_SPEC.md`
- v0.3 sample result: 20 documents; `NEEDS_REVIEW=14`, `PROTOTYPE_UNVERIFIED=5`, `REJECTED=1`. These are **workflow diagnostics, not measured parsing accuracy**.
- `lossless_block_coverage=true` does **not** establish source-character fidelity. All 20 sample reports have `content_fidelity_verified=false`.
- Known cases requiring explicit evaluation:
  - `132934`: amendment of Clause 6, Article 4; quoted points `a/b/c` must remain within the quoted amendment subtree, not become ordinary points of the amending decision.
  - `130974`: a new amendment instruction such as `5. Khoản 2, Điều 11 được sửa đổi...` must not be classified as a quoted clause from the previous amendment; preserve inferred boundary diagnostics.
  - `134516`: main decision and attached regulation both contain `Điều 1`; use distinct legal scopes and stable parent references.
  - `135139`: empty HTML source -> rejected, zero indexable legal provisions.
  - `137463`: repeated `Điều 22` in one scope -> flag and verify against original; **do not auto-renumber**.
  - `129591`: unclosed amendment quote -> unresolved/needs human review; do not silently guess the closure.

If these artifacts are not in the workspace, **report exactly which are missing**; do not reconstruct historical test results or silently fetch a different dataset snapshot. Continue implementing independent code/tests where feasible.

## 4. In scope / out of scope

### In scope

- Audit and reuse the current parser instead of rewriting it wholesale.
- Define **human-reviewable gold annotation schema** for legal nodes, hierarchy, scope, quote/amendment status, table structure, and source spans.
- Build deterministic annotation export/templates directly from source HTML/parser outputs; no fabricated ground truth.
- Build a CLI or existing-project-compatible script that compares parser predictions with manually verified gold labels.
- Detect discrepancies and emit a detailed, reviewable report (JSON + human-readable Markdown or HTML, per document).
- Fix **only confirmed** P0 parser defects with regression tests; preserve backward-compatible outputs where practical.
- Add validation gates and a safe handoff format for a later chunker; do not index data.
- Make a repeatable suite that runs entirely offline against the provided fixtures.

### Out of scope

- Embeddings, Gemini calls, Supabase pgvector, HNSW, reranking, or legal review report generation.
- Automatically consolidating amendments into a legally effective text, or declaring document versions legally valid.
- Unapproved DB migrations or changes to deployed APIs.
- Automatically publishing/indexing documents in `PROTOTYPE_UNVERIFIED` or `NEEDS_REVIEW`.
- Any LLM-generated gold annotations presented as human truth.

## 5. Data and safety invariants

1. Preserve raw HTML verbatim with source digest, origin, parser version, and transformation provenance.
2. Build a canonical ordered representation of source-visible text with traceable DOM/text offsets; record precisely how whitespace and HTML entities are normalized for comparison. **Never claim byte-exact or character-exact fidelity using token count alone.**
3. Preserve every meaningful source block, including `unclassified`; skipping an unclassified block is a potential content-loss defect.
4. Treat `amendment_instruction`, `quoted_provision`, and `amendment_target` as distinct concepts; the latter must not be resolved authoritatively without external verification.
5. Scope every article/paragraph to the correct document or attachment. Duplicate article numbers in different scopes may be valid; duplicates inside the same scope need review.
6. Preserve tables as structured rows/cells with rowspan/colspan and reading-order metadata, not only flattened text.
7. An AST edge must point to an existing node in the same document, obey allowed parent types and scope rules, and be acyclic.
8. On ambiguity: mark `NEEDS_REVIEW`/unresolved according to existing conventions; **never silently fix law numbering, fill absent clauses, or assume current legal effect**.
9. Parser structural acceptance and official legal-source/effective-status verification are **separate gates**. Do not equate them.
10. Do not call paid APIs or upload the corpus/fixtures to third parties in automated tests.

## 6. Gold annotation contract (logical schema; not a DB migration)

Design a versioned fixture format (JSON/JSONL) with at least:

```json
{
  "annotation_version": "1.0",
  "document_id": "132934",
  "source_sha256": "<hash computed from exact HTML bytes>",
  "annotator": "PENDING_HUMAN",
  "review_status": "draft",
  "nodes": [
    {
      "gold_node_id": "g-001",
      "kind": "amendment_instruction",
      "label": "1",
      "scope_id": "main",
      "parent_gold_node_id": "g-article-1",
      "source_block_indices": [11],
      "source_text": "1. Khoản 6 Điều 4 được sửa đổi, bổ sung như sau:",
      "quoted": false,
      "notes": "Human must verify all fields before approval"
    }
  ],
  "reviewed_by": null,
  "reviewed_at": null
}
```

This illustrates **structure only** and is **not** approved gold truth. Keep source spans and parent links optional/unresolved when there is not enough evidence. The comparison command must refuse to report authoritative accuracy from `draft`/unreviewed annotations.

Specify how to handle nodes that span multiple HTML blocks and table cells. Prefer stable source-anchored matching over comparing random autogenerated node UUIDs.

## 7. Evaluation requirements

Report **separately**, at document level and aggregated over reviewed examples:

- **Source coverage:** share of source-visible spans/block text represented in predictions; detect omissions, duplicates, reordering and mutations with normalization differences explicitly documented.
- **Node classification:** precision, recall, F1 per type (`article`, `clause`, `point`, `amendment_instruction`, `quoted_provision`, `table`, etc.) using a defensible source-span matching policy; confusion matrix.
- **Parent accuracy:** exact matched parent among gold-verified nodes; report unresolved predictions separately (never count them as correctly linked).
- **Scope accuracy:** correct `scope_id` / type for matched nodes; handle distinct scope IDs by semantic key rather than hardcoded generated ID.
- **Amendment/quotation boundary accuracy:** opening, closing, and scope of quoted content, plus false assignment of new amendment instructions.
- **Table integrity:** rows/cells ordering, span metadata and textual coverage on reviewed table fixtures.
- **Critical failures:** missing/changed negations (`không`, `chưa`, `trừ`), quantities, dates, legal references, text under wrong article/scope, orphan edges, and cycle detection.
- **Case-level report:** expected vs predicted, source location, severity (`P0` / `P1` / `P2`), clear remediation hint.

Never report accuracy values for cases without approved gold labels. Explicitly separate **automated structural checks**, **human-reviewed ground-truth metrics**, and **unresolved source/legal-status concerns**.

## 8. Validation gates & proposed acceptance criteria

These are **proposed evaluation gates**, not evidence that the prototype has passed them or permission to publish law:

- **P0 — fail:** any text omission/mutation affecting reviewed legally material content; incorrect parent/scope assignment; quoted provision turned into the amending document's own provision; false amendment target; unsafe auto-renumbering; indexable chunk created from empty/unverified input.
- **P0 — fail:** invalid parent references/cycles, cross-document node leakage, incorrect section scope that confuses distinct articles.
- **P1 — needs review:** unresolved quote boundary, table whose semantic cells cannot be reconstructed, repeated numbering in source.
- **P2 — tracked:** formatting variations that do not alter reviewed meaning, supported by source offsets.
- **Pass for parser structural gate:** on *reviewed fixture scope only*, no known P0 defects, source coverage correctly verified with explicit comparison, deterministic output, all unresolved issues surfaced. Do not assume a sample pass implies full-corpus correctness.
- **Separately required for any production legal citations:** provenance, verified active corpus version and applicability checking under existing SAFENEST documentation.

Do **not** invent acceptance percentages or make automatic promotion to `verified_active` based on model confidence.

## 9. Mandatory offline tests and fixtures

Implement parametrized fixtures/tests for:

1. Ordinary decision with articles and paragraph continuations (`131249`).
2. Amendment with quoted points `a/b/c` (`132934`).
3. Multiple sequential amendment instructions with inferred quote boundary (`130974`).
4. Attached regulation containing a second `Điều 1` (`134516`).
5. Empty HTML (`135139`).
6. Duplicate `Điều 22` within one scope (`137463`) — diagnostic expected, no auto-fix.
7. Unclosed quotation (`129591`) — unresolved expected.
8. Table with header, merged cells, content-bearing rows, signatures/layout-only rows.
9. Unclassified text between an article heading and the next article — must not disappear.
10. Input malformed HTML, nested tags, unusual whitespace, HTML entities, Unicode diacritics, no trailing closing tags.
11. Source span overlap, orphan parent, cross-scope parent and cycle injections — validator must reject.
12. Repeated runs produce deterministic logical IDs/order and equivalent report values.
13. Draft/unreviewed annotation cannot be used to claim ground-truth accuracy.

Use representative snippets as code fixtures where full dataset files are unavailable; label synthetic fixtures explicitly. Automated CI tests must not require Hugging Face network access or paid Gemini calls.

## 10. Engineering and implementation guidance

- Respect `AGENTS.md`: SOLID, simple composition, small typed functions, testable injection points, no gratuitous design-pattern scaffolding.
- Suggested logical responsibilities (adapt to actual project layout): `source_loader`, `dom_blocks`, `structure_parser`, `ast_validator`, `annotation_io`, `prediction_matcher`, `metrics`, `reporter`, and `cli`.
- Prefer Python standard library + existing BeautifulSoup/lxml/Pydantic/pytest dependencies; inspect environment before adding new packages.
- Use pathlib, typed dataclasses/Pydantic or existing repo models. Keep deterministic IDs from document/scope/source span rather than runtime randomness.
- Avoid holding the entire Hugging Face corpus in RAM. Evaluation on 20 fixtures runs offline; corpus-wide profiling is separate and should stream/batch.
- Preserve original parser output and schema compatibility; add new diagnostic fields additively where possible.
- Ensure no production endpoint or existing OCR workflow is changed in this milestone.

## 11. Work plan for Codex

**Phase A — Inspect**: locate sources/docs, list actual files and versions, review v0.3 logic and existing fixtures; identify provenance and unanswered questions. Provide a concise plan, then proceed.

**Phase B — Gold template**: create annotation schema plus export utility that produces reviewable draft annotations from parser predictions and source HTML. Keep all `review_status=draft`; do not self-approve them.

**Phase C — Evaluator**: implement source-anchored matching, coverage checks, parent/scope metrics and human-readable diff reports. Errors must be actionable.

**Phase D — Regression / targeted fixes**: run on 20 fixtures; add the test cases above; correct confirmed P0 issues. Do not erase unknowns just to improve counts.

**Phase E — Release readiness**: package a CLI command and documentation describing how a person approves gold labels; generate an evaluation summary distinguishing tested, unreviewed and rejected documents.

## 12. Expected deliverables

- Parser code updates, if confirmed defects are found, with focused tests.
- Versioned gold annotation schema and draft annotation templates for priority docs (`132934`, `130974`, `134516`, `135139`, `137463`, `129591`).
- Evaluation CLI, e.g. `python -m <actual_module> evaluate --predictions <dir> --gold <dir> --output <dir>` (adapt to real package naming; **do not invent paths as if they already exist**).
- JSON and Markdown evaluation reports, including per-case diagnostics and metrics only for human-reviewed gold.
- A short `LEGAL_PARSER_EVALUATION.md` documenting run commands, source fidelity definition, annotation workflow, known risks, and current quality gate status.
- Final handoff note: files modified, commands executed, actual test results, measurable quality, unresolved warnings, and what is still required **before hierarchical chunking**.

## 13. Stop/go criteria

**GO** only for the following *next engineering step*: once reviewed P0 structural failures are fixed, begin a **separate** Hierarchical Legal Chunking specification and offline experiment using **accepted, source-traceable AST nodes**.

**NO-GO** for automated embedding/indexing or legal citations until source fidelity, structure, provenance, legal version/effective status, and downstream evaluation all pass their separate approval gates.

## 14. Codex instruction to execute

> Read the repository's `AGENTS.md`, authoritative docs and available parser v0.3 artifacts first. Implement the evaluation and hardening milestone above **in code**, with offline deterministic tests. Preserve `AI_PIPELINE.md` exactly as-is. Do not stop after presenting a plan. Do not begin pgvector, embedding, retrieval, or legal consolidation. Report missing source fixtures truthfully, never fabricate human gold labels or accuracy results, and provide a final change/test report.
