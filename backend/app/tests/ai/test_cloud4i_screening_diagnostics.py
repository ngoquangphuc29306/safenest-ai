"""Cloud-4I: an invalid screening response stays invalid, and now says WHY in payload-free codes (offline, mocked SDK).

Nothing here loosens a guardrail: every case that failed before still fails with the same category and request count.
"""

from __future__ import annotations

import json

import httpx
import pytest
from google.genai import errors as genai_errors

from app.integrations.ai import telemetry
from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningError, invalid_response_codes
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.services.coverage_preamble import classify_preamble, preamble_line_shapes
from app.tests.ai.test_gemini_risk_selection import GOOD, Models, clause, provider, reference
from app.tests.ai.test_risk_selection_report import review
from app.tests.ai.test_screening_budget import Scripted, many

SENTINEL = "NOIDUNGRIENGTU"
ITEM = GOOD["items"][0]
NOTE = {"reference_index": 0, "exact_quote": "Nội dung tài liệu tham khảo."}


def payload(**changes):
    return json.dumps({"items": [ITEM], "legal_notes": [], **changes}, ensure_ascii=False)


CASES = [
    (None, ["empty_response"]),
    ("   ", ["empty_response"]),
    ('{"items": [', ["json_invalid"]),
    (f"Xin lỗi, {SENTINEL}", ["json_invalid"]),
    (payload(items=[ITEM] * 5), ["items.too_long"]),
    (payload(items=[{**ITEM, "focus_quote": SENTINEL * 20}]), ["items.focus_quote.string_too_long"]),
    (payload(items=[{**ITEM, "related_quotes": [SENTINEL] * 3}]), ["items.related_quotes.too_long"]),
    (payload(items=[{**ITEM, "issue_code": SENTINEL}]), ["items.issue_code.literal_error"]),
    (payload(items=[{k: v for k, v in ITEM.items() if k != "risk_type"}]), ["items.risk_type.missing"]),
    (payload(items=[{**ITEM, SENTINEL: "x"}]), ["items.extra_forbidden"]),
    (payload(legal_notes=[NOTE] * 3), ["legal_notes.too_long"]),
    (payload(legal_notes=[{**NOTE, "exact_quote": SENTINEL * 40}]), ["legal_notes.exact_quote.string_too_long"]),
    (payload(legal_notes=[{**NOTE, "reference_index": 2}]), ["legal_notes.reference_index.less_than_equal"]),
    (json.dumps({"items": [ITEM]}), []),                                  # legal_notes defaults: valid
    (payload(), []),
]


@pytest.mark.parametrize("text,expected", CASES)
def test_codes_name_the_field_and_the_error_type_and_never_the_content(text, expected):
    codes = invalid_response_codes(text, RiskSelectionCandidate)
    assert codes == expected
    assert not any(SENTINEL in code for code in codes)
    assert all(telemetry._IDENTIFIER.match(code) for code in codes)       # each code survives the telemetry sanitiser


def _rows(directory):
    return [json.loads(line) for file in directory.glob("*.jsonl") for line in file.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def telemetry_dir(monkeypatch, tmp_path):
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    yield tmp_path
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)


@pytest.mark.parametrize("raw,code", [
    ("", "empty_response"), ('{"items": [', "json_invalid"),
    (payload(legal_notes=[{**NOTE, "exact_quote": SENTINEL * 40}]), "legal_notes.exact_quote.string_too_long"),
    (payload(items=[ITEM] * 5), "items.too_long"),
])
def test_an_invalid_response_is_still_rejected_and_the_reason_is_recorded(telemetry_dir, raw, code):
    models = Models(raw=raw)
    with telemetry.review_scope("r-1"), pytest.raises(GeminiReasoningError) as caught:
        provider(models).generate_selection(clause(), ["price_change"], [reference()])
    assert caught.value.category == "provider_invalid_response"          # same category as before: never accepted
    assert caught.value.request_count == 2 and [kind for kind, _ in models.seen] == ["count", "generate"]   # no extra request
    rows = [r for r in _rows(telemetry_dir) if r["event"] == "screening_invalid_response"]
    assert [(r["clause_id"], r["operation"], r["reasons"], r["output_tokens"]) for r in rows] == [
        ("c3", "risk_selection_generation", [code], 40)]
    assert SENTINEL not in "".join(file.read_text(encoding="utf-8") for file in telemetry_dir.glob("*.jsonl"))


def test_a_valid_response_records_no_diagnostic(telemetry_dir):
    with telemetry.review_scope("r-1"):
        result = provider(Models()).generate_selection(clause(), ["price_change"], [])
    assert result.candidate.items[0].focus_quote == "điều chỉnh giá thuê"
    assert not [r for r in _rows(telemetry_dir) if r["event"] == "screening_invalid_response"]


def test_max_tokens_is_a_different_error_and_is_not_parsed(telemetry_dir):
    with telemetry.review_scope("r-1"), pytest.raises(GeminiReasoningError) as caught:
        provider(Models(raw='{"items": [', finish="MAX_TOKENS")).generate_selection(clause(), ["price_change"], [])
    assert caught.value.category == "generation_not_complete"            # so provider_invalid_response implies finish_reason STOP
    assert not [r for r in _rows(telemetry_dir) if r["event"] == "screening_invalid_response"]


class Failing(Models):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def generate_content(self, **kwargs):
        self.seen.append(("generate", kwargs))
        raise self.error


@pytest.mark.parametrize("error,category,status", [
    (genai_errors.ServerError(503, {"error": {"message": SENTINEL, "status": "UNAVAILABLE"}}, None), "provider_unavailable", 503),
    (httpx.ReadTimeout("t"), "provider_timeout", None),
])
def test_a_transient_screening_error_is_classified_and_not_retried(error, category, status):
    """Current policy (unchanged in Cloud-4I): one generation attempt. A retry would need its own budget approval."""
    models = Failing(error)
    with pytest.raises(GeminiReasoningError) as caught:
        provider(models).generate_selection(clause(), ["price_change"], [])
    assert (caught.value.category, caught.value.http_status, caught.value.request_count) == (category, status, 2)
    assert [kind for kind, _ in models.seen] == ["count", "generate"]
    assert SENTINEL not in str(caught.value)


@pytest.mark.parametrize("category", ["provider_invalid_response", "provider_unavailable", "provider_timeout"])
def test_a_failed_clause_is_incomplete_in_the_report_and_the_others_are_untouched(category):
    clauses = many(3)
    failed = GeminiReasoningError(category, operation="risk_selection_generation", request_count=2, counted_input_tokens=100)
    report = review(clauses, {}, Scripted(outcomes={"k01": failed}))
    by_id = {item.clause_id: item for item in report.items}
    assert by_id["k01"].screening_status == "incomplete"                 # never reported as complete
    assert by_id["k00"].screening_status == by_id["k02"].screening_status == "complete"


PREAMBLE = "\n".join([
    "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", "HỢP ĐỒNG THUÊ NHÀ TRỌ", "Số: /HĐTNT", "Đà Nẵng, ngày 1 tháng 5 năm 2026",
    "BÊN CHO THUÊ (Bên A):", f"{SENTINEL} là một dòng lạ không thuộc mẫu nào: 12",
])


def test_preamble_shapes_count_recognisers_without_returning_text():
    shapes = preamble_line_shapes(PREAMBLE)
    assert shapes == ["admin:3", "title:2", "unmatched.len80.digit.colon:1"]
    assert SENTINEL not in "".join(shapes) and all(telemetry._IDENTIFIER.match(code) for code in shapes)
    assert classify_preamble(PREAMBLE) == "unclassified"                 # the diagnostic explains the class, it does not change it
    clean = "\n".join(PREAMBLE.splitlines()[:-1])
    assert preamble_line_shapes(clean) == ["admin:3", "title:2"] and classify_preamble(clean) == "party_details"
