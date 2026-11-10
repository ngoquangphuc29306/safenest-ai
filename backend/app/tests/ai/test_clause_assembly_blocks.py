"""Cloud-5.5A: the 20-clause limit counts clauses, not the OCR blocks they happen to arrive in.

A photographed two-page contract with FOUR articles and many "-" bullets failed with ContractClauseLimitExceeded. OCR may return every
printed line or bullet as its own block; the splitter kept the text between two headings together only INSIDE one block, so each heading-less
bullet block became a clause of its own, and the limit was checked on those fragments before page assembly. The contract text below is
SYNTHETIC: only the structure of the failing document is reproduced (colon headings, bullets, sub-headings, a heading alone at the foot of
page 1 and its body at the top of page 2, a signature line).
"""

from __future__ import annotations

import re
from uuid import uuid4

import pytest

from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    InputQuality,
    UncertaintyKind,
    UncertaintySpan,
)
from app.services.contract_legal_retrieval import (
    MAX_CLAUSES,
    ContractClauseLimitExceeded,
    extract_contract_clauses,
)

PREAMBLE = [
    "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", "Độc lập – Tự do – Hạnh phúc", "HỢP ĐỒNG THUÊ PHÒNG TRỌ", "Chúng tôi gồm:",
    "1. Đại diện bên cho thuê phòng trọ (Bên A):", "Chủ nhà: ..............", "2. Bên thuê phòng trọ (Bên B):", "Ông/bà: ..............",
]
PAGE_1 = [
    "Điều 1: Nội dung hợp đồng.",
    "- Bên A đồng ý cho Bên B thuê một phòng tại địa chỉ ghi trong hợp đồng.",
    "- Giá thuê và ngày thanh toán do hai bên ghi trong hợp đồng.",
    "- Giá này không thay đổi cho đến hết thời hạn hợp đồng.",
    "- Hình thức thanh toán: bằng tiền mặt hoặc chuyển khoản vào đầu mỗi tháng.",
    "- Tiền điện tính theo chỉ số công tơ, thanh toán vào đầu các tháng.",
    "- Tiền nước tính theo chỉ số đồng hồ, thanh toán vào đầu các tháng.",
    "- Tiền đặt cọc do hai bên ghi trong hợp đồng.",
    "Điều 2: Thời hạn cho thuê phòng.",
]
PAGE_2 = [
    "Hợp đồng có giá trị kể từ ngày bắt đầu đến ngày kết thúc ghi trong hợp đồng.",
    "Điều 3: Trách nhiệm của các bên.",
    "* Trách nhiệm của bên A:",
    "- Tạo mọi điều kiện thuận lợi để bên B thực hiện hợp đồng.",
    "- Giao phòng, cung cấp nguồn điện, nước cho bên B sử dụng.",
    "* Trách nhiệm của bên B:",
    "- Thanh toán đầy đủ các khoản tiền theo đúng thỏa thuận.",
    "- Bảo quản các trang thiết bị và cơ sở vật chất của bên A.",
    "- Không được tự ý sửa chữa, cải tạo cơ sở vật chất khi chưa được sự đồng ý của bên A.",
    "- Giữ gìn vệ sinh trong và ngoài khuôn viên khu vực sử dụng chung.",
    "- Bên B phải chấp hành mọi quy định của pháp luật và quy định của địa phương.",
    "- Bên B không được cho khách lạ ở qua đêm.",
    "Điều 4: Trách nhiệm chung.",
    "- Hai bên phải tạo điều kiện cho nhau thực hiện hợp đồng.",
    "- Bên nào vi phạm các điều khoản đã thỏa thuận thì bên còn lại có quyền chấm dứt hợp đồng.",
    "- Một trong hai bên muốn chấm dứt hợp đồng trước thời hạn thì phải báo trước ít nhất 30 ngày.",
    "- Bên A sẽ hoàn trả tiền đặt cọc cho bên B sau khi bàn giao phòng.",
    "- Bên nào vi phạm điều khoản chung thì phải chịu trách nhiệm trước pháp luật.",
    "- Hợp đồng được lập thành 03 bản có giá trị pháp lý như nhau.",
    "ĐẠI DIỆN BÊN B                    ĐẠI DIỆN BÊN A",
]
BODY_LINES = PAGE_1 + PAGE_2


def per_line(lines):
    return list(lines)


def per_page(lines):
    return ["\n".join(lines)]


def per_article(lines):
    blocks, current = [], []
    for line in lines:
        if line.startswith("Điều") and current:
            blocks.append("\n".join(current))
            current = []
        current.append(line)
    return [*blocks, "\n".join(current)]


GRANULARITIES = {"one block per printed line": per_line, "one block per article": per_article, "one block per page": per_page}


def pages_of(shape, *, preamble=True):
    return [shape(PREAMBLE + PAGE_1 if preamble else PAGE_1), shape(PAGE_2)]


def extraction_of(pages, *, spans=None):
    spans = spans or {}
    return ContractExtractionResult(
        contract_id=uuid4(), method=ExtractionMethod.OCR, input_quality=InputQuality.ACCEPTABLE,
        pages=[ExtractedPage(page_number=number, blocks=[
            ExtractedBlock(text=text, uncertainty_spans=spans.get((number, index), []))
            for index, text in enumerate(blocks)]) for number, blocks in enumerate(pages, 1)],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1))


def squash(text):
    return re.sub(r"\s+", " ", text).strip()


def test_the_fixture_really_has_more_fragments_than_the_limit():
    """Guards the meaning of the tests below: 4 articles, but more printed lines than MAX_CLAUSES."""
    assert len(per_line(BODY_LINES)) > MAX_CLAUSES
    assert sum(line.startswith("Điều") for line in BODY_LINES) == 4


@pytest.mark.parametrize("shape", GRANULARITIES.values(), ids=GRANULARITIES.keys())
def test_four_articles_are_four_clauses_whatever_the_block_granularity(shape):
    clauses = extract_contract_clauses(extraction_of(pages_of(shape)))
    assert [clause.source_text.split(":")[0] for clause in clauses] == ["Điều 1", "Điều 2", "Điều 3", "Điều 4"]


def test_every_granularity_gives_the_same_clauses_text_and_issues():
    results = {name: extract_contract_clauses(extraction_of(pages_of(shape))) for name, shape in GRANULARITIES.items()}
    reference = results["one block per page"]
    for name, clauses in results.items():
        assert [c.source_text for c in clauses] == [c.source_text for c in reference], name
        assert [c.legal_issues for c in clauses] == [c.legal_issues for c in reference], name
        assert [c.clause_type for c in clauses] == [c.clause_type for c in reference], name


def test_no_text_after_the_first_article_is_dropped_and_none_leaks_across_articles():
    clauses = extract_contract_clauses(extraction_of(pages_of(per_line)))
    joined = squash(" ".join(clause.source_text for clause in clauses))
    for line in BODY_LINES:
        assert squash(line) in joined, line
    by_article = {int(re.match(r"Điều (\d)", c.source_text).group(1)): c.source_text for c in clauses}
    assert "Tiền điện" in by_article[1] and "Tiền điện" not in by_article[2]
    assert "Hợp đồng có giá trị kể từ ngày" in by_article[2]                  # the body at the top of page 2 follows its heading
    assert "Bên B không được cho khách lạ" in by_article[3] and "Hợp đồng được lập thành 03 bản" in by_article[4]
    assert "Điều 4" not in by_article[3]


def test_text_before_the_first_article_is_still_excluded():
    clauses = extract_contract_clauses(extraction_of(pages_of(per_line)))
    assert not any("CỘNG HÒA" in clause.source_text or "Chủ nhà" in clause.source_text for clause in clauses)


def test_a_joined_clause_keeps_every_block_as_an_exact_addressable_segment():
    extraction = extraction_of(pages_of(per_line))
    clauses = extract_contract_clauses(extraction)
    first = clauses[0]
    assert len(first.source_segments) == 8                                    # the heading and its seven bullets
    for clause in clauses:
        for segment in clause.source_segments:
            block = extraction.pages[segment.page_number - 1].blocks[segment.block_index]
            assert block.text[segment.start_offset:segment.end_offset] == segment.source_text
    assert (first.page_number, first.block_index) == (1, len(PREAMBLE))
    assert len({clause.clause_id for clause in clauses}) == 4


def test_the_limit_is_still_enforced_on_clauses_never_by_truncation():
    def contract(articles):
        lines = ["HỢP ĐỒNG"] + [line for n in range(1, articles + 1) for line in (f"Điều {n}: Quy định số {n}.", f"- Nội dung mục {n}.")]
        return extraction_of([per_line(lines)])

    assert len(extract_contract_clauses(contract(MAX_CLAUSES))) == MAX_CLAUSES
    with pytest.raises(ContractClauseLimitExceeded):
        extract_contract_clauses(contract(MAX_CLAUSES + 1))


def test_an_ocr_uncertain_edge_keeps_the_fragment_separate_and_flagged():
    """Joining must never hide an uncertainty: a bullet whose first characters are uncertain stays its own clause."""
    uncertain = {(1, len(PREAMBLE) + 3): [UncertaintySpan(start_offset=0, end_offset=3, kind=UncertaintyKind.AMBIGUOUS)]}
    clauses = extract_contract_clauses(extraction_of(pages_of(per_line), spans=uncertain))
    assert len(clauses) > 4
    flagged = [c for c in clauses if "OCR_UNCERTAIN_SPAN" in c.review_flags]
    assert flagged and all(c.source_text.startswith("- Giá này") or "Giá này" in c.source_text for c in flagged)


def test_an_exception_in_its_own_block_stays_separate_and_flagged_as_an_unresolved_continuation():
    """The existing conservative rule is kept: "Trừ…" in a separate block may qualify the clause before it, so both stay flagged."""
    lines = ["Điều 1: Nội dung.", "- Bên A cho thuê phòng.", "- Bên B thanh toán đúng hạn.",
             "Trừ trường hợp bất khả kháng.", "Điều 2: Thời hạn."]
    clauses = extract_contract_clauses(extraction_of([per_line(lines)]))
    assert [c.source_text.split(":")[0].split("\n")[0] for c in clauses][0] == "Điều 1"
    exception = next(c for c in clauses if c.source_text.startswith("Trừ trường hợp"))
    before = clauses[clauses.index(exception) - 1]
    assert "CLAUSE_CONTINUATION_UNRESOLVED" in exception.review_flags and "CLAUSE_CONTINUATION_UNRESOLVED" in before.review_flags
    assert "Bên B thanh toán đúng hạn" in before.source_text


def test_a_line_that_cites_another_article_is_not_absorbed_silently():
    lines = ["Điều 1: Nội dung.", "- Bên A cho thuê phòng.", "Điều 5 của hợp đồng này có quy định khác.", "- Bên B thanh toán đúng hạn."]
    clauses = extract_contract_clauses(extraction_of([per_line(lines)]))
    assert any(c.source_text.startswith("Điều 5 của hợp đồng") for c in clauses)


def test_a_contract_without_any_article_heading_keeps_one_clause_per_paragraph():
    lines = ["Bên A cho Bên B thuê một phòng.", "Bên B thanh toán tiền thuê hằng tháng.", "Hợp đồng lập thành hai bản."]
    clauses = extract_contract_clauses(extraction_of([per_line(lines)]))
    assert [c.source_text for c in clauses] == lines


# ---- the whole offline path: the Coverage Ledger must say the same thing for the same contract ---------------------------------------
def _ledger(report):
    cov = report.coverage
    return ([(i.article_number, i.outcome, i.completion, tuple(i.incomplete_reasons)) for i in cov.items],
            cov.extraction.clauses_extracted, cov.extraction.preamble.classification, cov.summary.incomplete_clauses,
            report.input_quality.value, len(report.findings))


def test_the_coverage_ledger_is_identical_for_one_block_per_line_and_one_block_per_page(tmp_path):
    from pathlib import Path

    from app.tests.ai.legal_rag_world import World
    from app.tests.test_reference_passages import BLDS, run_real_review

    body = (Path(__file__).resolve().parents[1] / "fixtures/legal_real/dieu_329_448_481_blds_2015.md").read_text(encoding="utf-8")
    query = "tiền cọc: bên thuê trả lại tài sản thuê và trả tiền thuê, bên bán bảo đảm vật đủ tiêu chuẩn chất lượng"
    ledgers = {}
    for name in ("one block per page", "one block per printed line"):
        world = World(tmp_path / name.replace(" ", "_"), body, metadata=BLDS)
        report, *_ = run_real_review(world, {"deposit": query}, pages_of(GRANULARITIES[name]))
        ledgers[name] = _ledger(report)
    per_page_ledger, per_line_ledger = ledgers["one block per page"], ledgers["one block per printed line"]
    assert per_line_ledger == per_page_ledger
    items, clauses_extracted = per_line_ledger[0], per_line_ledger[1]
    assert [item[0] for item in items] == [1, 2, 3, 4] and clauses_extracted == 4        # four articles, not one row per bullet
