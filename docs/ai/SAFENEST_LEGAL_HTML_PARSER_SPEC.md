# SAFENEST AI — Legal HTML Structure Parser & Integrity Validation Specification

**Document ID:** `SAFENEST-LEGAL-PARSER-SPEC`  
**Version:** `0.1.0` — Proposed technical specification  
**Date:** 2026-10-27  
**Status:** Proposal — requires project review before implementation  
**Recommended repository location:** `docs/ai/LEGAL_HTML_PARSER_SPEC.md`  
**Scope:** Legal corpus ingestion, Stage 3 preparation; **not** contract OCR/contract clause segmentation  
**Source of truth:** Original `docs/ai/AI_PIPELINE.md`, particularly Stage 3.1–3.5, Stage 4, and canonical project `DECISION_LOG.md`, `DATABASE.md`, `AI_INTERFACE_CONTRACT.md`. This document supplements rather than modifies those files.

## 1. Objective and operating principle

Build a deterministic, auditable parser that converts legally sourced Vietnamese HTML documents into a structured legal document tree, with enough provenance to generate safe legal-search chunks later. **Do not chunk raw HTML immediately.** A successful parser must maintain the exact legal text, article/paragraph/point hierarchy, reading order, table structure, unresolved sections, and explicit uncertainty.

Three entities must remain separate:

1. **Canonical source** — immutable raw HTML and original authoritative source reference.
2. **Parsed legal units** — ordered, traceable structural AST with faithful source text.
3. **Search/embedding chunks** — separately generated retrieval artifacts; may carry parent titles/context, but are never canonical quotations.

No LLM rewrite, paraphrase, deduced article number, automatically invented missing provision or legal-validity inference may become canonical content.

## 2. Requirements traceability / boundaries

| Requirement | Basis | Implementation decision |
|---|---|---|
| Hierarchy document → chapter/section → article → clause → point | `AI_PIPELINE.md` Stage 3.2 | Preserve hierarchy; tolerate absent levels |
| Parent/child references and article/clause identity | Stage 3.2–3.3 | Stable IDs and source spans |
| Immutable raw text distinct from normalized search copy | Stage 2.3 and Stage 3.3 | Two representations and provenance |
| Verified-active, versioned corpus only for authoritative citations | Stage 3.1, Stage 4 | Ingestion cannot self-approve sources |
| Idempotent import and versioned builds | Stage 3.5 | Source hash, parser version, manifest |
| pgvector embedding dimensionality | Stage 3.4 | Out of scope until parser passes QA |
| Exact DB columns and migrations | `DATABASE.md` | Do not invent or migrate production schema in this task |
| Output report/LLM evidence | `AI_INTERFACE_CONTRACT.md` | Out of scope; parser does not set verified legal refs |

**Included:** dataset schema mapping, HTML parsing, table serialization, structure detection, legal unit AST, text preservation and validation, review flags, fixtures, offline CLI/API boundary, build manifest.  
**Excluded:** contract OCR, legal advice, Gemini extraction, semantic rewrite, embedding, pgvector tables/indexes, legal-status verification, automatic consolidation of amended law, retrieval, and public API changes.

## 3. Input dataset and provenance

Dataset: `th1nhng0/vietnamese-legal-documents`, https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents, currently listed as CC BY 4.0. Verify access, license obligations, provenance, revision, and upstream source independently before production use.

Dataset configurations (current release):

- `metadata`, split `data`: documents keyed by **string** `id`; includes `title`, `so_ky_hieu`, `loai_van_ban`, `ngay_ban_hanh`, `ngay_co_hieu_luc`, `ngay_het_hieu_luc`, `tinh_trang_hieu_luc`, `co_quan_ban_hanh`, `linh_vuc`, `nguon_thu_thap`, etc.
- `content`, split `data`: string `id`, string `content_html`. Some metadata records have no HTML; some HTML documents are empty or malformed.
- `relationships`, split `data`: `doc_id`, `other_doc_id`, `relationship`. These are **document-level claims from a snapshot**, not verified provision-level amendments; dangling targets are possible.
- `legacy_metadata`/`legacy_content`: separate historical schemas. **Do not silently merge** them into the current ingestion batch.

### 3.1 Dataset adapter contract

- Join `metadata.id == content.id` as **opaque strings**; do not assume numeric integer IDs.
- Preserve raw metadata values and record source dataset **revision/commit**, config/split, retrieval timestamp, input row ID and SHA-256 of UTF-8 HTML bytes.
- Detect duplicate/conflicting `id` records; identical duplicates can be logged/deduplicated, conflicting duplicates are quarantined.
- Missing content, blank/minimal HTML, missing required metadata, or malformed input yield an explicit failure/review record, **not** fabricated text.
- Maintain relationship data separately for later verified linking. Never infer exact amended article/point from a document-level relationship.
- Prefer streaming/bounded batch IO; single HTML rows may be very large. Enforce configurable size, parse time and memory limits.
- Store raw HTML in controlled-access storage according to corpus retention/source policies. Do not log whole documents.
- `tinh_trang_hieu_luc` is **source metadata**, not proof of `verified_active`; no parser operation can set the authoritative verified-active flag.

## 4. Processing flow and quality gates

```text
Dataset reader (revision-pinned, bounded)
    │
    ├── metadata record ── validate ID/required provenance
    ├── content_html  ── record raw bytes/hash
    └── relationships ── separate, unresolved relation store
    │
    ▼
Safe HTML parser (DOM + ordered text/table blocks)
    │
    ▼
Legal structure detector (document/chapter/section/article/clause/point)
    │
    ▼
Legal AST + unassigned content + source references
    │
    ▼
Integrity validator + review flags
    │
    ├── ACCEPTED_FOR_CHUNKING (technical pass only)
    ├── NEEDS_REVIEW
    └── REJECTED
    │
    ▼
Versioned, auditable parser artifacts
    │
    ▼ (separate later stage; legal source approval required)
Hierarchy-aware chunk generation → embedding → pgvector
```

**Fail-closed rule:** malformed, missing, orphaned or unverifiable legal content must not silently disappear and must not be labeled citation-ready. Technical parse success does not imply legally verified source/effectiveness.

## 5. HTML parsing and faithful text representation

### 5.1 Input safety

- Treat HTML as untrusted data. Never execute JavaScript, embedded scripts, styles or event handlers; do not automatically fetch linked resources, external entities, images or remote CSS.
- Parse with a deterministic, pinned HTML library (`lxml` or Beautiful Soup backend approved by the team). Do not use a headless browser unless there is a documented test-based need.
- Remove non-content `head`, `script`, `style` elements from the **derived content view only**; keep original HTML immutable.
- Distinguish decorative/administrative header/footer from legal provisions conservatively. Do not drop ambiguous content automatically.
- Decode HTML entities for derived text while retaining exact source HTML; preserve Vietnamese accents, monetary figures, dates, negations and punctuation.

### 5.2 Ordered block extraction

Produce an ordered stream of blocks (not an immediate flattened string): `heading_candidate`, `paragraph`, `list_item`, `table`, `table_row`, `table_cell`, `line_break`, `other_text`. Capture `source_dom_path` and an ordinal index, and preserve meaningful `<br>` as a boundary. Avoid duplicate text caused by parsing a parent node and all descendants separately.

Every meaningful text span must belong to exactly one base block in document order. For tables, retain header cells, row/column coordinates, `rowspan`/`colspan` and footnotes. If table structure is malformed, preserve a fallback representation and flag it for review. Tables may contain operative rules; **never discard them**.

### 5.3 Text fidelity

- `raw_html`: original bytes/text as fetched; immutable.
- `canonical_text`: deterministic readable serialization of the parsed block stream, **not** a claim of byte-identical HTML text; explicitly preserve block separators and table markers. Version the serializer.
- `search_text`: NFC and whitespace-normalized derivative used only for matching/indexing; do not remove Vietnamese diacritics or meaning-bearing tokens.
- `source_locator`: document ID + block ordinal + DOM path + optional source offsets **only when offsets can be validated**. Do not invent exact byte offsets from a DOM parser.
- For every AST text node, retain exact string slice/span in the **canonical_text serialization** when available. If a node cannot be mapped reliably, flag `source_alignment_unavailable`.
- Round-trip/integrity validation compares canonical serialization against the ordered block inventory under a documented normalization policy. Character-perfect recovery of raw HTML is **not** assumed.

## 6. Structure detection (deterministic rules first)

### 6.1 Hierarchy and supported formatting

Recognize optional headings `PHẦN`, `CHƯƠNG`, `MỤC`, `TIỂU MỤC`, `Điều 1.`, `Điều 1:`, `Điều 1 -`, `Điều 1a`, etc., case/whitespace variations; Arabic and applicable Roman numbering for parent headings. Recognize clause starts such as `1.`, `2.`, `10.` **only in legal-article context**; recognize point starts such as `a)`, `b)`, `đ)`, or other observed patterns **only in clause context**. Regex examples are heuristics, not universal rules.

Do not mistake dates (`01/01/2026`), document numbers (`12/2026/NĐ-CP`), decimal figures (`3,5`), enumeration within tables, or cross-references (`theo khoản 2 Điều 5`) for new structural sections. Use surrounding block context and deterministic precedence.

### 6.2 State-based parsing

Build a state machine with an ancestor stack, supporting omitted levels. Example: a new `Điều` closes the current article subtree; a new clause attaches to the current article; a new point attaches to the current clause. Some articles are unnumbered or have a single undivided paragraph — preserve those as article body rather than inventing `Khoản 1`.

Keep text preceding the first article as `preamble` / `unassigned` with source links. Preserve signatures, appendices, forms and annexes in separate typed sections. Annex tables must not be attached to an unrelated preceding article.

### 6.3 Mixed/ambiguous cases

- A clause may span multiple `<p>` or `<div>` tags: merge contiguous paragraphs when the state and structure justify it.
- A point can have continuation paragraphs or nested list items: retain all under the same point until a validated sibling/ancestor heading.
- When header recognition conflicts with a table or a citation, prefer a flagged `unknown` block over confident but wrong hierarchical assignment.
- Preserve important introductory language (`Các trường hợp sau ...`) and trailing exceptions (`trừ trường hợp ...`) with the governing parent clause/article. Record a `context_dependency` for retrieval expansion; do not paraphrase.
- Detect cross-references in a **separate annotations pass**. Store literal observed mentions and possible targets; ambiguous targets remain unresolved until verified.

### 6.4 Confidence and review

Output deterministic rule IDs and review flags, not fabricated probabilistic confidence. Suggested flags:

`empty_body`, `no_article_detected`, `ambiguous_heading`, `orphan_clause`, `orphan_point`, `unexpected_numbering`, `unassigned_text`, `table_parse_uncertain`, `source_alignment_unavailable`, `content_coverage_mismatch`, `oversized_document`, `malformed_html`, `unresolved_cross_reference`.

A finding of `no_article_detected` is not automatically wrong for every legal document type; route to review or alternative format handler, not silent rejection.

## 7. Intermediate data contract (logical, NOT a database migration)

### 7.1 LegalDocumentAST

```json
{
  "source": {
    "dataset": "th1nhng0/vietnamese-legal-documents",
    "dataset_revision": "<pinned-revision>",
    "config": "content",
    "source_document_id": "131249",
    "raw_html_sha256": "<sha256>",
    "metadata_id": "131249"
  },
  "parser_version": "0.1.0",
  "canonical_text_sha256": "<sha256>",
  "status": "needs_review",
  "nodes": [
    {
      "node_id": "<deterministic-id>",
      "kind": "article",
      "label_raw": "Điều 1.",
      "number_raw": "1",
      "title_raw": "<exact observed heading or null>",
      "parent_id": null,
      "order": 10,
      "source_blocks": [12, 13, 14],
      "canonical_text_span": [1045, 1872],
      "raw_text": "<verbatim canonical segment>",
      "children": ["<child-id>"],
      "flags": []
    }
  ],
  "unassigned_block_ids": [],
  "issues": [{"code": "<flag>", "severity": "warning", "block_id": 7}],
  "integrity": {
    "missing_block_ids": [],
    "duplicate_block_ids": [],
    "source_coverage_ratio": 1.0
  }
}
```

This is an **internal illustrative DTO**, not the canonical `DATABASE.md` schema. Production implementation should use project naming conventions and precise Pydantic types; replace placeholders with observed values only. Node identifiers may derive from source ID + parser version + structural path/block ordinal and must remain deterministic for identical inputs.

### 7.2 Required node fields

- `node_id`, `kind` (`preamble`, `part`, `chapter`, `section`, `subsection`, `article`, `clause`, `point`, `appendix`, `table`, `unknown`), `parent_id`, ordered children/ordinal;
- raw observed heading/number/title and exact text; normalized **separate** labels for retrieval;
- source blocks, locator/path and canonical text spans if validated;
- flags, parser rule IDs, no false legal status;
- optional dependency/cross-reference **annotations** with verification state.

Invariants: single owning parent (except root); no cycles; unique node IDs; deterministic traversal order; text does not vanish in unassigned nodes; source-block ownership is explicit even when nested AST nodes reference context.

## 8. Integrity validation / fail conditions

Run validations on both ordered block stream and AST. Report every check with machine-readable codes and human-readable summaries.

**Hard failures / reject or quarantine**

- Missing/unreadable HTML with no approved alternate source.
- Duplicate conflicting source IDs, document-to-content mismatches, invalid input/resource limits.
- Parser loses any nonempty legal text block, creates unsourced content, or changes meaning-bearing symbols during text derivation.
- Structural cycle, duplicate ownership of a base block, overlapping conflicting source spans, nondeterministic output for same input/version.
- Source hash mismatch, output corruption or impossible traversal.

**Needs review / not citation-ready**

- Ambiguous heading or uncertain hierarchy; orphaned clause/point.
- Table/header semantics lost, ambiguous reading order, unsupported formatting.
- Suspected missing annex, unresolved amendment/cross-reference, inconsistent numbering not established as intentional.
- Unknown or unverified provenance/current legal status (legal approval gate separate from parsing).

**Pass criteria (technical parser only)**

- All meaningful input blocks are either assigned **once** or explicitly preserved as `unassigned` (never silently dropped).
- Concatenated ordered base-block texts recover `canonical_text` under **versioned serialization**, including explicit table markers.
- All detected legal units can be traced to source blocks, original source document ID, exact strings and valid parent links.
- Deterministic rerun produces identical normalized AST JSON and hashes under the pinned environment.
- Accepted test fixture has no blocking issues. *An accepted parser result is not automatically an authoritative legal citation.*

The validator must **not** report `100% semantic preservation` solely because all text characters are present. Structural and legal semantic acceptance require additional human-reviewed fixtures and retrieval-context tests.

## 9. Annotation and human review protocol

Build a small, versioned golden set of **20–50 diverse source documents** for parser development (sampling target, not a guarantee of corpus coverage). Include short/long articles, nested clauses/points, tables, annexes, no-article forms, HTML empty records, malformed HTML, amended documents, multiple numbering styles, ambiguity, and document relationships. Prefer actual dataset rows with identifiable revision + ID; redact personal data when needed and check dataset license attribution.

Human reviewer marks:

- article/clause/point boundaries and labels;
- parent-child membership and read order;
- whether table rows/headers retain their meaning;
- whether introductions, exceptions, negations and references are preserved;
- ambiguous or unparseable sections; and
- source/legal-status verification **separately**, by authorized reviewer.

Never use the model's own parser predictions as ground truth. Define an adjudication workflow for disagreements and pin the golden set version.

### 9.1 Quantitative metrics

- `block_coverage`: assigned + explicitly unassigned meaningful blocks / meaningful input blocks (target: 100% on golden fixtures; does **not** imply correct hierarchy).
- `unexplained_text_loss`: count of characters/blocks lost under versioned serializer (target: 0 on accepted fixtures).
- `structure_boundary_precision/recall/F1`: match predicted vs gold article/clause/point boundaries.
- `parent_link_accuracy`: correctly linked child units / human-labeled child units.
- `table_integrity_pass_rate`: reviewed tables retaining headings, cells and order.
- `quarantine_rate`: documents requiring manual review, reported by cause.
- `determinism_rate`: matching artifact hashes across repeated identical runs (target: 100%).
- Later, during retrieval: `Recall@k`, `Precision@k`, source/citation validity, **context completeness** for parent introductory text/exceptions.

Do not set a numeric structure-F1 release target without reviewing golden-set difficulty and stakeholder signoff. Any loss or unsourced additions in an `ACCEPTED_FOR_CHUNKING` fixture are release-blocking.

## 10. Chunker handoff contract (no chunk implementation in this milestone)

Only when parser/integrity gates pass, a separate service generates legal chunks:

1. Choose legal unit (normally clause or small coherent group), not arbitrary token window.
2. Keep raw legal quote span and exact source/provision IDs independent from `embedding_text`.
3. Include **parent article title and applicable introductory text** in search-context representation only; do not misattribute replicated parent wording to a point quote.
4. For long provisions, split at safe paragraph/point boundaries while retaining shared parent context and explicit continuations.
5. Store approved corpus version, validity metadata, source URL, document/article/clause/point IDs, parser/chunker/model versions and deterministic content hash.
6. Retrieval expands context using verified parent/related provisions **after** candidate search and before generation; never assume vector nearest neighbor is authoritative.
7. Before marking index/corpus ready, verify legal-status/source review, provenance, content integrity, metadata completeness and embedding dimension match.

## 11. Reliability, security and performance

- Processing is offline or background worker based; no long-running parser inside an HTTP request handler.
- Bounded memory, HTML size, recursion depth, table size and CPU time; reject/quarantine resource exhaustion. Limit per-file diagnostic text in logs.
- Input HTML must not trigger network access, code execution or remote loads. Filesystem storage paths must be safe; avoid path traversal and symlinks outside approved root.
- Deterministic errors, no silent broad exception swallowing, clear cause codes for retries vs permanent failures.
- Idempotent imports: `(source_doc_id, dataset_revision, raw_html_sha256, parser_version, serializer_version)` determines whether to reuse artifacts. No duplicate indexing on reruns.
- Re-parse on source change, parser rule change, or serializer change; old version remains identifiable for audit.
- Keep search copies and future embeddings separated from canonical original; corpus build activates **atomically only after checks**.
- Track latency, rows processed, parse errors, review flags, loss metrics and table coverage; log only opaque IDs, hashes, rule codes and aggregate metrics, not entire legal content by default.

## 12. Suggested module boundaries (adapt to actual repository)

```text
backend/app/...
  integrations/legal_dataset/   # Dataset reader, source adapter (candidate location)
  services/legal_corpus/        # Parser orchestration, structure detector, validator
  schemas/legal_corpus/         # Internal typed AST and validation DTOs
  workers/                     # Bounded offline ingestion job, if worker architecture exists
  tests/legal_corpus/          # Fixtures, parser/integrity/property tests
```

These are examples, **not** instructions to create parallel packages if existing code has an established location. Keep HTML parsing as a pure, testable component; inject storage, clock and source adapters.

### Proposed callable boundaries (signatures illustrative)

```python
class LegalHtmlParser(Protocol):
    def parse(self, source: LegalHtmlSource) -> ParsedLegalDocument: ...

class LegalStructureValidator(Protocol):
    def validate(self, document: ParsedLegalDocument) -> IntegrityReport: ...
```

Prefer small concrete services when only one implementation exists; protocols are optional unless they improve testing or integration.

## 13. Test matrix / acceptance criteria

| ID | Case | Expected |
|---|---|---|
| T01 | Single article, one paragraph | One article node, text preserved |
| T02 | Multi-clause article | Correct clauses, article parent preserved |
| T03 | Clause with a), b), c) points | Points and common introductory clause text preserved |
| T04 | Cross-reference “khoản 2 Điều 5” | Annotation only; no false new heading |
| T05 | Monetary figures, dates, document IDs | Never parsed as clause/point headings |
| T06 | Heading styled as `div`/`strong` | Detected when text/context supports it |
| T07 | Clause spanning multiple elements | No accidental split or dropped text |
| T08 | Table with headers, merged cells | Cell coordinates/header association preserved, else needs_review |
| T09 | Annex/form following legal text | Not attached to unrelated article; annex retained |
| T10 | Empty or missing HTML | Quarantine with specific reason |
| T11 | Malformed/oversized HTML | Safe failure or review; no process crash or external fetch |
| T12 | Duplicate IDs with different HTML | Conflict surfaced, no silent overwrite |
| T13 | Numbering skips/duplicates in actual source | Preserve observed numbers and flag anomaly, not renumber |
| T14 | `không`, `trừ`, percentages, dates | Text preserved exactly in canonical content |
| T15 | Identical rerun | Same AST/hash; zero duplicate artifacts |
| T16 | Source/parser version change | New artifacts, old versions auditable |
| T17 | Cross-document relationship with dangling target | Unresolved relation; no invented target |
| T18 | Parser success but source status unverified | NOT eligible for authoritative citation |
| T19 | Table containing “Điều 1” in a cell | Do not treat cell as article heading without structural evidence |
| T20 | Orphan point / unclear hierarchy | Preserve content + needs_review, never silent deletion |

### Definition of Done (milestone 1)

- [ ] Dataset adapter reads revision-pinned `metadata` + `content` samples with opaque string IDs and correct join.
- [ ] Raw input hashes, original HTML, provenance and parser/serializer versions are preserved.
- [ ] Pure deterministic block extractor handles paragraphs, headings, lists, tables and ordered contents.
- [ ] Article/clause/point AST exists; preambles, appendices and unknown blocks are not dropped.
- [ ] Typed validation report classifies accepted / needs-review / rejected and gives exact rule codes.
- [ ] All T01–T20 deterministic unit/regression fixtures run successfully (where fixtures exist).
- [ ] Golden-set metrics are calculated; no unsupported claims of legal-semantic correctness.
- [ ] No embeddings, pgvector migrations, Gemini calls or unrelated architecture changes are introduced.
- [ ] Security, logs and batch limits are implemented and tested.
- [ ] Documentation cites unchanged `AI_PIPELINE.md` and flags any discovered conflict without silently editing it.
- [ ] Final engineering report lists changed files, tests actually executed, unresolved issues and sample rejected/flagged documents.

## 14. Implementation phases for Codex

1. **Discovery:** Read `AGENTS.md`, `AI_PIPELINE.md`, `DECISION_LOG.md`, `DATABASE.md`; inspect current codebase. Resolve only approved inconsistencies. No edits to canonical docs without permission.
2. **Dataset profiling:** Load small revision-pinned samples; measure empty/malformed HTML, tables, article patterns, content size, relationship gaps. Save report and representative fixture IDs.
3. **Safe block parser:** Preserve canonical ordered blocks/table structure; add unit tests.
4. **Legal AST parser:** Recognize headings, clauses and points with contextual rules and uncertainty flags; add tests.
5. **Integrity gate:** Enforce coverage/source mapping/determinism; quarantine ambiguous results.
6. **Offline runner:** Versioned export and idempotent manifests, no DB writes initially.
7. **Evaluation:** Golden set, metrics, error taxonomy, human review queue.
8. **Handoff:** Only then design chunker and pgvector implementation as separate approved tasks.

## 15. Open decisions (must not be guessed by coding agent)

- Which official URLs and source-approval workflow define the actual **verified-active corpus**?
- What exact corpus tables/columns and ingestion constraints already exist in `DATABASE.md` and code?
- Which document types are in SAFENEST's approved initial legal scope?
- What is the accepted serializer format for tables, and which HTML layouts are unsupported?
- Which minimum golden-set structural F1 or human-review threshold is required before corpus promotion?
- What is the deployment environment and bounded size/time budget for ingestion?
- How are partly amended or time-dependent provisions represented in the approved corpus model?

Any unresolved item affecting legal correctness must remain a tracked review item; do not silently decide on behalf of project owners.

## 16. References

- User-provided unchanged `docs/ai/AI_PIPELINE.md`, Stage 3.1–3.5, Stage 4, and Stage 11.
- Dataset card: https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents
- Dataset README: https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents/blob/main/README.md
- Project canonical references: `docs/architecture/DECISION_LOG.md`, `docs/database/DATABASE.md`, `docs/ai/AI_INTERFACE_CONTRACT.md`.

**Important:** This specification is **new** and does not alter, replace or claim to be the original `AI_PIPELINE.md`.
