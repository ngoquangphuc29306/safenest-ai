"""Gemini risk selection with a mocked SDK (Phase 1, Task 8).

The selection call returns only enums and verbatim quotes. Legacy ``generate()`` keeps its
behaviour; its own tests (test_gemini_legal_reasoning_mvp.py) are the evidence.
"""

import json
from types import SimpleNamespace
from typing import get_args

import pytest

from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningError,
    GeminiReasoningSettings,
    RiskSelectionResult,
    build_selection_prompt,
    risk_selection_transport_schema,
)
from app.integrations.ai.runtime import GeminiRuntime
from app.schemas.contract_risk_selection import RiskTopic, RiskType
from app.schemas.mvp_contract_review import MvpReferenceContext
from app.services.contract_risk_presentation import RISK_CATALOG
from app.tests.ai.risk_report_invariants import make_clause

CLAUSE_TEXT = "Điều 3. Phí. Bên A được điều chỉnh giá thuê mỗi 6 tháng, trừ trường hợp tại Điều 9."
GOOD = {
    "items": [{"issue_code": "price_change", "risk_type": "price_change",
               "focus_quote": "điều chỉnh giá thuê", "related_quotes": []}],
    "legal_notes": [],
}


def clause(text=CLAUSE_TEXT):
    return make_clause(text, clause_id="c3")


class Models:
    """SDK double: records calls and answers with a configurable generation."""

    def __init__(self, payload=GOOD, *, count=200, finish="STOP", raw=None):
        self.payload, self.count, self.finish, self.raw = payload, count, finish, raw
        self.seen = []

    def count_tokens(self, **kwargs):
        self.seen.append(("count", kwargs))
        return SimpleNamespace(total_tokens=self.count)

    def generate_content(self, **kwargs):
        self.seen.append(("generate", kwargs))
        text = self.raw if self.raw is not None else json.dumps(self.payload, ensure_ascii=False)
        return SimpleNamespace(
            text=text, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value=self.finish))],
            usage_metadata=SimpleNamespace(prompt_token_count=self.count, candidates_token_count=40),
        )


def provider(models, **kwargs):
    return GeminiLegalReasoner(
        GeminiReasoningSettings(api_key="offline-placeholder", model="gemini-3.5-flash-lite"),
        client=SimpleNamespace(models=models), runtime=GeminiRuntime(event_sink=lambda _event: None),
        **kwargs,
    )


def reference(text="Nội dung tài liệu tham khảo."):
    from app.schemas.legal_chunker import SourceSpan

    return MvpReferenceContext(
        namespace_id="ns", chunk_id="ch", document_id="doc", source_sha256="b" * 64, scope_id="sc",
        source_span=SourceSpan(block_index=0, start=0, end=len(text)), excerpt=text,
    )


def test_selection_uses_one_count_and_one_generate():
    models, raw = Models(), []
    result = provider(models, on_response=lambda *r: raw.append(r)).generate_selection(
        clause(), ["price_change"], [],
    )
    assert isinstance(result, RiskSelectionResult)
    assert [kind for kind, _ in models.seen] == ["count", "generate"]
    assert result.request_count == 2 and (result.input_tokens, result.output_tokens) == (200, 40)
    assert result.correlation_id
    assert result.candidate.items[0].focus_quote == "điều chỉnh giá thuê"
    config = models.seen[1][1]["config"]
    assert config.response_json_schema == risk_selection_transport_schema()
    assert config.response_mime_type == "application/json"
    assert raw[0][0] == "risk_selection_generation" and raw[0][2] == "STOP"
    assert models.seen[0][1]["contents"] == models.seen[1][1]["contents"]        # same prompt counted and sent


def test_selection_accepts_empty_items():
    result = provider(Models({"items": [], "legal_notes": []})).generate_selection(clause(), ["deposit"], [])
    assert result.candidate.items == [] and result.candidate.legal_notes == []


@pytest.mark.parametrize("raw", [
    '{"items":[],"legal_notes":[],"explanation":"free text"}',                       # extra field
    '{"items":[{"issue_code":"deposit","risk_type":"free_text","focus_quote":"tiền cọc",'
    '"related_quotes":[]}],"legal_notes":[]}',                                       # unknown risk type
    '{"items":[{"issue_code":"other","risk_type":"vague_term","focus_quote":"tiền cọc",'
    '"related_quotes":[]}],"legal_notes":[]}',                                       # topic outside the enum
    '{"items":[{"issue_code":"deposit","risk_type":"vague_term","focus_quote":"tiền cọc",'
    '"related_quotes":[],"reason":"free text"}],"legal_notes":[]}',                  # extra item field
    "{not json",
])
def test_selection_rejects_malformed_or_free_text_output_after_two_requests(raw):
    with pytest.raises(GeminiReasoningError) as error:
        provider(Models(raw=raw)).generate_selection(clause(), ["deposit"], [])
    assert error.value.category == "provider_invalid_response"
    assert error.value.request_count == 2


def test_selection_non_stop_finish_reason_is_not_accepted():
    with pytest.raises(GeminiReasoningError) as error:
        provider(Models(finish="MAX_TOKENS")).generate_selection(clause(), ["deposit"], [])
    assert error.value.category == "generation_not_complete"


def test_selection_over_input_budget_stops_after_the_count_request():
    models = Models(count=5000)
    with pytest.raises(GeminiReasoningError) as error:
        provider(models).generate_selection(clause(), ["deposit"], [])
    assert error.value.category == "input_token_budget" and error.value.request_count == 1
    assert [kind for kind, _ in models.seen] == ["count"]


def test_selection_blocked_clause_makes_no_request():
    blocked = clause().model_copy(update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    models = Models()
    with pytest.raises(GeminiReasoningError) as error:
        provider(models).generate_selection(blocked, ["deposit"], [])
    assert error.value.category == "source_blocked" and models.seen == []


@pytest.mark.parametrize("references", [
    [reference(), reference(), reference()],
    [reference("x" * 2001)],
])
def test_selection_reference_budget_makes_no_request(references):
    models = Models()
    with pytest.raises(GeminiReasoningError) as error:
        provider(models).generate_selection(clause(), ["deposit"], references)
    assert error.value.category == "reasoning_context_budget" and models.seen == []


def test_transport_schema_has_only_enums_and_quotes():
    schema = risk_selection_transport_schema()
    text = json.dumps(schema)
    assert "$defs" not in text and "$ref" not in text
    item = schema["properties"]["items"]["items"]
    assert set(item["properties"]) == {"issue_code", "risk_type", "focus_quote", "related_quotes"}
    assert item["properties"]["issue_code"]["enum"] == list(get_args(RiskTopic))
    assert item["properties"]["risk_type"]["enum"] == list(get_args(RiskType))
    assert set(schema["properties"]) == {"items", "legal_notes"}
    assert set(schema["properties"]["legal_notes"]["items"]["properties"]) == {"reference_index", "exact_quote"}
    for node in (schema, item, schema["properties"]["legal_notes"]["items"]):
        assert node["additionalProperties"] is False


def test_prompt_marks_the_contract_untrusted_and_lists_topics_and_every_risk_type():
    prompt = build_selection_prompt(clause(), ["deposit"], [reference()])
    assert "untrusted" in prompt
    assert all(topic in prompt for topic in get_args(RiskTopic))
    assert all(risk_type in prompt for risk_type in get_args(RiskType))
    assert all(template.label in prompt for template in RISK_CATALOG.values())
    assert "items: []" in prompt or '"items":[]' in prompt
    assert "hints" in prompt and "legality" in prompt
    payload = json.loads(prompt.splitlines()[-1])        # the data payload is the last line
    assert payload["source_segments"] == [{"page": 1, "block": 0, "text": CLAUSE_TEXT}]
    assert payload["suggested_topics"] == ["deposit"]
    assert payload["references"][0]["excerpt"] == "Nội dung tài liệu tham khảo."


def test_prompt_budget_with_the_catalog_leaves_room_for_a_typical_clause():
    """The catalog text is a fixed cost; keep it well under the 2048-token input limit."""
    prompt = build_selection_prompt(clause(), [], [])
    assert (len(prompt.encode("utf-8")) + 3) // 4 < 1200


def test_legacy_generate_keeps_its_own_schema_and_operation_name():
    from app.integrations.ai.gemini_legal_reasoning import reasoning_transport_schema
    from app.tests.ai.test_gemini_legal_reasoning_mvp import candidate, risks

    source = clause("Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc.")
    models, raw = Models(), []
    models.raw = candidate().model_dump_json()
    provider(models, on_response=lambda *r: raw.append(r)).generate(source, risks(source), [])
    assert models.seen[1][1]["config"].response_json_schema == reasoning_transport_schema()
    assert raw[0][0] == "legal_reasoning_generation"
