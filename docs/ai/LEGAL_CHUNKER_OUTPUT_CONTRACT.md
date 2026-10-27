# Legal Chunker Output Contract

**Status:** logical design proposal only. This is not an approved database schema and must
not be persisted until separately reviewed against `docs/architecture/DATABASE.md` and the
legal corpus workflow.

## Record shape

| Field | Required | Classification | Source / rule |
| --- | --- | --- | --- |
| `chunk_id` | Yes | Derived | Deterministic ID over source hash, parser/serializer/chunker versions, scope, node IDs and chunk ordinal. |
| `document_id` | Yes | Observed | Parser `source.document_id`; opaque ID. |
| `source_uri` | No | Observed | Optional source adapter locator; absent in current DTO. Never synthesize. |
| `source_hash` | Yes | Observed | Raw source SHA-256 from parser provenance. |
| `canonical_text_hash` | Yes | Derived | Parser canonical text hash for source span reproducibility. |
| `parser_version`, `serializer_version`, `chunker_version`, `contract_version` | Yes | Versioned | Exact artifact versions; chunker version pins algorithm/config. |
| `scope_id` | Yes | Observed | Parser node scope; prevents collisions such as same article number in main and attached regulation. |
| `node_id`, `parent_node_id` | Yes | Observed/derived relation | Source node and selected logical parent. Preserve parser IDs; parent may be null for root-level units. |
| `chunk_type` | Yes | Derived | `parent_context`, `clause`, `point`, `prose_group`, `table`, `unresolved`; no legal meaning implied. |
| `source_text` | Yes | Observed | Exact concatenation under versioned, explicit block-join rules; no generated context. |
| `retrieval_context` | No | Derived | Clearly separated ancestor labels/lead-in; must not be presented as quotation. |
| `retrieval_text` | Yes | Derived | Deterministic composition of context and source, with separators/field boundaries recorded. |
| `source_spans` | Yes | Observed refs | Ordered block indexes and canonical character spans; original HTML remains recoverable only if source snapshot is retained by the source owner. |
| `hierarchy_path` | Yes | Derived | Ordered node IDs, types and observed labels from root through node. |
| `article_number`, `clause_number`, `point_label` | No | Observed | Copy only parser-observed labels; no renumbering. |
| `order` | Yes | Derived | Stable source-order ordinal within document/scope from source blocks. |
| `token_count`, `tokenizer_id`, `tokenizer_revision` | Yes for size gate | Derived | Counted with pinned selected embedding tokenizer. No embedding generated. |
| `amendment_role`, `amendment_instruction_node_id` | No | Observed relation | Preserve parser role and instruction parent for quoted provisions. |
| `validation_status`, `validation_codes` | Yes | Derived | Structural/integrity result for this chunk; unresolved means not eligible for indexing. |
| `legal_status`, `effective_from`, `effective_until`, `verified_by`, `verified_at` | Optional; legal gate only | Verified legal metadata | Must be supplied by a separate approved corpus verification workflow. Chunker must never assign or guess. |
| `content_hash` | Yes | Derived | Hash over canonical source text and stable identity fields; supports dedup/rechunk comparisons. |

## Minimal logical JSON example

```json
{
  "contract_version": "legal-chunk-v1",
  "chunk_id": "sha256:...",
  "document_id": "opaque-source-id",
  "source_hash": "<64 lowercase hex characters>",
  "canonical_text_hash": "<64 lowercase hex characters>",
  "parser_version": "parser-version",
  "serializer_version": "serializer-version",
  "chunker_version": "chunker-version",
  "scope_id": "main",
  "node_id": "opaque-parser-node-id",
  "parent_node_id": "opaque-parent-node-id",
  "chunk_type": "clause",
  "source_text": "Exact parser source text.",
  "retrieval_context": "Observed heading context (not source quotation).",
  "retrieval_text": "[CONTEXT] ...\n[SOURCE] Exact parser source text.",
  "source_spans": [{"block_index": 4, "start": 120, "end": 152}],
  "hierarchy_path": [{"node_id": "n1", "node_type": "article", "label": "X"}],
  "article_number": "X",
  "clause_number": "1",
  "point_label": null,
  "order": 4,
  "token_count": 28,
  "tokenizer_id": "selected-model-tokenizer",
  "tokenizer_revision": "pinned-revision",
  "validation_status": "structurally_accepted",
  "validation_codes": [],
  "content_hash": "<64 lowercase hex characters>"
}
```

The example is illustrative and does not introduce a database table. Do not include a
`verified_active` default. Legal metadata cannot be populated by parser, chunker, or LLM.

## Identity, deduplication and versioning

Use source snapshot hash + parser/serializer versions + chunker version + scope/node
identity + deterministic ordinal to derive identity. Identical text from different source
snapshots remains distinct. Re-chunking creates new versioned outputs; never overwrite a
previous chunk artifact in place. Deduplication can report equivalent content hashes but
must not merge different scopes, document snapshots or amendment roles.

`source_text` and `retrieval_context` remain separate in storage and APIs. A citation
verifier may cite only `source_text` and its source references. Fields marked as verified
legal metadata are optional and must be sourced from the independent approval workflow;
the chunker may only carry them through unchanged when that provenance is present.
