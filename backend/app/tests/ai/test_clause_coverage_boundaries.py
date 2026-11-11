"""W1-T2: where each clause/segment limit fires, and what a document right at each boundary does.

Measured on origin/dev 51ea372 (and documented here so a change of any value is a visible test failure):

  MAX_FRAGMENTS = 1000     contract_legal_retrieval: guards the cost of SPLITTING (raised while blocks are split into fragments)
  MAX_CLAUSES   = 20       contract_legal_retrieval: the product limit, applied to ASSEMBLED clauses; never a truncation
  MAX_SEGMENTS  = 50       schemas.coverage: one Coverage Ledger entry lists at most 50 source segments (one per OCR block it covers)
  ExtractedBlock text <= 20_000 characters, <= 200 blocks per page (OCR candidate/page schema)

PR #11 attaches heading-less OCR blocks to their article, so a clause can now hold many segments. An article of 51 blocks used to end in an UNTYPED
pydantic ValidationError from build_coverage_draft (PIPELINE_ERROR). The assembly now never builds a clause with more than MAX_SEGMENTS segments;
the remainder is a separate, flagged continuation. All text below is synthetic.
"""

from __future__ import annotations

import pytest

from app.schemas.coverage import MAX_COVERAGE_ENTRIES, MAX_SEGMENTS
from app.services.contract_legal_retrieval import (
    MAX_CLAUSES,
    MAX_FRAGMENTS,
    ContractClauseLimitExceeded,
    extract_contract_clauses,
)
from app.tests.ai.test_clause_assembly_blocks import extraction_of
from app.tests.test_coverage_validation import check, prepared


def article(number, bullets):
    return [f"Điều {number}. Nội dung số {number}"] + [f"- Mục {number}.{i}: Bên B giữ gìn phòng sạch sẽ." for i in range(bullets)]


def covered_blocks(clauses):
    """Every (page, block_index) a clause's segments cover, in order."""
    return [(s.page_number, s.block_index) for clause in clauses for s in clause.source_segments]


def test_the_limits_are_the_documented_values():
    assert (MAX_FRAGMENTS, MAX_CLAUSES, MAX_SEGMENTS, MAX_COVERAGE_ENTRIES) == (1000, 20, 50, 20)
    assert MAX_COVERAGE_ENTRIES == MAX_CLAUSES                     # a longer contract never gets a report


@pytest.mark.parametrize("blocks", [48, 49, 50, 51, 52, 120, 190])      # one page holds at most 200 blocks
def test_an_article_of_any_number_of_blocks_never_exceeds_the_segment_limit_and_loses_nothing(blocks):
    lines = ["HỢP ĐỒNG"] + article(1, blocks - 1) + article(2, 2)
    clauses = extract_contract_clauses(extraction_of([lines]))
    assert all(len(clause.source_segments) <= MAX_SEGMENTS for clause in clauses)
    expected = [(1, index) for index in range(1, len(lines))]      # block 0 is the preamble: excluded, as always
    assert covered_blocks(clauses) == expected                      # every block exactly once, in order: nothing dropped or duplicated
    assert len(clauses) <= MAX_CLAUSES


@pytest.mark.parametrize("blocks", [49, 50, 51, 120])
def test_the_full_coverage_ledger_is_valid_for_a_long_article(tmp_path, blocks):
    pages = [["HỢP ĐỒNG THUÊ PHÒNG TRỌ"] + article(1, blocks - 1) + article(2, 2)]
    run, draft, quotes = prepared(tmp_path, pages, reasoner=False)
    assert all(len(entry.segments) <= MAX_SEGMENTS for entry in draft.entries)
    check(run, draft, quotes)                                       # the parent invariants all hold; was: ValidationError for >= 51 blocks


def test_a_continuation_that_cannot_be_attached_is_flagged_and_blocks_screening():
    lines = ["HỢP ĐỒNG"] + article(1, 70) + article(2, 2)
    clauses = extract_contract_clauses(extraction_of([lines]))
    first, second = clauses[0], clauses[1]
    assert len(first.source_segments) == MAX_SEGMENTS and first.source_text.startswith("Điều 1")
    assert not second.source_text.startswith("Điều")                # the rest of article 1, kept as its own clause
    for part in (first, second):
        assert "CLAUSE_CONTINUATION_UNRESOLVED" in part.review_flags
        assert "CLAUSE_CONTINUATION_UNRESOLVED" in part.query_generation_blockers   # existing fail-closed rule: not screened as if complete
    assert clauses[-1].source_text.startswith("Điều 2") and "CLAUSE_CONTINUATION_UNRESOLVED" not in clauses[-1].review_flags


def test_a_long_article_that_continues_on_the_next_page_is_split_at_the_limit_too():
    page_1 = ["HỢP ĐỒNG"] + article(1, 45)                        # 46 blocks of article 1 on page 1 ...
    page_1[-1] = page_1[-1].rstrip(".") + ","                     # ... the last one ends mid-sentence, so page 2 genuinely continues it
    page_2 = ["và các nghĩa vụ sau đây:"] + [f"- Tiếp theo {i}: Bên B thanh toán đúng hạn." for i in range(11)] + article(2, 1)
    clauses = extract_contract_clauses(extraction_of([page_1, page_2]))
    assert all(len(clause.source_segments) <= MAX_SEGMENTS for clause in clauses)
    assert any(len({s.page_number for s in clause.source_segments}) == 2 for clause in clauses)      # the page join really happened
    assert covered_blocks(clauses) == [(1, i) for i in range(1, len(page_1))] + [(2, i) for i in range(len(page_2))]


def test_more_than_twenty_clauses_after_assembly_is_still_a_typed_refusal_never_a_truncation():
    lines = ["HỢP ĐỒNG"] + [line for n in range(1, MAX_CLAUSES + 1) for line in article(n, 1)]
    assert len(extract_contract_clauses(extraction_of([lines]))) == MAX_CLAUSES
    with pytest.raises(ContractClauseLimitExceeded):
        extract_contract_clauses(extraction_of([lines + article(MAX_CLAUSES + 1, 1)]))
    # a long article that has to be split counts its pieces: 19 short articles + one 120-block article = 21 clauses
    packed = ["HỢP ĐỒNG"] + [line for n in range(1, 20) for line in article(n, 1)] + article(20, 119)
    with pytest.raises(ContractClauseLimitExceeded):
        extract_contract_clauses(extraction_of([packed]))


def test_the_fragment_guard_still_refuses_an_absurd_number_of_blocks():
    lines = ["HỢP ĐỒNG"] + article(1, MAX_FRAGMENTS + 5)
    pages = [lines[i:i + 150] for i in range(0, len(lines), 150)]           # <= 200 blocks per page, 7 pages
    with pytest.raises(ContractClauseLimitExceeded):
        extract_contract_clauses(extraction_of(pages))


# ---- boundaries between neighbouring articles -------------------------------------------------------------------------------------
def test_a_heading_alone_in_its_block_takes_the_following_blocks_as_its_body():
    lines = ["HỢP ĐỒNG", "Điều 1. Đối tượng", "- Bên A cho thuê phòng.", "Điều 2", "Thời hạn thuê", "- Mười hai tháng.", "Điều 3. Giá", "- Ba triệu."]
    clauses = extract_contract_clauses(extraction_of([lines]))
    assert [c.source_text.splitlines()[0] for c in clauses] == ["Điều 1. Đối tượng", "Điều 2", "Điều 3. Giá"]
    assert "Mười hai tháng" in clauses[1].source_text and "Mười hai tháng" not in clauses[0].source_text


def test_a_heading_split_across_two_blocks_is_not_invented_but_is_flagged():
    """"Điều" in one block and "2. Thời hạn" in the next is not an article heading. The text stays (attached to the article before it) and the
    clause is flagged, so it is never presented as a clean boundary."""
    lines = ["HỢP ĐỒNG", "Điều 1. Đối tượng", "- Bên A cho thuê phòng.", "Điều", "2. Thời hạn thuê", "- Mười hai tháng."]
    clauses = extract_contract_clauses(extraction_of([lines]))
    assert len(clauses) == 1 and "Mười hai tháng" in clauses[0].source_text and "2. Thời hạn" in clauses[0].source_text
    assert {"CLAUSE_BOUNDARY_UNCERTAIN"} <= set(clauses[0].query_generation_blockers)


def test_a_repeated_heading_makes_two_clauses_and_a_sequence_review_flag():
    lines = ["HỢP ĐỒNG", "Điều 1. Đối tượng", "- Bên A cho thuê phòng.", "Điều 1. Đối tượng (lặp)", "- Bên B thuê phòng."]
    clauses = extract_contract_clauses(extraction_of([lines]))
    assert len(clauses) == 2
    assert all("CLAUSE_NUMBER_SEQUENCE_REVIEW" in c.review_flags for c in clauses)


def test_two_adjacent_articles_on_different_pages_stay_separate():
    clauses = extract_contract_clauses(extraction_of([["HỢP ĐỒNG", *article(1, 3)], [*article(2, 3)]]))
    assert [c.source_text.splitlines()[0][:6] for c in clauses] == ["Điều 1", "Điều 2"]
    assert not any("CLAUSE_CONTINUATION_UNRESOLVED" in c.review_flags for c in clauses)


def test_the_assembly_segment_cap_equals_the_ledger_limit():
    """contract_legal_retrieval keeps a literal copy (import closure of the held-out harness); it must never drift from the ledger's limit."""
    from app.services import contract_legal_retrieval

    assert contract_legal_retrieval.MAX_SEGMENTS == MAX_SEGMENTS


# ---- review follow-up (PR #15): the legal article count is not the Coverage entry count ----------------------------------------------
# MAX_CLAUSES (20) counts ASSEMBLED clauses = Coverage Ledger entries (MAX_COVERAGE_ENTRIES == MAX_CLAUSES). A contract with exactly 20
# numbered articles is within the limit only while every article fits one entry (<= MAX_SEGMENTS = 50 OCR blocks); an article of more blocks
# becomes 2+ entries, so the contract has 21+ entries and is refused with the typed limit error (never truncated, never a partial report).
def twenty_articles(last_blocks):
    return ["HỢP ĐỒNG"] + [line for n in range(1, 20) for line in article(n, 1)] + article(20, last_blocks - 1)


def test_twenty_articles_whose_last_needs_two_entries_is_a_typed_refusal_and_loses_no_source_text():
    fits = twenty_articles(MAX_SEGMENTS)                                  # article 20 = exactly 50 blocks: one entry
    clauses = extract_contract_clauses(extraction_of([fits]))
    assert len(clauses) == MAX_CLAUSES == sum(line.startswith("Điều") for line in fits)
    assert covered_blocks(clauses) == [(1, index) for index in range(1, len(fits))]

    over = twenty_articles(MAX_SEGMENTS + 1)                              # still 20 numbered articles, but article 20 = 51 blocks: 2 entries
    assert sum(line.startswith("Điều") for line in over) == MAX_CLAUSES
    extraction = extraction_of([over])
    before = extraction.model_dump_json()
    with pytest.raises(ContractClauseLimitExceeded) as caught:
        extract_contract_clauses(extraction)
    assert caught.value.code == "contract_clause_limit_exceeded"
    assert "Mục" not in str(caught.value) and "Điều" not in str(caught.value)           # never contract text
    assert extraction.model_dump_json() == before                                       # the OCR evidence is untouched: nothing lost or edited


# ---- review follow-up (PR #15): a 51-block article with OCR uncertainty on both sides of the split ---------------------------------
def test_a_51_block_article_with_uncertainty_on_both_sides_of_the_split_keeps_offsets_and_uncertainty(tmp_path):
    lines = ["HỢP ĐỒNG THUÊ PHÒNG TRỌ"] + article(1, 50) + article(2, 2)         # article 1 = blocks 1..51; block 50 | block 51 is the split
    left, right = 50, 51
    marks = [(0, left, 6, 10), (0, right, 6, 10)]
    run, draft, quotes = prepared(tmp_path, [lines], uncertain=marks)
    first, second = run.clauses[0], run.clauses[1]

    assert [len(first.source_segments), len(second.source_segments)] == [MAX_SEGMENTS, 1]
    assert [(s.block_index, s.start_offset, s.end_offset) for s in first.source_segments[-1:] + second.source_segments] == [
        (left, 0, len(lines[left])), (right, 0, len(lines[right]))]                     # exact block-relative offsets, nothing cut
    assert "".join(s.source_text for s in first.source_segments + second.source_segments) == "".join(lines[1:right + 1])
    for segment in (first.source_segments[-1], second.source_segments[0]):
        assert [(u.start_offset, u.end_offset) for u in segment.uncertainty_spans] == [(6, 10)]   # preserved on its own side, not moved or merged
    assert sum(len(s.uncertainty_spans) for s in first.source_segments + second.source_segments) == 2

    entries = draft.entries[:2]
    assert [e.completion for e in entries] == ["incomplete", "incomplete"]              # the cut piece is never screened as complete
    assert all(e.source == "ocr_uncertain" and e.incomplete_reasons for e in entries)
    page = run.pages[1]
    for entry in entries:
        for span in entry.segments:                                                      # page offsets address exactly the block's own text
            assert page[span.page_start:span.page_end] == lines[span.block_index]
            assert page[span.page_start + 6:span.page_start + 10] == lines[span.block_index][6:10]
    assert draft.extraction.uncertain_spans == 2
    check(run, draft, quotes)                                                            # the parent Coverage Ledger validates it
