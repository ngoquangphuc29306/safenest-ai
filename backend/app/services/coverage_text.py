"""Neutral Vietnamese display text for the Coverage Ledger (owner decision U1, 2026-11-07).

The ledger itself stores codes only; these sentences are for limitations and UI. They describe SCREENING coverage and
always keep it apart from legal verification: no sentence may claim that a clause is safe, lawful or compliant.
``asserts_safety`` is a sentence-level check, not a substring ban, so a disclaimer such as "không có nghĩa là an toàn"
stays allowed.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

from app.schemas.coverage import CoverageOutcome, CoverageReason, PreambleClass

TEXT_COVERAGE_SCOPE = (
    "Phạm vi sàng lọc: báo cáo chỉ xét các điều khoản hệ thống tách được từ văn bản OCR và không bảo đảm OCR đã đọc đủ "
    "toàn bộ hợp đồng. Sàng lọc không phải là xác minh pháp lý."
)
TEXT_COVERAGE_SUMMARY = (
    "Đã tách {total} điều khoản: {risk_accepted} có điểm nên hỏi lại, {risk_rejected} có gợi ý của AI bị loại vì không đạt "
    "kiểm tra tự động, {no_risk_selected} chưa ghi nhận điểm cần chú ý, {not_screened} chưa được sàng lọc."
)
TEXT_OUTCOME: Mapping[CoverageOutcome, str] = {
    "risk_accepted": "Có điểm nên hỏi lại trước khi ký, dựa trên nội dung hợp đồng; chưa xác minh pháp lý.",
    "risk_rejected": ("AI có gợi ý cho điều khoản này nhưng gợi ý bị loại vì không đạt kiểm tra tự động; điều khoản chưa được "
                      "sàng lọc đầy đủ, hãy đọc kỹ nguyên văn."),
    "no_risk_selected": ("AI không ghi nhận điểm cần chú ý theo danh mục hiện có; điều này không có nghĩa là điều khoản "
                         "an toàn hay hợp pháp."),
    "not_screened": "Điều khoản chưa được sàng lọc; hãy đọc kỹ nguyên văn.",
}
TEXT_REASON: Mapping[CoverageReason, str] = {
    "no_reasoner": "Không có bước sàng lọc bằng AI cho điều khoản này.",
    "source_blocked": "Văn bản nguồn của điều khoản không dùng được để sàng lọc.",
    "budget_exhausted": "Đã hết giới hạn sàng lọc của báo cáo trước khi xét điều khoản này.",
    "provider_error": "Dịch vụ AI gặp lỗi khi sàng lọc điều khoản này.",
    "unit_too_long": "Một đoạn của điều khoản quá dài để sàng lọc trọn vẹn.",
    "items_rejected": "Có gợi ý của AI bị loại vì không đạt kiểm tra tự động đối chiếu với hợp đồng.",
    "no_selectable_text": "Điều khoản không có nội dung để sàng lọc, ví dụ chỉ có tiêu đề.",
    "not_recorded": "Không có dữ liệu về trạng thái sàng lọc của điều khoản này.",
    "presentation_excluded": "Một phần nội dung cảnh báo không hiển thị được do giới hạn trình bày.",
}
TEXT_PREAMBLE: Mapping[PreambleClass, str] = {
    "none": "Hợp đồng bắt đầu ngay bằng điều khoản đầu tiên.",
    "title_only": "Phần trước điều khoản đầu tiên là tiêu đề và không được sàng lọc.",
    "party_details": ("Phần trước điều khoản đầu tiên là thông tin các bên; phần này không được sàng lọc và không được sao "
                      "chép vào báo cáo."),
    "substantive": ("Phần trước điều khoản đầu tiên có nội dung về quyền, nghĩa vụ hoặc số tiền nhưng không được sàng lọc; "
                    "hãy đọc kỹ phần này trong hợp đồng gốc."),
    "unclassified": ("Phần trước điều khoản đầu tiên chưa xác định được loại và không được sàng lọc; hãy đọc kỹ phần này "
                     "trong hợp đồng gốc."),
}

_CLAIM = re.compile(r"\ban toàn\b|\bhợp pháp\b|\bđúng (?:pháp )?luật\b|\bkhông vi phạm\b", re.IGNORECASE)
_DISCLAIMER = re.compile(
    r"không có nghĩa|không bảo đảm|không đảm bảo|không khẳng định|chưa xác minh|chưa được|không phải là", re.IGNORECASE)
_SENTENCE = re.compile(r"[.!?;]+")


def asserts_safety(text: str) -> bool:
    """True when some sentence claims safety/lawfulness without a negation or disclaimer cue in that same sentence."""
    for sentence in _SENTENCE.split(unicodedata.normalize("NFC", text)):
        if _CLAIM.search(sentence) and not _DISCLAIMER.search(sentence):
            return True
    return False
