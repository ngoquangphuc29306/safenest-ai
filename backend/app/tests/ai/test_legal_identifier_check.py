"""The generated-query identifier check: ordinary legal wording passes, real identifiers still fail."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.integrations.ai.gemini_legal_queries import (
    _REFERENCE,
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    QueryGenerationError,
)
from app.integrations.ai.runtime import GeminiRuntime
from app.tests.ai.risk_report_invariants import make_clause

ORDINARY = [
    "pháp luật quy định",
    "Pháp luật quy định thế nào về việc chủ nhà vào phòng thuê khi không báo trước?",
    "luật pháp",
    "Theo quy định của luật pháp, chủ nhà có được vào phòng khi chưa thông báo không?",
    "pháp luật về",
    "Pháp luật về nhà ở có hạn chế việc chủ nhà tự ý vào phòng không?",
    "Theo pháp luật Việt Nam, bên thuê có quyền gì khi bị chấm dứt hợp đồng?",
    "Pháp luật Hiện hành có cho phép giữ cọc không?",
    "Người thuê nên hỏi luật sư trước khi ký không?",
    "Chủ nhà vào phòng thuê cần báo trước bao lâu và trong trường hợp nào?",
    "Điều kiện hoàn trả tiền đặt cọc là gì?",
    "Điểm đến của hợp đồng thuê là gì?",
]
IDENTIFIERS = {
    "Điều 3": "article", "Điều 3 hợp đồng cho phép chủ nhà vào phòng khi nào?": "article",
    "điều 3": "article", "khoản 2": "article", "Khoản 2 Điều 5 quy định gì?": "article",
    "Luật Nhà ở": "law_name_capitalised", "Chủ nhà bị hạn chế theo Luật Nhà ở không?": "law_name_capitalised",
    "luật nhà ở": "law_name_known_subject", "luật dân sự về cọc": "law_name_known_subject",
    "Nghị định 100/2024": "decree", "Thông tư số 05 hướng dẫn gì?": "decree",
    "Bộ luật Dân sự": "code_name", "bộ luật dân sự": "code_name",
    "văn bản 10/2023/QH15": "document_number", "xem điểm a của quy định": "point",
}


@pytest.mark.parametrize("query", ORDINARY)
def test_ordinary_legal_wording_is_not_an_identifier(query):
    assert _REFERENCE.search(query) is None


@pytest.mark.parametrize(("query", "group"), IDENTIFIERS.items())
def test_real_identifiers_are_still_caught_and_labelled(query, group):
    match = _REFERENCE.search(query)
    assert match is not None and match.lastgroup == group


def _generator(queries):
    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=100)

        def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text=json.dumps({"status": "ready", "legal_issues": ["privacy"], "queries": queries},
                                ensure_ascii=False),
                usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=30))

    return GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="offline-placeholder", model="gemini-3.1-flash-lite",
                                 max_attempts=1),
        client=SimpleNamespace(models=Models()), runtime=GeminiRuntime(event_sink=lambda _e: None))


CLAUSE = make_clause("Điều 3. Vào phòng\nBên cho thuê được vào phòng của Bên thuê bất cứ lúc nào.")


def test_generation_with_an_ordinary_legal_phrase_is_accepted():
    generation = _generator(["Pháp luật quy định thế nào về việc chủ nhà vào phòng thuê?"]).generate(CLAUSE)
    assert generation.status == "ready" and len(generation.queries) == 1


@pytest.mark.parametrize("query", ["Điều 3 hợp đồng cho phép vào phòng khi nào?",
                                   "Chủ nhà bị hạn chế theo Luật Nhà ở không?",
                                   "Nghị định 100/2024 quy định gì về vào phòng?"])
def test_generation_with_a_real_identifier_is_still_refused(query):
    with pytest.raises(QueryGenerationError) as error:
        _generator([query]).generate(CLAUSE)
    assert error.value.category == "unverified_legal_identifier"


def test_one_identifier_among_clean_queries_still_refuses_the_whole_generation():
    """Unchanged contract: no partial acceptance; a smarter per-query drop is a separate decision."""
    with pytest.raises(QueryGenerationError):
        _generator(["Chủ nhà vào phòng khi nào?", "Điều 3 nói gì?"]).generate(CLAUSE)
