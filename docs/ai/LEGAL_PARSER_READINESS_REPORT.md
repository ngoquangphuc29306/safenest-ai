# Legal Parser Readiness Report

**Assessment date:** 2026-10-27  
**Scope:** repository parser artifacts and local 20-document fixture batch. This is a technical
readiness assessment, not legal advice, legal-status verification, or production approval.

## Repository discovery

- Parser code: `backend/app/services/legal_parser.py` (offline deterministic HTML parser,
  evaluation version `legal-html-evaluation-v0.4`) and its DTOs in
  `backend/app/schemas/legal_parser.py`.
- Prototype v0.3: `backend/experiments/legal_parser/safenest_legal_parser_v03.py` and its
  notebook. It emits legacy `blocks`/`nodes` dicts and diagnostics; v0.4 is not interchangeable
  with those artifacts without an adapter.
- Existing parser tests/fixtures: `backend/app/tests/ai/legal_parser/`, 20 HTML files with
  opaque fixture stems. Evaluation artifacts and the previous draft-only report are in the
  pre-existing untracked `backend/.tmp-legal-parser-eval/` workspace directory.
- AI contract and DB design define no approved chunker input/output schema. The legal vector
  schema in `docs/architecture/DATABASE.md` / `docs/backend/LEGAL_VECTOR_STORAGE.md` is
  explicitly proposed and is not a reason to create tables in this task.
- `docs/ai/AI_PIPELINE.md` is absent from the checked-out repository, although existing parser
  documents refer to it. `docs/architecture/DATABASE.md` exists (the task's
  `docs/database/DATABASE.md` path does not). `docs/backend/BACKEND_GUIDE.md` exists.
- No URI or verified document metadata, human-approved gold labels, or trustworthy mapping from
  the named legal IDs to the opaque local fixtures was found.

## Observed parser artifact contract

`ParsedLegalDocument` contains source identity/hash and origin, optional dataset revision and
metadata ID, parser/serializer versions, canonical text/hash, source blocks, structural nodes,
scope/parent/order/source-block references, warnings/errors, integrity counts/hash, parser
status and `citation_ready=false`. Nodes include raw text/labels, flags, optional amendment role
and unverified target expression. Blocks preserve DOM paths and table cell coordinates/spans.
There is no source URI, snapshot time, title/number provenance, schema version, confidence, or
human review field. `order` is node order; block order is separate. Root is `parent_id=null`.

`lossless_block_coverage` in legacy v0.3, and `source_coverage_ratio=1.0` in v0.4, indicate
block ownership coverage only. The v0.3 prototype explicitly reports `content_fidelity_verified`
false. V0.4 canonical text spans are internally checked against parser-produced text; this is
not independent evidence that extraction preserved every visible source character.

## Artifact audit results

All 20 v0.4 AST files map by identical opaque stem to an HTML fixture. Their stored raw HTML
SHA-256 matches the corresponding fixture bytes in all 20 cases. This proves artifact/source
snapshot pairing, not correct structure or semantic extraction. The readiness validator checked
DTO validity, IDs, parents, cycles, scopes, order, source ownership, spans and parser issues.

| Assessment | Count | Interpretation |
| --- | ---: | --- |
| `STRUCTURALLY_ACCEPTED` | 7 | Eligible for controlled experimental chunking only; no human or fidelity approval. |
| `NEEDS_REVIEW` | 12 | Parser warning or unresolved structure blocks chunking. |
| `REJECTED` | 1 | Empty source / parser error; no chunk input. |
| `INSUFFICIENT_EVIDENCE` | 0 in local artifacts | Not applicable to artifacts that parse, but applies to the named cases below. |

The existing regression evaluation report marks all 20 gold templates `draft`; aggregate
authoritative accuracy is unavailable. Prototype regression PASS is behavioral test evidence,
not parser accuracy.

## Required document audit

Each requested document ID is `INSUFFICIENT_EVIDENCE`: no AST or HTML file with that ID and no
trusted crosswalk from the local opaque fixtures was present. The machine-readable report
records `SOURCE_AST_MAPPING_MISSING` for each. The concerns below are taken from the task's
case descriptions and existing regression notes; they are not asserted as independently
verified observations for those exact source documents.

| Document | Assessment | What cannot be verified without mapped source/AST |
| --- | --- | --- |
| `132934` | `INSUFFICIENT_EVIDENCE` | Amendment instruction ancestry, quoted clause/points, and quote text. |
| `130974` | `INSUFFICIENT_EVIDENCE` | Sequential instruction boundary and any inferred quote boundary. |
| `134516` | `INSUFFICIENT_EVIDENCE` | Main decision vs attached regulation scope and repeated article labels. |
| `135139` | `INSUFFICIENT_EVIDENCE` | Exact source emptiness and parser rejection for that source ID. |
| `137463` | `INSUFFICIENT_EVIDENCE` | Repeated Article 22 in source, scope and non-renumbering. |
| `129591` | `INSUFFICIENT_EVIDENCE` | Exact unclosed quote extent and unresolved status. |

The 20 fixture ASTs can be reviewed against their paired local HTML, but must not be relabelled
with these IDs. The fixtures include synthetic regression coverage for several shapes; this
does not replace document-specific source comparison.

## Readiness decision

- **Controlled chunker prototype on the 7 structurally accepted opaque fixtures:** GO, for
  offline experimentation only and with explicit non-legal/non-indexable labeling.
- **Chunker on the full dataset:** NO-GO. Parser accuracy at dataset scale, source identity
  joins and human-reviewed gold are absent.
- **Production legal evidence/indexing:** NO-GO. No legal-corpus approval or verified status,
  exact source fidelity, amendment consolidation policy, or production acceptance evidence.

Next blockers: map and acquire the six exact source snapshots; source-anchor and independently
review gold structures; address parser warnings; add an interchange schema version and observed
metadata provenance; benchmark chunk boundaries and token thresholds; complete separate legal
corpus approval. The chunker input/output and evaluation designs are proposals, not approved
API or database contracts.

Machine-readable details: [`LEGAL_PARSER_READINESS_REPORT.json`](LEGAL_PARSER_READINESS_REPORT.json).
