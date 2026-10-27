# Legal Chunker Input Contract

**Status:** design proposal for offline experimentation; no database or legal-status changes.
**Parser DTO:** `backend/app/schemas/legal_parser.py::ParsedLegalDocument`.

## Boundary

The chunker consumes a validated `ParsedLegalDocument` artifact produced by the local
parser. It does not consume a new database schema. The Pydantic DTO is the current wire
format and has `extra="forbid"`; incompatible changes require a new schema version before
artifacts are mixed. `parser_version` and `serializer_version` identify the producer and
canonical block serialization. The offline evaluation artifacts have no separate schema
version field; adding one is required before a durable cross-version interchange is adopted.

## Observed fields and interpretation

| Data | Existing field | Contract interpretation |
| --- | --- | --- |
| Identity | `source.document_id` | Opaque dataset/source identifier, never a legal status or citation by itself. |
| Source locator | `source.origin`, `source.metadata_id`, `source.dataset_revision` | Optional adapter provenance; no source URI currently exists. A URI may be added by a source adapter only when observed. |
| Source fingerprint | `source.raw_html_sha256` | SHA-256 of raw HTML bytes supplied to parser; bind outputs to this exact snapshot. |
| Parser provenance | `parser_version`, `serializer_version` | Required non-empty version strings. |
| Document metadata | No title/number/provenance fields | Metadata is absent in this DTO. Do not infer title/number from content or dataset ID; separately join observed metadata with provenance. |
| Canonical source | `canonical_text`, `canonical_text_sha256` | Deterministic parser serialization, not original HTML and not proof of character fidelity. |
| Blocks | `blocks[]` | Ordered by `block_index`; each has text, DOM path, canonical span, text/table kind and optional structured table rows. |
| Nodes | `nodes[]` | `node_id`, `parent_id`, `scope_id`, `kind`, raw label/title/text, order, source block indexes, canonical span, flags and optional amendment role/target expression. |
| Validation | `status`, `issues[]`, `integrity`, `unassigned_block_indices` | Parser assessment and diagnostics. Never promote parser status into legal approval. |
| Legal approval | `citation_ready: false` | Explicitly unavailable. No field in this DTO can attest current legal force. |

`node_id` is stable only within a parser artifact/version and source snapshot unless the
parser guarantees otherwise. `order` is node ordering (not a global block order). Rebuild
text order from block indexes and verified node ownership. Root nodes are represented by
`parent_id = null`; there is no separate root ID. Scope IDs separate structural namespaces
(for example, main instrument vs attached regulation) and must be preserved as opaque IDs.

## Node and legal-kind mapping

Existing `LegalNodeKind` supports `preamble`, `part`, `chapter`, `section`, `subsection`,
`appendix`, `article`, `clause`, `point`, `table`, and `unknown`. Do not force missing
hierarchy levels. An attached regulation currently has no dedicated kind; detect/represent
it through a parser-verified scope and flags/structure, or keep it unresolved. Amendment
instructions and quoted provisions are represented through `amendment_role`; target text
is an unverified expression (`amendment_target_verified` is always false). Transitional,
repeal/replacement, and cross-reference semantics do not have dedicated fields; do not
infer them as verified classifications.

## Fail-closed preconditions

Experimental chunking is allowed only when the readiness CLI classifies the artifact
`STRUCTURALLY_ACCEPTED`. It checks parseable DTO shape, non-empty source/AST, metadata and
version presence, unique IDs, valid parent/scope references, acyclic parent graph, complete
block ownership, valid spans and zero parser warnings/errors. `NEEDS_REVIEW`, `REJECTED`,
invalid, absent or unresolved artifacts are not chunker inputs. This gate assesses structural
readiness only: it does not establish exact source fidelity, human-reviewed structure,
corpus approval, or `legal_status=verified_active`.

## Invariants

1. Node IDs are unique within the artifact; all non-null parents exist, stay in scope, and form an acyclic graph.
2. Every source block has exactly one owning node; no block is silently dropped.
3. Block indices are contiguous and ordered; node source spans reproduce `raw_text` from `canonical_text`.
4. Node source references point to existing blocks; children do not cross scopes.
5. Preserve unresolved nodes/warnings verbatim; do not repair numbering or amendment boundaries.
6. A quoted provision remains attached to its amendment instruction and is not treated as consolidated/current law.
7. Parser and serializer versions plus source and canonical hashes travel with any derived artifact.
8. Structural readiness and corpus/legal approval are independent gates.

## Gaps before stable interchange

The current DTO lacks source URI, source snapshot timestamp, observed document title/number,
metadata provenance granularity, schema version, node classification confidence and human
review status. These are recorded as absent, not synthesized. Add them through a reviewed
contract change only when the source adapter or human-review process can supply evidence.
