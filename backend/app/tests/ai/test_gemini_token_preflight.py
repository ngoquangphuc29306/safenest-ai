"""Task 10D: count_tokens is the authoritative input gate; admit sits between count and generate.

Mocked SDK only. Every test pins which SDK calls happened, in order, and what the error and the
result carry for the service's accounting.
"""

import json
from types import SimpleNamespace

import pytest

from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningError,
    GeminiReasoningSettings,
    build_selection_prompt,
)
from app.integrations.ai.runtime import GeminiRuntime
from app.services.contract_risk_presentation import SelectionWindow, title_end
from app.tests.ai.risk_report_invariants import make_clause
from app.tests.ai.test_gemini_risk_selection import CLAUSE_TEXT, GOOD, clause, reference


class Sdk:
    """SDK double. ``count`` may be a number or a function of the prompt text."""

    def __init__(self, *, count=200, payload=GOOD, finish="STOP", raw=None, count_error=None,
                 generate_error=None, prompt_tokens=None, output_tokens=40):
        self.count, self.payload, self.finish, self.raw = count, payload, finish, raw
        self.count_error, self.generate_error = count_error, generate_error
        self.prompt_tokens, self.output_tokens = prompt_tokens, output_tokens
        self.seen = []

    @property
    def kinds(self):
        return [kind for kind, _ in self.seen]

    def count_tokens(self, **kwargs):
        self.seen.append(("count", kwargs))
        if self.count_error:
            raise self.count_error
        total = self.count(kwargs["contents"]) if callable(self.count) else self.count
        return SimpleNamespace(total_tokens=total)

    def generate_content(self, **kwargs):
        self.seen.append(("generate", kwargs))
        if self.generate_error:
            raise self.generate_error
        text = self.raw if self.raw is not None else json.dumps(self.payload, ensure_ascii=False)
        counted = self.prompt_tokens if self.prompt_tokens is not None else 200
        return SimpleNamespace(
            text=text, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value=self.finish))],
            usage_metadata=SimpleNamespace(prompt_token_count=counted,
                                           candidates_token_count=self.output_tokens),
        )


def reasoner(sdk, *, runtime=None, **settings):
    return GeminiLegalReasoner(
        GeminiReasoningSettings(api_key="offline-placeholder", model="gemini-3.5-flash-lite", **settings),
        client=SimpleNamespace(models=sdk), runtime=runtime or GeminiRuntime(event_sink=lambda _e: None),
    )


def select(sdk, *, references=(), **kwargs):
    return reasoner(sdk).generate_selection(clause(), ["price_change"], list(references), **kwargs)


# ---- admit sits between count and generate ----------------------------------------------------

def test_admit_runs_after_count_and_before_generate_with_the_counted_tokens():
    sdk, admitted = Sdk(count=321), []

    def admit(counted):
        sdk.seen.append(("admit", counted))
        admitted.append(counted)
        return True

    result = select(sdk, admit=admit)
    assert sdk.kinds == ["count", "admit", "generate"]
    assert admitted == [321] and result.input_tokens == 321 and result.request_count == 2


def test_admit_rejection_never_generates_and_reports_what_was_spent():
    sdk = Sdk(count=321)
    with pytest.raises(GeminiReasoningError) as error:
        select(sdk, admit=lambda _counted: False)
    assert sdk.kinds == ["count"]
    assert error.value.category == "screening_budget_exhausted"
    assert (error.value.request_count, error.value.counted_input_tokens) == (1, 321)
    assert error.value.operation == "risk_selection_count_tokens"


def test_a_failing_admit_fails_closed_without_generating():
    sdk = Sdk()

    def broken(_counted):
        raise RuntimeError("bug")

    with pytest.raises(GeminiReasoningError) as error:
        select(sdk, admit=broken)
    assert sdk.kinds == ["count"] and error.value.category == "screening_admit_failed"
    assert (error.value.request_count, error.value.counted_input_tokens) == (1, 200)


def test_admit_is_optional_and_the_default_call_is_unchanged():
    sdk = Sdk()
    result = select(sdk)
    assert sdk.kinds == ["count", "generate"] and result.references_dropped is False


def test_admit_is_not_asked_when_the_count_is_over_the_input_limit():
    sdk, asked = Sdk(count=5000), []
    with pytest.raises(GeminiReasoningError) as error:
        select(sdk, admit=lambda counted: asked.append(counted) or True)
    assert asked == [] and sdk.kinds == ["count"]
    assert error.value.category == "input_token_budget"
    assert (error.value.request_count, error.value.counted_input_tokens) == (1, 5000)


def test_the_smaller_of_the_service_limit_and_the_reasoner_limit_applies():
    sdk = Sdk(count=500)
    with pytest.raises(GeminiReasoningError) as error:
        select(sdk, input_limit=400)                       # the reasoner itself would allow 2048
    assert error.value.category == "input_token_budget" and error.value.counted_input_tokens == 500
    assert select(Sdk(count=500), input_limit=4000).input_tokens == 500   # capped by the reasoner's 2048


# ---- errors carry request_count and counted_input_tokens in every branch ----------------------

def test_count_failure_has_no_counted_tokens_and_one_request():
    with pytest.raises(GeminiReasoningError) as error:
        select(Sdk(count_error=TimeoutError()))
    assert error.value.category == "provider_timeout"
    assert (error.value.request_count, error.value.counted_input_tokens) == (1, None)
    assert error.value.operation == "risk_selection_count_tokens"


def test_generate_timeout_keeps_the_counted_tokens():
    sdk = Sdk(count=222, generate_error=TimeoutError())
    with pytest.raises(GeminiReasoningError) as error:
        select(sdk)
    assert error.value.category == "provider_timeout"
    assert (error.value.request_count, error.value.counted_input_tokens) == (2, 222)
    assert error.value.operation == "risk_selection_generation"


def test_incomplete_generation_keeps_the_counted_tokens():
    with pytest.raises(GeminiReasoningError) as error:
        select(Sdk(count=222, finish="MAX_TOKENS"))
    assert error.value.category == "generation_not_complete"
    assert (error.value.request_count, error.value.counted_input_tokens) == (2, 222)


def test_malformed_response_keeps_the_counted_tokens():
    with pytest.raises(GeminiReasoningError) as error:
        select(Sdk(count=222, raw="{not json"))
    assert error.value.category == "provider_invalid_response"
    assert (error.value.request_count, error.value.counted_input_tokens) == (2, 222)
    assert error.value.operation == "risk_selection_generation"


def test_invalid_token_count_has_no_counted_tokens():
    for bad in (-1, None, True, 1.5):
        with pytest.raises(GeminiReasoningError) as error:
            select(Sdk(count=bad))
        assert error.value.category == "token_count_invalid"
        assert (error.value.request_count, error.value.counted_input_tokens) == (1, None)


def test_preflight_errors_make_no_request_and_have_no_counted_tokens():
    blocked = clause().model_copy(update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    sdk = Sdk()
    with pytest.raises(GeminiReasoningError) as error:
        reasoner(sdk).generate_selection(blocked, [], [])
    assert (error.value.operation, error.value.request_count, error.value.counted_input_tokens) == (
        "preflight", 0, None)
    assert sdk.seen == []


def test_the_result_reports_the_observed_prompt_tokens_of_the_generate_call():
    result = select(Sdk(count=200, prompt_tokens=230))
    assert (result.input_tokens, result.observed_input_tokens, result.output_tokens) == (200, 230, 40)
    assert select(Sdk(count=200, prompt_tokens=200)).observed_input_tokens == 200


def test_a_success_that_made_fewer_than_two_requests_is_not_trusted():
    class Silent:
        """A runtime that runs the call but never reports the attempt."""

        def request(self, call, **_kwargs):
            return call()

    with pytest.raises(GeminiReasoningError) as error:
        reasoner(Sdk(), runtime=Silent()).generate_selection(clause(), [], [])
    assert error.value.category == "usage_inconsistent"
    assert error.value.request_count == 0 and error.value.counted_input_tokens == 200


# ---- optional legal references --------------------------------------------------------------

REF_TEXT = "Nội dung tài liệu tham khảo rất dài."


def count_with_reference(prompt):
    return 3000 if REF_TEXT in prompt else 400


def test_references_are_dropped_and_the_prompt_is_counted_again():
    sdk = Sdk(count=count_with_reference)
    result = select(sdk, references=[reference(REF_TEXT)])
    assert sdk.kinds == ["count", "count", "generate"]
    assert result.references_dropped is True
    assert (result.request_count, result.input_tokens) == (3, 400)
    sent = json.loads(sdk.seen[2][1]["contents"].splitlines()[-1])
    assert sent["references"] == [] and REF_TEXT not in sdk.seen[2][1]["contents"]
    assert sdk.seen[1][1]["contents"] == sdk.seen[2][1]["contents"]     # the recount is what is sent


def test_admit_sees_the_recounted_tokens_only():
    sdk, admitted = Sdk(count=count_with_reference), []
    select(sdk, references=[reference(REF_TEXT)], admit=lambda c: admitted.append(c) or True)
    assert admitted == [400]


def test_references_that_fit_are_kept_and_not_recounted():
    sdk = Sdk(count=300)
    result = select(sdk, references=[reference(REF_TEXT)])
    assert sdk.kinds == ["count", "generate"] and result.references_dropped is False
    assert REF_TEXT in sdk.seen[1][1]["contents"]


def test_still_over_the_limit_without_references_stops_after_the_recount():
    sdk = Sdk(count=3000)
    with pytest.raises(GeminiReasoningError) as error:
        select(sdk, references=[reference(REF_TEXT)])
    assert sdk.kinds == ["count", "count"]
    assert error.value.category == "input_token_budget"
    assert (error.value.request_count, error.value.counted_input_tokens) == (2, 3000)


def test_without_references_there_is_nothing_to_drop_and_no_recount():
    sdk = Sdk(count=3000)
    with pytest.raises(GeminiReasoningError):
        select(sdk)
    assert sdk.kinds == ["count"]


def test_dropped_references_leave_contract_only_screening_intact():
    result = select(Sdk(count=count_with_reference), references=[reference(REF_TEXT)])
    assert result.candidate.items[0].focus_quote == "điều chỉnh giá thuê"


# ---- the window: heading is read-only context, the selectable body is what may be quoted ------

def test_prompt_marks_the_heading_as_read_only_context():
    prompt = build_selection_prompt(clause(), [], [])
    payload = json.loads(prompt.splitlines()[-1])
    assert payload["read_only_heading"] == CLAUSE_TEXT[:title_end(CLAUSE_TEXT)] == "Điều 3. Phí."
    assert "read_only_heading" in prompt.split("{")[0]          # the instruction names it
    assert payload["source_segments"] == [{"page": 1, "block": 0, "text": CLAUSE_TEXT}]


def test_prompt_has_no_heading_field_when_the_clause_has_no_title():
    prompt = build_selection_prompt(make_clause("Bên A được vào phòng."), [], [])
    assert "read_only_heading" not in json.loads(prompt.splitlines()[-1])


def test_window_limits_the_prompt_to_the_segments_it_covers():
    c = make_clause("Điều 5. Phòng ở. Đoạn một.", "Đoạn hai.", "Đoạn ba.")
    start = c.source_text.index("Đoạn hai.")
    window = SelectionWindow(start, start + len("Đoạn hai."))
    payload = json.loads(build_selection_prompt(c, [], [], window=window).splitlines()[-1])
    assert [s["text"] for s in payload["source_segments"]] == ["Đoạn hai."]
    assert payload["read_only_heading"] == "Điều 5. Phòng ở."


def test_window_is_validated():
    with pytest.raises(ValueError):
        SelectionWindow(5, 3)
    with pytest.raises(ValueError):
        SelectionWindow(-1, 4)
    assert SelectionWindow(4, 4).end == 4          # empty = nothing selectable
