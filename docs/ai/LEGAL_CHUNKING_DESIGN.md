# Hierarchical Legal Chunking Design

**Status:** proposal; chunker implementation is gated on parser readiness and reviewed gold fixtures.

## Design principles

Use parser-verified legal boundaries as the primary split points. A paragraph or HTML tag is
only a source block, not automatically a legal chunk. Preserve source text exactly as emitted
by the parser; represent hierarchy context separately. No chunk may imply legal consolidation
or current force. Structural readiness, corpus approval, and legal-status verification remain
separate decisions.

## Parent and child units

- **Parent context:** normally the verified Article node, including article heading, common
  lead-in, clauses and relevant exceptions. If no article boundary exists, use the smallest
  verified containing scope and mark the less-specific parent type.
- **Child retrieval unit:** prefer a complete clause; split a long clause only at a complete
  point. If an article has no numbered clauses, group complete source paragraphs that form
  one rule. A child points to its parent node/chunk and carries scope/path identifiers.
- **Expansion:** retrieve a child, then fetch its parent plus adjacent sibling clauses when
  the question depends on a shared lead-in, exception, definition or cross-reference. Keep
  `source_text` unchanged and place added labels/ancestor context in separately marked
  `retrieval_context`; never claim the composed text is one continuous source quotation.
- Avoid repeating an entire long article in every child: store parent once, attach compact
  ancestor labels to child retrieval text and expand parent on demand.

## Split rules

1. Respect available verified scope, chapter/section/article/clause/point boundaries; absent
   levels remain absent. Never sort by displayed article number; use source order.
2. A short article may be one child when it is a single coherent rule. A longer article gets
   clause children. A clause with multiple points gets point children only where each point
   retains its common lead-in; otherwise group the clause with the points.
3. For a clause with one paragraph, keep the whole clause. For unnumbered prose, group
   adjacent paragraphs only if parser structure and manual fixture show they form a unit.
4. Keep article-level conditions, definitions or opening phrases available to every affected
   child as separately labelled context. Keep exceptions with the rule they qualify.
5. Do not split inside sentences to satisfy a token threshold. Keep negation, subjects,
   deadlines, sums, thresholds, dates and exception phrases intact. Cross-references stay in
   the source text and may be linked as unresolved references; do not copy target-law text.
6. Repeated article numbers are disambiguated by document + scope + source node identity;
   never auto-renumber. Unresolved nodes, ambiguous ownership and unparsed tables go to review.

## Special legal structures

| Structure | Handling |
| --- | --- |
| Original provision | Candidate for experimental chunks after structural gate. Not indexable for production until corpus approval and legal metadata verification. |
| Amendment instruction | Keep as instruction node; do not index as replacement law. |
| Quoted provision | Preserve quote-to-instruction parent relation; mark quoted/amendment role on every derived chunk. Exclude from production legal evidence unless a separate approved consolidation workflow resolves it. |
| Attached regulation / appendix | Separate scope and hierarchy path; title/attachment relation must be parser-supported. |
| Transitional provision | Preserve as its own node/chunk; effective dates/status remain unverified metadata. |
| Repeal/replacement and cross-reference | Retain source wording and link candidates only when explicit; never infer whether a cited provision remains active. |
| Unresolved structure | Retain in audit output, do not generate retrieval/index candidate. |

## Tables

Preserve table cell coordinates, row/column spans, header cells, units and surrounding
heading/lead-in. A rendered representation may be generated for retrieval only as a derived
field with deterministic row/column labels; original structured rows remain the citation
source. Do not flatten merged or ambiguous tables. Send tables with unclear header scope,
multi-level headings or parser warnings to human review.

## Size hypotheses (not tuned values)

Initial experiment: target 180 embedding-model tokens, soft maximum 320, hard maximum 480.
These are benchmark hypotheses only, not measured optima or production limits. Count with
the tokenizer pinned to the selected embedding model and its revision/preprocessing pipeline;
do not create embeddings during this phase. Include special tokens in the count and fail
rather than truncate.

- Below target: keep the complete legal unit; do not pad with unrelated text.
- Between target and soft max: accept as-is.
- Above soft max: split at verified clause/point boundaries while keeping shared context
  references. Record split reason and run semantic-integrity checks.
- Above hard max with no safe structural boundary: mark `NEEDS_REVIEW_OVERSIZE`; do not
  sentence-fragment or silently truncate. A separately reviewed sentence-group split may be
  benchmarked later, but must prove condition/exception preservation.

## Retrieval and citation

Retrieve child candidates with scope-aware identity, then expand parent context based on
question needs. Citation output must point to source document snapshot, scope, article/clause
labels and source block/span references. `retrieval_context` is never quoted as source text.
No assumption about current validity, effective date or legal precedence is made by the
chunker.
