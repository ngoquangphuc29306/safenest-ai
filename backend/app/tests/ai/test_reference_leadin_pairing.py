"""A list item ("a)", "d)", "đ)" …) is never read by the model without its lead-in sentence; when the
lead-in cannot be proven to belong to it, the item is not sent (fail closed). Offline only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.schemas.mvp_contract_review import MvpReferenceContext
from app.services import mvp_contract_review as mvp_module
from app.tests.ai.test_reference_ranking import Spy, context, excerpts, filler, review

LEAD_A = "1. Bên bán, cho thuê mua nhà ở có các quyền sau đây:"
LEAD_B = "2. Bên cho thuê nhà ở có các quyền sau đây:"
POINT = "d) Bên thuê được hoàn trả tiền đặt cọc khi kết thúc hợp đồng;"
OTHER = ["a) giữ chỗ cho bên thuê;", "b) nhận tiền thuê đúng hạn;", "c) kiểm tra nhà ở định kỳ;"]


def list_texts(lead, point=POINT, items=OTHER, heading="Điều 18. Quyền của các bên"):
    return [heading, lead, *items, point]


def sent_texts(spy):
    return [ref.excerpt for ref in spy.received[0]]


def test_a_point_is_sent_with_its_own_lead_in_as_two_verbatim_excerpts_in_that_order(monkeypatch):
    texts = list_texts(LEAD_B)
    spy = Spy()
    item = review([context("chunk-x", texts)], monkeypatch, spy=spy)
    assert sent_texts(spy) == [LEAD_B, POINT]                       # two blocks, never joined
    sent = spy.received[0]
    assert [ref.source_span.block_index for ref in sent] == [1, 5]
    assert mvp_module._query_terms("Tiền đặt cọc được hoàn trả khi nào?") & mvp_module._query_terms(LEAD_B) == set()
    assert LEAD_B in excerpts(item) and POINT in excerpts(item)     # both are shown in the report
    assert item.legal_references == []                              # still Source-Checked only


def test_a_point_without_any_lead_in_is_not_sent_and_the_next_candidate_is_used(monkeypatch):
    spy = Spy()
    plain = "Tiền đặt cọc phải được hoàn trả đầy đủ khi kết thúc hợp đồng thuê."
    review([context("chunk-x", ["Điều 18. Quyền của các bên", POINT, plain])], monkeypatch, spy=spy)
    assert sent_texts(spy) == [plain]                               # the orphan point is skipped
    spy = Spy()
    item = review([context("chunk-y", ["Điều 18. Quyền của các bên", POINT])], monkeypatch, spy=spy)
    assert spy.received[0] == []                                    # nothing safe to send: fail closed
    assert item.potential_risks and item.screening_status == "complete"   # contract-only report intact
    assert "REFERENCE_CONTEXT_NOT_RELEVANT" in item.review_flags


@pytest.mark.parametrize(("name", "texts"), [
    ("lead-in belongs to another khoản (a paragraph in between)",
     [LEAD_A, "a) x;", "b) y;", "2. Mức tiền đặt cọc do hai bên thỏa thuận.", "c) z;", POINT]),
    ("a letter is missing from the list (c) absent)",
     [LEAD_B, "a) x;", "b) y;", POINT]),
    ("the list does not start at a) although a colon line precedes it",
     [LEAD_B, "b) y;", "c) z;", POINT]),
    ("a block is missing between the lead-in and the point (gap in the source)",
     [LEAD_B, "a) x;", "b) y;", "c) z;", None, POINT]),
    ("the previous block is a heading",
     ["## Mục 2", "a) x;", "b) y;", "c) z;", POINT]),
    ("the lead-in does not end with a colon",
     ["2. Bên cho thuê nhà ở có các quyền sau đây;", "a) x;", "b) y;", "c) z;", POINT]),
    ("the lead-in is a heading",
     ["## Điều 18. Quyền của bên cho thuê nhà ở:", "a) x;", "b) y;", "c) z;", POINT]),
])
def test_a_lead_in_that_cannot_be_proven_is_never_used(monkeypatch, name, texts):
    spy = Spy()
    ctx = context("chunk-x", [t if t is not None else "." for t in texts])
    if None in texts:                                             # drop one block from the context
        gap = texts.index(None)
        ctx = ctx.model_copy(update={"fragments": [f for f in ctx.fragments
                                                   if f["source_span"]["block_index"] != gap]})
    review([ctx], monkeypatch, spy=spy)
    assert POINT not in sent_texts(spy), name


def test_a_lead_in_from_another_document_hash_or_scope_is_not_accepted(monkeypatch):
    for change in ({"document_id": "other-doc"}, {"source_sha256": "e" * 64}, {"scope_id": "annex"}):
        ctx = context("chunk-x", list_texts(LEAD_B))
        fragments = [dict(f) for f in ctx.fragments]
        lead = next(f for f in fragments if f["text"] == LEAD_B)
        lead.update(change)
        spy = Spy()
        review([ctx.model_copy(update={"fragments": fragments})], monkeypatch, spy=spy)
        assert POINT not in sent_texts(spy), change


def test_a_lead_in_that_is_not_among_the_top_ranked_passages_is_still_found(monkeypatch):
    spy = Spy()
    review([context("chunk-x", list_texts(LEAD_B) + filler("n", 30))], monkeypatch, spy=spy)
    assert sent_texts(spy)[:2] == [LEAD_B, POINT]                   # found in the whole context, not in top-k


def test_a_lead_in_over_2000_characters_is_not_used(monkeypatch):
    long_lead = "2. " + "Bên cho thuê nhà ở có các quyền " * 70 + "sau đây:"
    assert len(long_lead) > 2000
    spy = Spy()
    review([context("chunk-x", list_texts(long_lead))], monkeypatch, spy=spy)
    assert POINT not in sent_texts(spy)


def test_two_tied_points_of_two_subjects_each_keep_only_their_own_lead_in(monkeypatch):
    """Ranking is unchanged, so the tie goes to the earlier passage; it is not steered to either party."""
    point_b = "d) Bên thuê được hoàn trả tiền đặt cọc khi kết thúc hợp đồng thuê;"
    texts = ["Điều 18. Quyền của các bên", LEAD_A, *OTHER, POINT, LEAD_B, *OTHER, point_b]
    spy = Spy()
    review([context("chunk-x", texts)], monkeypatch, spy=spy)
    assert sent_texts(spy) == [LEAD_A, POINT]                      # earlier tie wins; pair is internally correct
    swapped = ["Điều 18. Quyền của các bên", LEAD_B, *OTHER, point_b, LEAD_A, *OTHER, POINT]
    spy = Spy()
    review([context("chunk-x", swapped)], monkeypatch, spy=spy)
    assert sent_texts(spy) == [LEAD_B, point_b]                    # same rule, other order: no party preferred


def test_passages_that_are_not_list_items_behave_exactly_as_before(monkeypatch):
    plain = [f"Tiền đặt cọc được hoàn trả khi kết thúc hợp đồng thuê, mục {n}." for n in range(3)]
    spy = Spy()
    review([context("chunk-x", ["Điều 18. Quy định chung", *plain])], monkeypatch, spy=spy)
    ctx = context("chunk-x", ["Điều 18. Quy định chung", *plain])
    candidates = [("Tiền đặt cọc được hoàn trả khi nào?", MvpReferenceContext(
        namespace_id=ctx.candidate.namespace_id, chunk_id="chunk-x", document_id="doc", source_sha256="d" * 64,
        scope_id="scope", source_span=f["source_span"], excerpt=f["text"])) for f in ctx.fragments]
    assert [r.excerpt for r in spy.received[0]] == [r.excerpt for r in
                                                    mvp_module._rank_reasoning_references(candidates)]


def test_at_most_two_excerpts_and_each_at_most_2000_characters_reach_the_model(monkeypatch):
    texts = ["Điều 18", LEAD_B, *OTHER, POINT, "e) Bên thuê được hoàn trả tiền đặt cọc đúng hạn;",
             "g) Bên thuê được hoàn trả tiền đặt cọc khi chấm dứt hợp đồng;"]
    spy = Spy()
    review([context("chunk-x", texts)], monkeypatch, spy=spy)
    sent = spy.received[0]
    assert len(sent) == 2 and all(len(ref.excerpt) <= 2000 for ref in sent)
    assert sent[0].excerpt == LEAD_B                                # the pair fills both places


def test_pairing_never_creates_validated_evidence_nor_changes_the_source_checks(monkeypatch):
    counters = {}
    item = review([context("chunk-x", list_texts(LEAD_B))], monkeypatch, counters=counters)
    assert item.legal_references == [] and item.query_attempts[-1].validated_evidence_count == 0
    assert counters["reference_checks"] == 1
    assert item.legal_context_status == "source_checked_reference_available"


def test_provenance_of_both_sent_excerpts_is_exactly_that_of_their_source_blocks(monkeypatch):
    ctx = context("chunk-x", list_texts(LEAD_B))
    spy = Spy()
    review([ctx], monkeypatch, spy=spy)
    by_block = {f["source_span"]["block_index"]: f for f in ctx.fragments}
    for ref in spy.received[0]:
        source = by_block[ref.source_span.block_index]
        assert (ref.document_id, ref.source_sha256, ref.scope_id, ref.excerpt) == (
            source["document_id"], source["source_sha256"], source["scope_id"], source["text"])
        assert ref.source_span.model_dump() == source["source_span"]
        assert (ref.namespace_id, ref.chunk_id) == (ctx.candidate.namespace_id, "chunk-x")
        assert ref.legal_status == "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."


def test_both_sent_excerpts_stay_in_the_report_even_when_the_report_has_to_cut(monkeypatch):
    spy = Spy()
    item = review([context("chunk-x", list_texts(LEAD_B) + filler("n", 40))], monkeypatch, spy=spy)
    assert "MVP_REFERENCE_CONTEXT_TRUNCATED" in item.review_flags and len(item.reference_contexts) == 24
    assert {LEAD_B, POINT} <= set(excerpts(item))


def test_a_pair_over_the_input_budget_is_dropped_by_the_existing_mechanism_not_by_this_rule():
    from app.tests.ai.test_gemini_risk_selection import clause
    from app.tests.ai.test_gemini_token_preflight import Sdk, reasoner

    sdk = Sdk(count=lambda prompt: 5000 if '"excerpt"' in prompt else 300)
    refs = [MvpReferenceContext(
        namespace_id="ns", chunk_id="c", document_id="doc", source_sha256="d" * 64, scope_id="scope",
        source_span={"block_index": i, "start": i * 10, "end": i * 10 + 5}, excerpt=text)
        for i, text in ((1, LEAD_B), (5, POINT))]
    result = reasoner(sdk).generate_selection(clause(), ["price_change"], refs)
    assert result.references_dropped is True and sdk.kinds == ["count", "count", "generate"]


def test_a_service_level_budget_drop_keeps_the_contract_only_report(monkeypatch):
    class Dropping(Spy):
        def generate_selection(self, clause, topics, references, **kwargs):
            result = super().generate_selection(clause, topics, references, **kwargs)
            return type(result)(result.candidate, result.input_tokens, result.output_tokens,
                                result.request_count, references_dropped=True)

    item = review([context("chunk-x", list_texts(LEAD_B))], monkeypatch, spy=Dropping())
    assert "REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET" in item.review_flags
    assert item.potential_risks and item.screening_status == "complete"


def test_a_note_quote_that_spans_the_boundary_of_two_excerpts_is_rejected_by_the_existing_validator():
    from app.schemas.contract_risk_selection import RiskSelectionCandidate
    from app.services.legal_reasoning_mvp import validate_risk_selection
    from app.tests.ai.test_gemini_risk_selection import clause

    refs = [MvpReferenceContext(
        namespace_id="ns", chunk_id="c", document_id="doc", source_sha256="d" * 64, scope_id="scope",
        source_span={"block_index": i, "start": i * 100, "end": i * 100 + len(text)}, excerpt=text)
        for i, text in ((1, LEAD_B), (5, POINT))]
    spanning = LEAD_B[-12:] + " " + POINT[:20]
    joined = RiskSelectionCandidate.model_validate({"items": [], "legal_notes": [
        {"reference_index": 0, "exact_quote": spanning}]})
    alone = RiskSelectionCandidate.model_validate({"items": [], "legal_notes": [
        {"reference_index": 1, "exact_quote": POINT}]})
    source = clause()
    assert validate_risk_selection(source, joined, refs).rejected_notes == 1
    assert validate_risk_selection(source, alone, refs).rejected_notes == 0


ARTIFACT = Path(r"C:\Users\quang\AppData\Local\safenest-phase3\phase3_tier2_20261103T135427Z_6a7c18cc"
                r"\report_P3-C05.json")


@pytest.mark.skipif(not ARTIFACT.exists(), reason="owner's Tier 2 artifact is not on this machine")
def test_replay_on_the_tier2_run2_passages_pairs_each_point_with_its_own_lead_in():
    item = json.loads(ARTIFACT.read_text(encoding="utf-8"))["items"][0]
    query = next(a["query_text"] for a in item["query_attempts"] if a["outcome"] == "accepted_reference")
    refs = [MvpReferenceContext.model_validate(x) for x in item["reference_contexts"]]
    candidates = [(query, ref) for ref in refs]
    before = mvp_module._rank_reasoning_references(candidates)
    after = mvp_module._select_reasoning_references(candidates, refs)
    assert [r.excerpt[:2] for r in before] == ["đ)", "d)"]          # two orphan points, as in the live run
    assert [r.excerpt[:2] for r in after] == ["1.", "đ)"]            # the lead-in of đ) comes first
    assert after[0].source_span.block_index + 5 == after[1].source_span.block_index   # lead-in, a) … đ)
    assert after[0].excerpt.rstrip().endswith(":") and "bên bán" in after[0].excerpt.lower()
    # Fail closed on the real data: without the lead-in of đ) that item is dropped, and the next
    # candidate, d) of the other list, is paired with ITS OWN lead-in.
    no_first_lead_in = [r for r in refs if r.source_span.block_index != after[0].source_span.block_index]
    chosen = mvp_module._select_reasoning_references([(query, r) for r in no_first_lead_in], no_first_lead_in)
    assert [r.excerpt[:2] for r in chosen] == ["2.", "d)"]
    assert "Bên cho thuê nhà ở" in chosen[0].excerpt


def test_every_selected_point_in_any_shape_is_preceded_by_its_own_lead_in():
    """Property check over shuffled-size lists: no point is ever sent without the block right before 'a)'."""
    for size in range(1, 8):
        letters = "abcdđeg"[:size]
        items = [f"{letter}) Bên thuê được hoàn trả tiền đặt cọc khi kết thúc hợp đồng, mục {letter};"
                 for letter in letters]
        texts = ["Điều 1", LEAD_B, *items]
        ctx = context("chunk-p", texts)
        refs = [MvpReferenceContext(
            namespace_id="ns", chunk_id="chunk-p", document_id="doc", source_sha256="d" * 64, scope_id="scope",
            source_span=f["source_span"], excerpt=f["text"]) for f in ctx.fragments]
        chosen = mvp_module._select_reasoning_references(
            [("Tiền đặt cọc được hoàn trả khi nào?", r) for r in refs], refs)
        assert len(chosen) <= 2
        for ref in chosen:
            if ref.excerpt[1:2] == ")":
                assert chosen[0].excerpt == LEAD_B and chosen[0] is not ref


def test_the_walk_itself_refuses_a_block_of_another_document_hash_or_scope():
    """The pool is already keyed by context, so this is the second line of defence: tested directly."""
    def ref(block, text, **change):
        values = dict(namespace_id="ns", chunk_id="c", document_id="doc", source_sha256="d" * 64,
                      scope_id="scope", source_span={"block_index": block, "start": block * 10,
                                                     "end": block * 10 + 5}, excerpt=text)
        values.update(change)
        return MvpReferenceContext(**values)

    point = ref(2, "a) Bên thuê được hoàn trả tiền đặt cọc;")
    key = mvp_module._context_key(point)
    good = {1: ref(1, LEAD_B), 2: point}
    assert mvp_module._find_lead_in(point, {key: good}) is good[1]
    for change in ({"document_id": "other"}, {"source_sha256": "e" * 64}, {"scope_id": "annex"},
                   {"chunk_id": "other-chunk"}, {"namespace_id": "other-ns"}):
        mixed = {1: ref(1, LEAD_B, **change), 2: point}
        assert mvp_module._find_lead_in(point, {key: mixed}) is None, change
