"""Source-checked passages are ranked as a whole, THEN capped at 24 (never capped first), and a cut is
flagged. The 2-excerpt / 2,000-character limit on what the model reads is a separate limit and does not
change. Offline: validators are stubbed exactly as in the existing review tests."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.schemas.gemini_embedding import GenerationContextFragment
from app.schemas.legal_chunker import SourceSpan
from app.schemas.legal_retrieval import SourceCheckedReferenceContext
from app.schemas.mvp_contract_review import MvpContractRiskItem
from app.services import mvp_contract_review as mvp_module
from app.services.mvp_contract_review import MvpContractReviewService
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval, fake_evidence

CLAUSE = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
QUERY = ["Tiền đặt cọc được hoàn trả khi nào?"]
RELEVANT = "Tiền đặt cọc được hoàn trả khi kết thúc hợp đồng thuê, sau khi trừ khoản bồi thường."
FLAG = "MVP_REFERENCE_CONTEXT_TRUNCATED"


def fragment(text, block, document="doc", sha="d" * 64):
    return GenerationContextFragment(
        document_id=document, source_sha256=sha, scope_id="scope",
        source_span=SourceSpan(block_index=block, start=block * 100, end=block * 100 + len(text)),
        text=text,
    ).model_dump(mode="json")


def context(chunk, texts, *, document="doc"):
    base = fake_evidence()[1]
    candidate = base.candidate.model_copy(update={"chunk_id": chunk, "document_id": document})
    return base.model_copy(update={
        "candidate": candidate,
        "fragments": [fragment(text, block, document) for block, text in enumerate(texts)],
    })


def filler(chunk, count):
    return [f"Quy định chung số {chunk}-{n} về mục khác." for n in range(count)]


def five_contexts(counts=(7, 17, 6, 5, 4), relevant_in=3, *, relevant_at=2):
    contexts = []
    for number, count in enumerate(counts):
        texts = filler(f"c{number}", count)
        if number == relevant_in:
            texts[relevant_at] = RELEVANT
        contexts.append(context(f"chunk-{number}", texts))
    return contexts


class Spy:
    """Reasoner double that records the references it was given and returns one valid risk."""

    def __init__(self):
        self.received = []

    def generate_selection(self, _clause, _topics, references, **_kwargs):
        self.received.append(list(references))
        return RiskSelectionResult(RiskSelectionCandidate.model_validate({
            "items": [{"issue_code": "deposit", "risk_type": "deposit_terms",
                       "focus_quote": "hoàn trả khi hợp đồng kết thúc", "related_quotes": []}],
            "legal_notes": [],
        }), 120, 150, 2)


def review(contexts, monkeypatch, *, spy=None, counters=None):
    counters = counters if counters is not None else {}

    def checked(item):
        counters["reference_checks"] = counters.get("reference_checks", 0) + 1
        return SourceCheckedReferenceContext(expanded=item)

    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context", checked)
    clause = ContractClause(
        clause_id="synthetic-clause", contract_id=uuid4(), source_text=CLAUSE,
        page_number=1, block_index=0, start_offset=0, end_offset=len(CLAUSE),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(CLAUSE), "source_text": CLAUSE, "source_sha256": "a" * 64}])
    retrieval = Retrieval(candidates=[c.candidate for c in contexts], contexts=contexts)
    service = MvpContractReviewService(Generator(["deposit"], QUERY), retrieval, reasoner=spy or Spy())
    report = service.review_clauses([clause], contract_id=clause.contract_id, ocr_run_id=uuid4())
    return report.items[0]


def excerpts(item):
    return [ref.excerpt for ref in item.reference_contexts]


def test_all_39_spans_are_considered_and_a_late_highly_ranked_one_survives_the_cap(monkeypatch):
    spy = Spy()
    item = review(five_contexts(), monkeypatch, spy=spy)
    assert len(item.reference_contexts) == 24                       # the cap itself is unchanged
    assert RELEVANT in excerpts(item)                               # from the 4th context, rank by relevance
    assert FLAG in item.review_flags
    sent = [ref.excerpt for ref in spy.received[0]]
    assert RELEVANT in sent                                         # and the model could read it


def test_not_every_chunk_has_to_be_in_the_top_24(monkeypatch):
    item = review(five_contexts(), monkeypatch)
    kept = {ref.chunk_id for ref in item.reference_contexts}
    assert "chunk-3" in kept and len(kept) < 5                      # relevance decides, not coverage


def test_at_most_24_spans_never_flags_and_keeps_every_span_in_order(monkeypatch):
    item = review(five_contexts(counts=(7, 6, 5, 3, 3)), monkeypatch)     # 24 spans exactly
    assert len(item.reference_contexts) == 24 and FLAG not in item.review_flags
    original = [text for c in five_contexts(counts=(7, 6, 5, 3, 3)) for text in
                [f["text"] for f in c.fragments]]
    assert excerpts(item) == original
    item = review(five_contexts(counts=(7, 6, 5, 3, 4)), monkeypatch)     # 25 spans: one too many
    assert len(item.reference_contexts) == 24 and FLAG in item.review_flags


def test_the_kept_spans_are_shown_in_their_original_order(monkeypatch):
    item = review(five_contexts(), monkeypatch)
    positions = [(ref.chunk_id, ref.source_span.block_index) for ref in item.reference_contexts]
    order = {(f"chunk-{n}", b): (n, b) for n in range(5) for b in range(20)}
    assert positions == sorted(positions, key=lambda key: order[key])


def test_the_selection_is_deterministic_and_breaks_ties_by_original_position(monkeypatch):
    first = review(five_contexts(), monkeypatch)
    second = review(five_contexts(), monkeypatch)
    assert [r.model_dump() for r in first.reference_contexts] == [
        r.model_dump() for r in second.reference_contexts]
    tied = [r for r in first.reference_contexts if r.excerpt != RELEVANT]
    assert [r.chunk_id for r in tied][:7] == ["chunk-0"] * 7        # equal rank: earlier span first


def test_a_span_that_appears_in_two_contexts_is_kept_once(monkeypatch):
    shared = filler("shared", 3)
    contexts = [context("chunk-a", shared + filler("a", 4)), context("chunk-a", shared + filler("b", 4))]
    item = review(contexts, monkeypatch)
    spans = [(r.chunk_id, r.source_span.block_index, r.source_span.start, r.source_span.end)
             for r in item.reference_contexts]
    assert len(spans) == len(set(spans))


def test_provenance_and_legal_status_are_exactly_those_of_the_source_fragments(monkeypatch):
    contexts = five_contexts()
    item = review(contexts, monkeypatch)
    by_key = {(c.candidate.chunk_id, f["source_span"]["block_index"]): (c, f)
              for c in contexts for f in c.fragments}
    for ref in item.reference_contexts:
        ctx, frag = by_key[(ref.chunk_id, ref.source_span.block_index)]
        assert (ref.namespace_id, ref.chunk_id, ref.document_id) == (
            ctx.candidate.namespace_id, ctx.candidate.chunk_id, frag["document_id"])
        assert (ref.source_sha256, ref.scope_id, ref.excerpt) == (
            frag["source_sha256"], frag["scope_id"], frag["text"])
        assert ref.source_span.model_dump() == frag["source_span"]
        assert ref.legal_status == "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."


def test_ranking_never_creates_validated_evidence_nor_changes_the_checks(monkeypatch):
    counters = {}
    item = review(five_contexts(), monkeypatch, counters=counters)
    assert item.legal_references == [] and item.legal_context_status == "source_checked_reference_available"
    assert item.query_attempts[-1].validated_evidence_count == 0
    assert item.query_attempts[-1].source_checked_context_count == 5
    assert counters["reference_checks"] == 5                         # every expanded context checked once


def test_what_the_model_reads_is_still_at_most_two_excerpts_and_is_visible_in_the_report(monkeypatch):
    spy = Spy()
    item = review(five_contexts(), monkeypatch, spy=spy)
    sent = spy.received[0]
    assert 1 <= len(sent) <= 2 and all(len(ref.excerpt) <= 2000 for ref in sent)
    shown = {(r.chunk_id, r.source_span.block_index) for r in item.reference_contexts}
    assert all((ref.chunk_id, ref.source_span.block_index) in shown for ref in sent)


def test_truncation_does_not_change_screening_completeness(monkeypatch):
    truncated = review(five_contexts(), monkeypatch)
    plain = review(five_contexts(counts=(3, 3, 3, 3, 3)), monkeypatch)
    assert FLAG in truncated.review_flags and FLAG not in plain.review_flags
    assert truncated.screening_status == plain.screening_status == "complete"
    assert truncated.screening_incomplete_reasons == plain.screening_incomplete_reasons == []


def test_the_item_contract_is_unchanged():
    field = MvpContractRiskItem.model_fields["reference_contexts"]
    assert any(getattr(meta, "max_length", None) == 24 for meta in field.metadata)
    assert "reference_contexts" in MvpContractRiskItem.model_fields and (
        "review_flags" in MvpContractRiskItem.model_fields)


@pytest.mark.parametrize("counts", [(7, 17, 6, 5, 4), (30,), (1, 1, 30)])
def test_the_cap_holds_for_any_shape(monkeypatch, counts):
    item = review(five_contexts(counts, relevant_in=len(counts) - 1, relevant_at=0), monkeypatch)
    assert len(item.reference_contexts) <= 24 and RELEVANT in excerpts(item)


def test_the_excerpts_the_model_reads_are_shown_even_when_longer_passages_outrank_them(monkeypatch):
    """Passages over 2,000 characters never reach the model but may rank high for display: the two that
    were sent must still be in the report."""
    long_relevant = (RELEVANT + " ") * 30                          # > 2,000 characters, same words
    texts = [long_relevant + str(n) for n in range(26)] + [RELEVANT, RELEVANT + " Thêm."]
    spy = Spy()
    item = review([context("chunk-long", texts)], monkeypatch, spy=spy)
    assert len(item.reference_contexts) == 24 and FLAG in item.review_flags
    sent = spy.received[0]
    assert sent and all(len(ref.excerpt) <= 2000 for ref in sent)
    shown = {ref.source_span.block_index for ref in item.reference_contexts}
    assert all(ref.source_span.block_index in shown for ref in sent)


def test_headings_are_dropped_before_content_when_a_cut_is_needed(monkeypatch):
    content = filler("c", 19) + [RELEVANT]            # one relevant passage, or the query is not accepted
    texts = [f"## Chương {n}" for n in range(10)] + content
    item = review([context("chunk-h", texts)], monkeypatch)
    kept = excerpts(item)
    assert len(kept) == 24 and sum(text.startswith("## Chương") for text in kept) == 4
    assert all(text in kept for text in content)
