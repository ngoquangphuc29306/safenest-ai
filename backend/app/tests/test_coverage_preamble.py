"""Preamble (text before the first article heading): conservative shape classification. Pure; synthetic text only."""

from uuid import uuid4

import pytest

from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    PageSourceProvenance,
)
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.coverage_preamble import classify_preamble, find_preamble, first_article_heading


@pytest.mark.parametrize(("text", "expected"), [
    ("HỢP ĐỒNG THUÊ PHÒNG TRỌ", "title_only"),
    ("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\nĐộc lập - Tự do - Hạnh phúc\nHỢP ĐỒNG THUÊ PHÒNG TRỌ", "title_only"),
    ("Hôm nay, ngày 05 tháng 11 năm 2026", "party_details"),
    ("Bên A: Nguyễn Văn A, CCCD 012345678901, địa chỉ: 12 Đường Số 3\nĐiện thoại: 0901234567", "party_details"),
    ("HỢP ĐỒNG THUÊ PHÒNG TRỌ\nBên A: Nguyễn Văn A\nBên B: Trần Thị B", "party_details"),
    ("Bên B phải trả tiền thuê hằng tháng", "substantive"),
    ("Căn cứ Bộ luật Dân sự năm 2015", "unclassified"),
])
def test_classification_table(text, expected):
    assert classify_preamble(text) == expected


@pytest.mark.parametrize("text", [
    "HỢP ĐỒNG THUÊ — Bên B phải trả 3.000.000 đồng",
    "Bên A: Trần Thị B, đặt cọc 3.000.000 đồng",
    "Hai bên thỏa thuận như sau",
    "Bên A được quyền vào phòng",
    "Căn cứ nhu cầu của hai bên, Bên B cam kết thanh toán đúng hạn",
])
def test_adversarial_obligations_are_substantive(text):
    assert classify_preamble(text) == "substantive"


@pytest.mark.parametrize("text", [
    "***",
    "HỢP ĐỒNG\nTHUÊ\nPHÒNG\nTRỌ\nMẪU",                 # more than three title lines
    "HỢP ĐỒNG " + "THUÊ PHÒNG " * 12,                  # one line longer than 100 characters
    "Ghi chú: xem phụ lục kèm theo.",                 # ends a sentence, no party label
    "Số hợp đồng 2026/001",                          # digit run inside a would-be title
    "",
    "   \n  ",
])
def test_unknown_shapes_are_never_harmless(text):
    assert classify_preamble(text) == "unclassified"


def test_precedence_takes_the_heaviest_class():
    text = "HỢP ĐỒNG THUÊ PHÒNG TRỌ\nBên A: Nguyễn Văn A\nBên B có nghĩa vụ giữ gìn tài sản"
    assert classify_preamble(text) == "substantive"
    assert classify_preamble("HỢP ĐỒNG THUÊ PHÒNG TRỌ\nGhi chú: xem phụ lục kèm theo.") == "unclassified"


def test_find_preamble_none_when_article_one_starts_the_text():
    assert find_preamble({1: "Điều 1. Đối tượng\nBên A cho Bên B thuê phòng."}) is None
    assert find_preamble({1: "  \nĐiều 1. Đối tượng\nNội dung."}) is None


def test_find_preamble_on_one_page():
    pages = {1: "HỢP ĐỒNG THUÊ PHÒNG TRỌ\nĐiều 1. Đối tượng\nNội dung."}
    found = find_preamble(pages)
    assert found.text.strip() == "HỢP ĐỒNG THUÊ PHÒNG TRỌ" and found.pages == 1
    assert found.end_page_offset == pages[1].index("Điều 1")


def test_find_preamble_spans_pages():
    pages = {1: "HỢP ĐỒNG THUÊ PHÒNG TRỌ", 2: "Bên A: Nguyễn Văn A\nĐiều 1. Đối tượng\nNội dung."}
    found = find_preamble(pages)
    assert found.pages == 2 and found.end_page_offset == pages[2].index("Điều 1")
    assert first_article_heading(pages) == (2, pages[2].index("Điều 1"))


def test_no_headings_returns_none_for_both():
    pages = {1: "Bên A cho Bên B thuê phòng. Tiền thuê trả hằng tháng."}
    assert first_article_heading(pages) is None and find_preamble(pages) is None


def _extraction(blocks):
    provenance = PageSourceProvenance(source_sha256="a" * 64, content_type="image/png", provider="gemini", model="m",
                                      prompt_version="p", attempts=1, latency_ms=0)
    return ContractExtractionResult(
        contract_id=uuid4(), ocr_run_id=uuid4(), method="ocr", input_quality="acceptable",
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=t) for t in blocks], provenance=provenance)],
        metadata=ExtractionMetadata(provider="gemini", model="m", prompt_version="p", attempts=1, latency_ms=0))


@pytest.mark.parametrize("blocks", [
    ["HỢP ĐỒNG THUÊ PHÒNG TRỌ", "Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.", "Điều 2. Giá\nBa triệu đồng."],
    ["HỢP ĐỒNG THUÊ PHÒNG TRỌ\nĐiều 1. Đối tượng\nBên A cho Bên B thuê phòng.", "Điều 2. Giá\nBa triệu đồng."],
])
def test_first_heading_matches_the_clause_splitter(blocks):
    extraction = _extraction(blocks)
    clauses = extract_contract_clauses(extraction)
    page_text = "\n".join(blocks)
    first = clauses[0].source_segments[0]
    block_offset = sum(len(text) + 1 for text in blocks[:first.block_index])
    assert first_article_heading({1: page_text}) == (1, block_offset + first.start_offset)


# --- review fixes: harmless classes need positive evidence on the WHOLE line (C1, I1, I2) ---------------------------
@pytest.mark.parametrize("text", [
    "Bên A miễn trách nhiệm mọi mất mát tài sản của Bên B",
    "Bà B chịu mọi chi phí sửa nhà",
    "BÊN B CHỊU TOÀN BỘ RỦI RO",
    "Bên B sẽ mất toàn bộ cọc nếu dọn đi",
    "Bên B thuê phòng trong 12 tháng",
    "Bên A nhận trước 3.000.000đ tiền nhà",
    "Bên B trả 3tr mỗi tháng",
    "Đại diện bên B cho phép Bên A vào phòng bất cứ lúc nào",
    "Bên A giữ bản gốc CCCD của Bên B",
    "Chúng tôi gồm: bên thuê từ bỏ mọi khiếu nại",
    "Tại đây Bên B nộp trước sáu tháng tiền nhà",
    "Bên A: Toàn Quyền Vào Phòng",
    "Ben B phai tra tien thue hang thang",
    "HỢP ĐỒNG THUÊ PHÒNG\nMỗi tháng năm triệu",
    "HỢP ĐỒNG KHÔNG HOÀN TIỀN",
])
def test_review_adversarial_preambles_are_never_harmless(text):
    assert classify_preamble(text) in {"substantive", "unclassified"}


@pytest.mark.parametrize("text", ["Căn cứ vào nhu cầu và khả năng của hai bên", "Căn cứ Luật Nhà ở", "CĂN CỨ BỘ LUẬT DÂN SỰ"])
def test_review_legal_basis_recitals_are_unclassified(text):
    assert classify_preamble(text) == "unclassified"


@pytest.mark.parametrize("text", [
    "Bên A: Trần Văn C, CCCD: 012345678901, địa chỉ: số 12 đường Lê Lợi, phường 5, quận 3, TP Hồ Chí Minh",
    "Bên B (bên thuê): Lê Thị D, sinh năm 2004, điện thoại 0901234567",
    "Chúng tôi gồm:",
    "Hôm nay, ngày 05 tháng 11 năm 2026, tại TP Hồ Chí Minh",
])
def test_review_genuine_party_details_stay_harmless(text):
    assert classify_preamble(text) == "party_details"


# ---- Cloud-4H.1: the administrative preamble of the Cloud-4G.2 contract, and what must stay substantive ----------------------------
ADMIN_PREAMBLE = """CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM
Độc lập – Tự do – Hạnh phúc
Đà Nẵng, ngày 1 tháng 5 năm 2026
HỢP ĐỒNG THUÊ NHÀ TRỌ
Số: /HĐTNT
Hôm nay, ngày 1 tháng 5 năm 2026, tại địa chỉ:
BÊN CHO THUÊ (Bên A):
Họ và tên:
BÊN THUÊ (Bên B):
Bà:
Sau khi cùng bàn bạc trên tinh thần tự nguyện, hai bên đồng ý ký kết hợp đồng thuê nhà trọ với các điều khoản như sau:"""


def test_the_administrative_preamble_is_harmless_not_substantive():
    """Before: the single word "đồng ý" in the formal acceptance sentence made the whole preamble substantive."""
    assert classify_preamble(ADMIN_PREAMBLE) == "party_details"


@pytest.mark.parametrize("line", [
    "Đà Nẵng, ngày 1 tháng 5 năm 2026", "Hà Nội, ngày 05 tháng 11 năm 2026", "Số: 12/2026/HĐTNT", "Số: /HĐTNT", "Số hợp đồng: …",
    "Họ và tên:", "BÊN THUÊ (Bên B):", "Bà:", "Ông: ......", "Địa chỉ thường trú: ________",
    "Hôm nay, ngày 1 tháng 5 năm 2026, tại địa chỉ:", "Hôm nay, ngày 1 tháng 5 năm 2026, tại: …",
    "Hai bên đồng ý ký kết hợp đồng thuê phòng trọ với các điều khoản sau:",
    "Sau khi cùng bàn bạc trên tinh thần tự nguyện, hai bên thống nhất ký kết hợp đồng thuê căn hộ với các điều khoản sau đây:",
])
def test_each_administrative_shape_is_recognised_inside_a_preamble(line):
    assert classify_preamble("HỢP ĐỒNG THUÊ NHÀ TRỌ\n" + line) in {"party_details", "title_only"}


@pytest.mark.parametrize("text", [
    ADMIN_PREAMBLE + "\nBên B đặt cọc 1 tháng tiền nhà",                                   # a deposit condition
    ADMIN_PREAMBLE + "\nTiền thuê 1.500.000 đồng một tháng",                               # an amount
    ADMIN_PREAMBLE + "\nBên B không được chuyển nhượng quyền thuê",                        # a right
    ADMIN_PREAMBLE + "\nHợp đồng chấm dứt khi hết hạn",                                    # a termination condition
    "Hai bên đồng ý ký kết hợp đồng thuê nhà trọ, Bên B trả 3 triệu với các điều khoản như sau:",   # an amount INSIDE the acceptance line
    "Hai bên đồng ý Bên B không phải trả tiền cọc",                                          # "đồng ý" followed by a commitment
    "Hai bên đồng ý ký kết hợp đồng bảo lãnh vay với các điều khoản như sau:",              # an object that is not a plain lease
    "Hai bên đồng ý ký kết hợp đồng thuê nhà trọ với các điều khoản như sau: Bên B được miễn phí điện",   # trailing content
])
def test_substance_next_to_administrative_lines_keeps_the_preamble_substantive(text):
    assert classify_preamble(text) == "substantive"


@pytest.mark.parametrize("text", [
    ADMIN_PREAMBLE + "\nGhi chú: xem phụ lục kèm theo",       # an unknown line: not harmless, not provably substantive
    "Hai bên đồng ý ký kết hợp đồng thuê nhà với các điều khoản như sau:",   # nothing but the acceptance sentence: no positive evidence
    "Căn cứ Bộ luật Dân sự năm 2015\n" + ADMIN_PREAMBLE,                    # legal-basis recital (decision U4)
])
def test_when_unsure_the_preamble_stays_unclassified_and_the_report_stays_degraded(text):
    assert classify_preamble(text) == "unclassified"
