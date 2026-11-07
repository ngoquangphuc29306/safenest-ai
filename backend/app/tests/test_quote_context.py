"""Synthetic source context must survive before a quotation can be verified."""

import pytest

from app.integrations.ai.adapter import PipelineOutput
from app.services.review_reports import build_report, verify_quote
from app.tests.test_review_models import candidate, evidence, finding


@pytest.mark.parametrize(
    "source,quote",
    [
        ("Bên thuê không được hoàn cọc.", "được hoàn cọc"),
        ("Bên thuê chưa được hoàn cọc.", "được hoàn cọc"),
        ("Bên thuê không được hoàn cọc.", "hoàn cọc"),
        ("Không phải bên thuê không được hoàn cọc.", "bên thuê không được hoàn cọc"),
        ("Không phải không được hoàn cọc.", "không được hoàn cọc"),
        ("Bên thuê được hoàn cọc, trừ trường hợp tự ý hủy hợp đồng.", "Bên thuê được hoàn cọc"),
        ("Trừ trường hợp tự ý hủy, bên thuê được hoàn cọc.", "bên thuê được hoàn cọc"),
        ("Bên thuê được hoàn cọc; trừ trường hợp tự ý hủy hợp đồng.", "Bên thuê được hoàn cọc"),
        ("Bên thuê được hoàn cọc; không áp dụng khi tự ý hủy.", "Bên thuê được hoàn cọc"),
        (
            "Bên thuê được hoàn cọc. Việc hoàn cọc không áp dụng khi tự ý hủy.",
            "Bên thuê được hoàn cọc.",
        ),
        ("Bên thuê được hoàn cọc. Tuy nhiên, phải báo trước 30 ngày.", "Bên thuê được hoàn cọc."),
        ("Bên thuê được hoàn cọc. Ngoại lệ: tự ý hủy hợp đồng.", "Bên thuê được hoàn cọc."),
        ("Bên thuê được hoàn cọc. (Không áp dụng khi tự ý hủy.)", "Bên thuê được hoàn cọc."),
        ("Bên thuê được hoàn cọc. Không áp dụng khi tự ý hủy.", "Bên thuê được hoàn cọc."),
        ("Nếu báo trước 30 ngày, bên thuê được hoàn cọc.", "bên thuê được hoàn cọc"),
        ("Bên thuê được hoàn cọc khi báo trước 30 ngày.", "Bên thuê được hoàn cọc"),
        ("Bên thuê được hoàn cọc, nhưng không phải mọi trường hợp.", "Bên thuê được hoàn cọc"),
        ("Thời hạn thuê 12 tháng.", "2 tháng"),
        ("Báo trước 30 ngày.", "Báo trước 3 ngày."),
        ("Thời hạn thuê đến 31/10/2026.", "1/10/2026"),
        ("Tiền cọc 10000000 đồng.", "1000000 đồng"),
        ("Tiền cọc 31000000 đồng.", "1000000 đồng"),
        ("Tiền cọc 3.000.000 đồng, không phải 30.000.000 đồng.", "Tiền cọc 3.000.000 đồng"),
        ("Bên thuê được hoàn cọc?", "Bên thuê được hoàn cọc"),
        ("Bên thuê được hoàn cọc…", "Bên thuê được hoàn cọc"),
        ("Bên thuê\u200b được hoàn cọc.", "Bên thuê\u200b được hoàn cọc."),
        (
            "Nếu báo trước: Bên thuê được hoàn cọc. Bên thuê được hoàn cọc.",
            "Bên thuê được hoàn cọc.",
        ),
    ],
)
def test_incomplete_or_conflicting_context_is_uncertain_in_report(source, quote):
    assert verify_quote(quote, 1, {1: source}).quote_status == "uncertain"
    output = PipelineOutput(
        {**candidate(), "findings": [{**finding(), "quote_candidate_text": quote}]},
        evidence(pages={1: source}),
    )
    report = build_report(output, "demo-corpus-v1", lambda *_: [])
    assert report.findings[0].contract_quote.quote_status == "uncertain"
    assert report.findings[0].contract_quote.text == quote


@pytest.mark.parametrize(
    "source,quote",
    [
        ("Bên thuê không được hoàn cọc.", "Bên thuê không được hoàn cọc."),
        ("Bên thuê chưa được hoàn cọc.", "Bên thuê chưa được hoàn cọc."),
        ("Không phải không được hoàn cọc.", "Không phải không được hoàn cọc."),
        (
            "Bên thuê được hoàn cọc, trừ trường hợp tự ý hủy.",
            "Bên thuê được hoàn cọc, trừ trường hợp tự ý hủy.",
        ),
        (
            "Bên thuê được hoàn cọc; trừ trường hợp tự ý hủy.",
            "Bên thuê được hoàn cọc; trừ trường hợp tự ý hủy.",
        ),
        (
            "Bên thuê được hoàn cọc. Tuy nhiên, phải báo trước 30 ngày.",
            "Bên thuê được hoàn cọc. Tuy nhiên, phải báo trước 30 ngày.",
        ),
        (
            "Thông tin chung. Bên thuê được hoàn cọc. Thời hạn thuê 12 tháng.",
            "Bên thuê được hoàn cọc.",
        ),
        ("Bên thuê được hoàn cọc. Bên thuê được hoàn cọc.", "Bên thuê được hoàn cọc."),
        (
            "Bên thuê được hoàn cọc; không áp dụng khi tự ý hủy.",
            "Bên thuê được hoàn cọc; không áp dụng khi tự ý hủy.",
        ),
        ("Tiền  cọc\n3.000.000\tđồng.", "Tiền cọc 3.000.000 đồng."),
        ("Tie\u0302\u0300n co\u0323c 3.000.000 đồng.", "Tiền cọc 3.000.000 đồng."),
        ("(1000000 đồng).", "1000000 đồng"),
        ("31000000 đồng; 1000000 đồng", "1000000 đồng"),
        ("Bên thuê được hoàn cọc?", "Bên thuê được hoàn cọc?"),
    ],
)
def test_complete_context_remains_verified_without_rewriting(source, quote):
    result = verify_quote(quote, 1, {1: source})
    assert result.quote_status == "verified" and result.text == quote and result.page == 1


def test_unspecified_page_does_not_cherry_pick_a_safe_occurrence():
    pages = {1: "Nếu báo trước: Bên thuê được hoàn cọc.", 2: "Bên thuê được hoàn cọc."}
    quote = "Bên thuê được hoàn cọc."
    assert verify_quote(quote, None, pages).quote_status == "uncertain"
    assert verify_quote(quote, 2, pages).quote_status == "verified"
    assert verify_quote(quote, 3, pages).quote_status == "uncertain"


def test_uncertain_ocr_occurrence_is_not_hidden_by_another_page():
    quote = "Bên thuê được hoàn cọc."
    pages = {1: quote, 2: quote}
    assert verify_quote(quote, None, pages, (1,)).quote_status == "uncertain"
    assert verify_quote(quote, 1, pages, (1,)).quote_status == "uncertain"
    assert verify_quote(quote, 2, pages, (1,)).quote_status == "verified"


def test_repeated_identical_complete_sentences_have_a_deterministic_page():
    quote = "Bên thuê được hoàn cọc."
    result = verify_quote(quote, None, {3: quote, 1: quote})
    assert result.quote_status == "verified" and result.page == 1


@pytest.mark.parametrize("ending", ["3000000 VND.", "TRẢ ĐỦ."])
def test_all_caps_currency_and_words_do_not_merge_independent_sentences(ending):
    quote = "Bên thuê được hoàn cọc."
    assert verify_quote(quote, 1, {1: f"Giá thuê {ending} {quote}"}).quote_status == "verified"
