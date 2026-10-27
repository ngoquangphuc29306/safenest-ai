# Legal Chunker Evaluation Plan

**Status:** pre-implementation acceptance plan. No embedding/retrieval metrics were run.

## Ground truth and fixtures

Create source-anchored fixture annotations from HTML by at least two human reviewers with
adjudication for disagreements. Record source hash, reviewer identity, review date, node kind,
scope, parent, source blocks/spans, quoted/amendment role, table structure, and critical token
spans (negation, condition, exception, date, amount, threshold, subject). Parser output is a
prediction only and must not be copied into approved gold without independent review. Synthetic
tests demonstrate code behavior but are not real-document accuracy evidence.

The current 20 annotations are marked draft; no approved human gold is present. Named parser
edge-case IDs are not mapped to these opaque fixture stems. Obtain the exact source snapshots
and establish the mapping before claiming per-document results.

## Structural metrics

On reviewed gold, report exact-parent accuracy, scope accuracy, order inversions, source-block
ownership precision/recall, orphan rate, duplicate IDs, cross-scope parent count, unresolved
relationship count, and provenance coverage. Acceptance: zero duplicate IDs, invalid parents,
cycles, orphan chunks, cross-scope links, or unowned source blocks on eligible artifacts;
100% eligible chunks must have source references and correct parent/scope.

## Content and semantic integrity

Compare source spans/text against raw source-derived gold, not parser output. For each eligible
chunk require exact source-text reconstruction under pinned canonicalization. Separately measure
added-text rate for retrieval context (all generated context labelled; zero unlabeled inserted
legal text). Build adversarial and annotated cases for:

- Common condition before multiple points; exception after general rule.
- Negation, subject, time limit, dates, sums, thresholds and units.
- Cross-reference without copied target text.
- Quoted amendment with multiple quoted points and sequential amendment instructions.
- Unclosed quote and inferred boundary (must remain excluded/reviewed).
- Several unnumbered prose paragraphs, long article and no-clause article.
- Table headers, merged rows/columns, units and surrounding lead-in.
- Repeated article number in separate scopes and within one scope.
- Transition, repeal/replacement, and an answer with no applicable evidence.

Acceptance: zero lost/changed critical tokens; zero source-text additions; 100% condition and
exception links preserved in adjudicated cases. Any ambiguity blocks that sample rather than
being averaged away.

## Retrieval-oriented benchmark (future)

Legal reviewers author questions and label the minimum sufficient source provisions, scope,
version/status constraints and whether no answer is supported. Include lookup of one clause,
whole-article understanding, exception questions, multi-article questions, unanswerable
questions, and status/version discrimination. Split train/tuning/test by source document and
source family to avoid near-duplicate leakage. Review labels independently and adjudicate.

After model and pipeline are approved, measure Recall@k, MRR, citation accuracy (document,
scope, provision and quote), parent-context completeness, unsupported citation rate and
unanswerable abstention. Compare child-only retrieval with parent expansion and keyword/vector
variants. Pin model revision, tokenizer, segmenter, chunker settings and corpus snapshot. No
embedding or retrieval scores are in scope for the present phase.

## Acceptance gates

1. Validator tests pass and every parser warning blocks experimental input.
2. Reviewed gold is source-hash-bound and independently adjudicated for critical fixtures.
3. Structural and semantic zero-failure criteria above hold on the evaluation set; publish
   per-case results and confidence/sample limitations, not just aggregate scores.
4. Size thresholds are benchmarked without truncation; report oversize rate and semantic
   failures by provision shape.
5. Retrieval metrics meet targets set by the AI/legal team before running the held-out test.
6. Production indexing additionally requires independent legal-corpus approval and effective
   status/version policy. Passing chunk quality cannot substitute for those approvals.
