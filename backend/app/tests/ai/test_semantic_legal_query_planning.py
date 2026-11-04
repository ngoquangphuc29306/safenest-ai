"""Offline checks for Gemini semantic planning and Self-Correction compatibility."""

import copy
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.integrations.ai.gemini_semantic_query_planner import (
    GeminiSemanticQueryPlannerProvider,
    SemanticIssueProposal,
    SemanticPlannerRequestError,
    SemanticPlanProposal,
    SemanticQueryProposal,
    SemanticSourceQuote,
    _classify,
    _semantic_request_schema,
)
from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit
from app.schemas.contract_legal_queries import (
    ClauseSourceSegment,
    ContractClause,
    QueryRewriteProposal,
    SelfCorrectionBudget,
    SelfCorrectionGenCheckResult,
    SelfCorrectionGenerationGate,
)
from app.services.contract_legal_retrieval import ContractLegalRetrievalPipeline
from app.services.legal_query_planning import LegalQueryPlanner
from app.services.semantic_legal_query_planning import (
    GeminiSemanticLegalQueryPlanner,
    SelfCorrectionQueryGuard,
    validate_rewrite,
)


def make_clause(text="Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng thuê phòng."):
    return ContractClause(
        clause_id="clause-semantic-v2", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="unclassified", legal_issues=[], review_flags=[],
        source_segments=[ClauseSourceSegment(
            page_number=1, block_index=0, start_offset=0, end_offset=len(text),
            source_text=text, source_sha256="a" * 64,
        )],
    )


def quote(text, source, *, segment=0):
    start = source.index(text)
    return SemanticSourceQuote(segment_index=segment, start_offset=start,
                               end_offset=start + len(text), exact_quote=text)


def valid_proposal(source):
    return SemanticPlanProposal(
        status="ready",
        issues=[SemanticIssueProposal(
            issue_code="termination_notice", evidence=[quote(source, source)],
            actors=[{"value": "Bên thuê", "source": quote("Bên thuê", source)}],
            actions=[{"value": "chấm dứt hợp đồng thuê phòng", "source": quote(
                "chấm dứt hợp đồng thuê phòng", source)}],
            modalities=[{"value": "phải", "source": quote("phải", source)}],
            conditions=[{"value": "nếu chấm dứt hợp đồng thuê phòng", "source": quote(
                "nếu chấm dứt hợp đồng thuê phòng", source)}],
            time_periods=[{"value": "20 ngày", "source": quote("20 ngày", source)}],
        )],
        queries=[SemanticQueryProposal(
            text=("Pháp luật quy định Bên thuê phải báo trước 20 ngày nếu chấm dứt "
                  "hợp đồng thuê phòng như thế nào?"),
            issue_indexes=[0], preserved_qualifiers=["Bên thuê", "20 ngày"],
        )],
    )


def test_semantic_plan_accepts_only_exact_hash_bound_source_and_preserves_identity():
    clause = make_clause()
    planner = GeminiSemanticLegalQueryPlanner(provider=object())
    plan = planner.validate_proposal(clause, valid_proposal(clause.source_text), ocr_run_id=uuid4())
    assert plan.status == "ready"
    assert plan.planner_version == "gemini-semantic-query-planner-v2"
    assert plan.planned_queries[0].covers_issue_ids == [plan.issues[0].issue_id]
    assert plan.planned_queries[0].root_query_id == plan.planned_queries[0].query_id
    assert plan.planned_queries[0].source_spans[0].source_sha256 == "a" * 64
    assert plan.issues[0].time_periods[0].value == "20 ngày"


def test_semantic_plan_rejects_hallucinated_quote_and_identifier():
    clause = make_clause()
    proposal = valid_proposal(clause.source_text).model_copy(update={
        "issues": [valid_proposal(clause.source_text).issues[0].model_copy(update={
            "evidence": [SemanticSourceQuote(segment_index=0, start_offset=0, end_offset=4,
                                               exact_quote="không có")],
        })],
    })
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(clause, proposal)
    assert plan.status == "blocked"
    assert "SEMANTIC_SOURCE_VALIDATION_FAILED" in plan.review_flags
    assert not plan.planned_queries


def test_semantic_plan_drops_query_missing_source_qualifier_and_marks_partial():
    clause = make_clause()
    proposal = valid_proposal(clause.source_text).model_copy(update={
        "queries": [SemanticQueryProposal(text="Pháp luật quy định việc chấm dứt hợp đồng thuê phòng như thế nào?",
                                           issue_indexes=[0])],
    })
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(clause, proposal)
    assert plan.status == "partial"
    assert not plan.planned_queries
    assert plan.uncovered_issue_ids == [plan.issues[0].issue_id]
    assert "SEMANTIC_QUERY_QUALIFIER_DROPPED" in plan.review_flags


def test_semantic_plan_rejects_presupposition_unverified_identifiers_and_uncertainty():
    clause = make_clause()
    proposal = valid_proposal(clause.source_text).model_copy(update={
        "queries": [SemanticQueryProposal(
            text="Theo Điều 12, Bên thuê được phép chấm dứt hợp đồng sau 20 ngày?",
            issue_indexes=[0], preserved_qualifiers=["Bên thuê", "20 ngày"],
        )],
    })
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(clause, proposal)
    assert plan.status == "partial" and not plan.planned_queries
    uncertain = valid_proposal(clause.source_text).model_copy(update={"status": "uncertain"})
    blocked = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(clause, uncertain)
    assert blocked.status == "blocked" and not blocked.planned_queries


def test_missing_source_hash_blocks_semantic_planning():
    clause = make_clause().model_copy(update={"source_segments": [
        make_clause().source_segments[0].model_copy(update={"source_sha256": None}),
    ]})
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).plan_clause(clause)
    assert plan.status == "blocked" and "SOURCE_HASH_MISSING" in plan.review_flags


def test_provider_failure_blocks_plan_without_v1_or_unvalidated_fallback():
    class FailingProvider:
        def propose(self, _clause):
            raise SemanticPlannerRequestError(
                "provider_permission_denied", operation="semantic_query_plan_generation",
                http_status=403, retryable=False, correlation_id="a" * 32,
            )

    plan = GeminiSemanticLegalQueryPlanner(provider=FailingProvider()).plan_clause(make_clause())

    assert plan.status == "blocked"
    assert not plan.planned_queries
    assert plan.review_flags == ["SEMANTIC_PLANNER_PROVIDER_PERMISSION_DENIED"]


def test_provider_uses_bounded_structured_request_and_rejects_over_budget():
    class Models:
        def __init__(self):
            self.generated = 0

        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=50)

        def generate_content(self, **kwargs):
            self.generated += 1
            assert kwargs["config"].response_mime_type == "application/json"
            assert "properties" in kwargs["config"].response_json_schema
            return SimpleNamespace(text=json.dumps({"status": "insufficient_context",
                                                    "issues": [], "queries": [],
                                                    "uncertainty_codes": []}))

    models = Models()
    provider = GeminiSemanticQueryPlannerProvider(
        model="mock-model", api_key="mock-key", client=SimpleNamespace(models=models),
    )
    result = provider.propose(make_clause())
    assert result.status == "insufficient_context" and models.generated == 1


@pytest.mark.parametrize(("model", "expected_temperature"), [
    ("gemini-3.1-flash-lite", 0),
    ("gemini-3.5-flash-lite", None),
])
def test_semantic_request_uses_equivalent_bound_and_omits_deprecated_35_temperature(
    model, expected_temperature,
):
    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=50)

        def generate_content(self, **kwargs):
            config = kwargs["config"]
            assert config.response_mime_type == "application/json"
            expected = SemanticPlanProposal.model_json_schema()
            bound = expected["$defs"]["SemanticSourceQuote"]["properties"]["end_offset"]
            del bound["exclusiveMinimum"]
            bound["minimum"] = 1
            assert config.response_json_schema == expected
            assert config.temperature == expected_temperature
            if expected_temperature is None:
                assert "temperature" not in config.model_dump(exclude_none=True)
            return SimpleNamespace(text=json.dumps({
                "status": "insufficient_context", "issues": [], "queries": [],
                "uncertainty_codes": [],
            }))

    provider = GeminiSemanticQueryPlannerProvider(
        model=model, api_key="mock-key", client=SimpleNamespace(models=Models()),
    )

    assert provider.propose(make_clause()).status == "insufficient_context"


def test_transport_bound_keeps_original_dto_and_all_other_schema_constraints():
    original = SemanticPlanProposal.model_json_schema()
    transport = _semantic_request_schema()
    assert original["$defs"]["SemanticSourceQuote"]["properties"]["end_offset"]["exclusiveMinimum"] == 0
    bound = transport["$defs"]["SemanticSourceQuote"]["properties"]["end_offset"]
    assert bound.pop("minimum") == 1
    bound["exclusiveMinimum"] = 0
    assert transport == original == SemanticPlanProposal.model_json_schema()
    for invalid in (0, -1, 20_001):
        with pytest.raises(ValidationError):
            SemanticSourceQuote(segment_index=0, start_offset=0, end_offset=invalid, exact_quote="a")


ATTRIBUTE_ARRAYS = (
    "actors", "actions", "modalities", "conditions", "exceptions", "amounts",
    "time_periods", "consequences",
)


def test_complexity_probe_changes_only_eight_optional_array_maxima():
    original = SemanticPlanProposal.model_json_schema()
    baseline = _semantic_request_schema()
    expected = copy.deepcopy(baseline)
    issue = expected["$defs"]["SemanticIssueProposal"]
    for name in ATTRIBUTE_ARRAYS:
        assert name not in issue["required"]
        assert issue["properties"][name].pop("maxItems") == 4
    derived = _semantic_request_schema(omit_attribute_max_items=True)
    assert derived == expected
    assert _semantic_request_schema() == baseline
    assert SemanticPlanProposal.model_json_schema() == original


@pytest.mark.parametrize("omit_attribute_max_items", [False, True])
def test_transport_refs_have_no_non_dollar_siblings_and_resolve_locally(omit_attribute_max_items):
    schema = _semantic_request_schema(omit_attribute_max_items=omit_attribute_max_items)
    references = []

    def visit(value):
        if isinstance(value, dict):
            if "$ref" in value:
                assert all(key.startswith("$") for key in value)
                reference = value["$ref"]
                assert reference.startswith("#/$defs/")
                assert reference.rsplit("/", 1)[-1] in schema["$defs"]
                references.append(reference)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)
    assert len(references) == 12


@pytest.mark.parametrize("discrepancy", ["extra_array", "required_array", "changed_limit"])
def test_complexity_probe_stops_when_attribute_array_inventory_changes(monkeypatch, discrepancy):
    schema = SemanticPlanProposal.model_json_schema()
    issue = schema["$defs"]["SemanticIssueProposal"]
    if discrepancy == "extra_array":
        issue["properties"]["unexpected"] = copy.deepcopy(issue["properties"]["actors"])
    elif discrepancy == "required_array":
        issue["required"].append("actors")
    else:
        issue["properties"]["actors"]["maxItems"] = 5
    monkeypatch.setattr(SemanticPlanProposal, "model_json_schema", lambda: copy.deepcopy(schema))
    with pytest.raises(ValueError, match="differ from audited schema"):
        _semantic_request_schema(omit_attribute_max_items=True)


@pytest.mark.parametrize("attribute", ATTRIBUTE_ARRAYS)
def test_complexity_probe_still_rejects_oversized_attributes_using_original_dto(attribute):
    clause = make_clause()
    payload = valid_proposal(clause.source_text).model_dump(mode="json")
    payload["issues"][0][attribute] = [{
        "value": "Bên thuê", "source": quote("Bên thuê", clause.source_text).model_dump(),
    }] * 5
    calls = []

    class Models:
        def count_tokens(self, **_kwargs):
            calls.append("count")
            return SimpleNamespace(total_tokens=50)

        def generate_content(self, **kwargs):
            calls.append("generate")
            assert "maxItems" not in kwargs["config"].response_json_schema["$defs"][
                "SemanticIssueProposal"]["properties"][attribute]
            return SimpleNamespace(text=json.dumps(payload))

    with pytest.raises(ValidationError) as dto_error:
        SemanticPlanProposal.model_validate(payload)
    assert dto_error.value.errors()[0]["loc"] == ("issues", 0, attribute)
    provider = GeminiSemanticQueryPlannerProvider(
        model="gemini-3.5-flash-lite", api_key="mock-key", omit_attribute_max_items=True,
        max_attempts=2, client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(default_limit=ModelRateLimit(100, 100_000)),
    )
    with pytest.raises(SemanticPlannerRequestError) as error:
        provider.propose(clause)
    assert error.value.category == "provider_invalid_response"
    assert not error.value.retryable
    assert calls == ["count", "generate"]


def test_output_truncation_is_not_a_schema_rejection_and_does_not_retry():
    calls = []

    class Models:
        def count_tokens(self, **_kwargs):
            calls.append("count")
            return SimpleNamespace(total_tokens=50)

        def generate_content(self, **_kwargs):
            calls.append("generate")
            return SimpleNamespace(text='{"status":', candidates=[
                SimpleNamespace(finish_reason="MAX_TOKENS"),
            ])

    provider = GeminiSemanticQueryPlannerProvider(
        model="gemini-3.5-flash-lite", api_key="mock-key", omit_attribute_max_items=True,
        max_attempts=2, client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(default_limit=ModelRateLimit(100, 100_000)),
    )
    with pytest.raises(SemanticPlannerRequestError) as error:
        provider.propose(make_clause())
    assert error.value.category == "provider_output_budget_exhausted"
    assert error.value.http_status is None and not error.value.retryable
    assert error.value.operation == "semantic_query_plan_generation"
    assert error.value.correlation_id
    assert calls == ["count", "generate"]


def test_semantic_sdk_retries_are_disabled_so_runtime_owns_request_budget(monkeypatch):
    from google import genai

    captured = {}

    def client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(genai, "Client", client)
    provider = GeminiSemanticQueryPlannerProvider(model="mock-model", api_key="mock-key")
    provider._client()
    assert captured["http_options"].retry_options.attempts == 1
    assert captured["http_options"].timeout == 30_000


@pytest.mark.parametrize("generation_status", [200, 400])
@pytest.mark.parametrize("omit_attribute_max_items", [False, True])
def test_semantic_real_sdk_wire_schema_and_terminal_error_budget(
    generation_status, omit_attribute_max_items,
):
    from google import genai
    from google.genai import types

    operations = []

    def handle(request):
        operation = request.url.path.rsplit(":", 1)[-1]
        operations.append(operation)
        if operation == "countTokens":
            return httpx.Response(200, json={"totalTokens": 50})
        assert operation == "generateContent"
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.path == "/v1beta/models/gemini-3.5-flash-lite:generateContent"
        config = json.loads(request.content)["generationConfig"]
        assert "temperature" not in config
        assert config["responseJsonSchema"] == _semantic_request_schema(
            omit_attribute_max_items=omit_attribute_max_items,
        )
        assert config["maxOutputTokens"] == 384
        assert config["responseMimeType"] == "application/json"
        assert "responseSchema" not in config
        if generation_status == 400:
            return httpx.Response(400, json={"error": {
                "code": 400, "status": "INVALID_ARGUMENT", "message": "private provider detail",
            }})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{
            "text": json.dumps({"status": "insufficient_context", "issues": [], "queries": [],
                                "uncertainty_codes": []}),
        }], "role": "model"}}]})

    with genai.Client(
        api_key="mock-key", vertexai=False,
        http_options=types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com/", api_version="v1beta",
            retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"transport": httpx.MockTransport(handle)},
        ),
    ) as client:
        provider = GeminiSemanticQueryPlannerProvider(
            model="gemini-3.5-flash-lite", api_key="mock-key", client=client,
            max_attempts=2, runtime=GeminiRuntime(default_limit=ModelRateLimit(100, 100_000)),
            omit_attribute_max_items=omit_attribute_max_items,
        )
        if generation_status == 400:
            with pytest.raises(SemanticPlannerRequestError) as error:
                provider.propose(make_clause())
            assert error.value.http_status == 400 and not error.value.retryable
            assert "private provider detail" not in str(error.value)
        else:
            assert provider.propose(make_clause()).status == "insufficient_context"
    assert operations == ["countTokens", "generateContent"]


@pytest.mark.parametrize(("code", "status", "message", "category", "retryable"), [
    (401, "UNAUTHENTICATED", "secret-bearing provider detail", "provider_authentication_failed", False),
    (403, "PERMISSION_DENIED", "permission denied", "provider_permission_denied", False),
    (429, "RESOURCE_EXHAUSTED", "quota exhausted", "provider_quota_exhausted", False),
    (429, "RESOURCE_EXHAUSTED", "too many requests", "provider_rate_limited", True),
    (404, "NOT_FOUND", "not found", "provider_model_or_endpoint_unavailable", False),
    (400, "INVALID_ARGUMENT", "response_json_schema invalid", "provider_invalid_output_schema", False),
    (400, "INVALID_ARGUMENT", "invalid argument", "provider_invalid_request", False),
    (408, "DEADLINE_EXCEEDED", "deadline", "provider_timeout", True),
    (503, "UNAVAILABLE", "unavailable", "provider_unavailable", True),
    (None, None, "unknown", "provider_unknown", False),
])
def test_semantic_provider_classifies_sanitized_sdk_errors(
    code, status, message, category, retryable,
):
    exc = RuntimeError(message)
    exc.code = code
    exc.status = status
    exc.message = message

    failure = _classify(exc)

    assert failure.category == category
    assert failure.retryable is retryable
    assert failure.http_status == code
    assert not hasattr(failure, "message")
    assert not hasattr(failure, "details")


def test_semantic_generation_failure_preserves_safe_telemetry_and_does_not_retry_auth():
    events = []
    calls = []

    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=20)

        def generate_content(self, **_kwargs):
            calls.append("generation")
            exc = RuntimeError("private key-like text must not escape")
            exc.code = 401
            exc.status = "UNAUTHENTICATED"
            exc.message = "private key-like text must not escape"
            raise exc

    runtime = GeminiRuntime(
        event_sink=events.append, default_limit=ModelRateLimit(100, 100_000),
    )
    provider = GeminiSemanticQueryPlannerProvider(
        model="mock-model", api_key="mock-key", max_attempts=2,
        client=SimpleNamespace(models=Models()), runtime=runtime,
    )

    with pytest.raises(SemanticPlannerRequestError) as error:
        provider.propose(make_clause())

    assert error.value.category == "provider_authentication_failed"
    assert error.value.operation == "semantic_query_plan_generation"
    assert error.value.http_status == 401
    assert error.value.retryable is False
    assert error.value.correlation_id
    assert "private key-like" not in str(error.value)
    assert calls == ["generation"]
    assert [event.operation for event in events] == [
        "semantic_query_plan_count_tokens", "semantic_query_plan_generation",
    ]
    assert events[1].error_category == error.value.category
    assert events[1].http_status == 401 and events[1].retryable is False
    assert events[0].correlation_id == events[1].correlation_id == error.value.correlation_id


def test_semantic_generation_retries_only_retryable_errors_with_bounded_attempts():
    events = []
    delays = []
    requests = []

    class Models:
        def __init__(self):
            self.generated = 0

        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=20)

        def generate_content(self, **_kwargs):
            self.generated += 1
            if self.generated == 1:
                exc = RuntimeError("temporarily unavailable")
                exc.code = 503
                exc.status = "UNAVAILABLE"
                exc.message = "temporarily unavailable"
                raise exc
            return SimpleNamespace(text=json.dumps({
                "status": "insufficient_context", "issues": [], "queries": [],
                "uncertainty_codes": [],
            }))

    models = Models()
    runtime = GeminiRuntime(
        event_sink=events.append, sleep=delays.append, random_value=lambda: 0.5,
        default_limit=ModelRateLimit(100, 100_000),
    )
    provider = GeminiSemanticQueryPlannerProvider(
        model="mock-model", api_key="mock-key", max_attempts=2,
        client=SimpleNamespace(models=models), runtime=runtime,
        on_request=requests.append,
    )

    proposal = provider.propose(make_clause())

    assert proposal.status == "insufficient_context"
    assert models.generated == 2
    assert delays == [2.0]
    assert requests == [
        "semantic_query_plan_count_tokens", "semantic_query_plan_generation",
        "semantic_query_plan_generation",
    ]
    generation_events = [event for event in events
                         if event.operation == "semantic_query_plan_generation"]
    assert len(generation_events) == 2
    assert generation_events[0].error_category == "provider_unavailable"
    assert generation_events[0].retryable is True
    assert generation_events[1].outcome == "success"
    assert generation_events[0].correlation_id == generation_events[1].correlation_id


def test_semantic_generation_stops_after_two_unavailable_attempts():
    events = []
    requests = []
    delays = []

    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=20)

        def generate_content(self, **_kwargs):
            exc = RuntimeError("private provider detail")
            exc.code = 503
            exc.status = "UNAVAILABLE"
            exc.message = "private provider detail"
            raise exc

    runtime = GeminiRuntime(
        event_sink=events.append, sleep=delays.append, random_value=lambda: 0.5,
        default_limit=ModelRateLimit(100, 100_000),
    )
    provider = GeminiSemanticQueryPlannerProvider(
        model="mock-model", api_key="mock-key", max_attempts=2,
        client=SimpleNamespace(models=Models()), runtime=runtime,
        on_request=requests.append,
    )

    with pytest.raises(SemanticPlannerRequestError) as error:
        provider.propose(make_clause())

    assert error.value.category == "provider_unavailable"
    assert error.value.http_status == 503
    assert error.value.retryable is True
    assert error.value.operation == "semantic_query_plan_generation"
    assert "private provider detail" not in str(error.value)
    assert len(requests) == len(events) == 3
    assert [event.attempt for event in events] == [1, 1, 2]
    assert delays == [2.0]


@pytest.mark.parametrize("response_text", ["not-json", "{}", "[]"])
def test_semantic_provider_classifies_malformed_generation_response(response_text):
    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=20)

        def generate_content(self, **_kwargs):
            return SimpleNamespace(text=response_text)

    provider = GeminiSemanticQueryPlannerProvider(
        model="mock-model", api_key="mock-key",
        client=SimpleNamespace(models=Models()),
    )

    with pytest.raises(SemanticPlannerRequestError) as error:
        provider.propose(make_clause())

    assert error.value.category == "provider_invalid_response"
    assert error.value.operation == "semantic_query_plan_generation"
    assert error.value.retryable is False
    assert error.value.correlation_id


def test_rewrite_guard_preserves_lineage_scope_qualifiers_and_blocks_loops():
    clause = make_clause()
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(
        clause, valid_proposal(clause.source_text),
    )
    original = plan.planned_queries[0]
    text = ("Pháp luật quy định Bên thuê phải báo trước 20 ngày nếu chấm dứt "
            "hợp đồng thuê phòng trong trường hợp nào?")
    proposal = QueryRewriteProposal(
        query_id="b" * 32, root_query_id=original.query_id, parent_query_id=original.query_id,
        contract_id=plan.contract_id, ocr_run_id=plan.ocr_run_id, clause_id=plan.clause_id,
        issue_ids=original.covers_issue_ids, source_spans=original.source_spans,
        source_identity_sha256=plan.source_identity_sha256, text=text, rewrite_depth=1,
    )
    accepted, reason = validate_rewrite(original=original, proposal=proposal, plan=plan,
                                        history=[original.text], budget=SelfCorrectionBudget())
    assert accepted and reason is None
    repeated = proposal.model_copy(update={"text": original.text})
    accepted, reason = validate_rewrite(original=original, proposal=repeated, plan=plan,
                                        history=[original.text], budget=SelfCorrectionBudget())
    assert not accepted and reason == "REWRITE_LOOP_DETECTED"
    dropped = proposal.model_copy(update={"text": "Pháp luật quy định việc chấm dứt hợp đồng thuê phòng như thế nào?"})
    accepted, reason = validate_rewrite(original=original, proposal=dropped, plan=plan,
                                        history=[], budget=SelfCorrectionBudget())
    assert not accepted and reason in {"REWRITE_SIMILARITY_OUT_OF_RANGE", "REWRITE_QUALIFIER_DROPPED"}


def test_rewrite_lineage_mismatch_is_rejected_even_with_similar_text():
    clause = make_clause()
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(
        clause, valid_proposal(clause.source_text),
    )
    original = plan.planned_queries[0]
    proposal = QueryRewriteProposal(
        query_id="b" * 32, root_query_id="c" * 32, parent_query_id=original.query_id,
        contract_id=plan.contract_id, ocr_run_id=plan.ocr_run_id, clause_id=plan.clause_id,
        issue_ids=original.covers_issue_ids, source_spans=original.source_spans,
        source_identity_sha256=plan.source_identity_sha256,
        text=("Pháp luật quy định Bên thuê phải báo trước 20 ngày nếu chấm dứt "
              "hợp đồng thuê phòng như thế nào?"),
        rewrite_depth=1,
    )
    assert validate_rewrite(original=original, proposal=proposal, plan=plan, history=[],
                            budget=SelfCorrectionBudget()) == (False, "QUERY_LINEAGE_MISMATCH")


def test_self_correction_guard_enforces_contract_retry_budget():
    clause = make_clause()
    plan = GeminiSemanticLegalQueryPlanner(provider=object()).validate_proposal(
        clause, valid_proposal(clause.source_text),
    )
    original = plan.planned_queries[0]
    proposal = QueryRewriteProposal(
        query_id="b" * 32, root_query_id=original.query_id, parent_query_id=original.query_id,
        contract_id=plan.contract_id, ocr_run_id=plan.ocr_run_id, clause_id=plan.clause_id,
        issue_ids=original.covers_issue_ids, source_spans=original.source_spans,
        source_identity_sha256=plan.source_identity_sha256,
        text=("Pháp luật quy định Bên thuê phải báo trước 20 ngày nếu chấm dứt "
              "hợp đồng thuê phòng trong trường hợp nào?"), rewrite_depth=1,
    )
    guard = SelfCorrectionQueryGuard(SelfCorrectionBudget(max_rewrites_per_contract=0))
    assert guard.validate(original, proposal, plan) == (False, "CONTRACT_REWRITE_BUDGET_EXCEEDED")


def test_pipeline_keeps_v1_default_and_requires_explicit_semantic_selection():
    default = ContractLegalRetrievalPipeline(None, object())
    assert isinstance(default.planner, LegalQueryPlanner)
    semantic = object()
    selected = ContractLegalRetrievalPipeline(None, object(), semantic_planner=semantic,
                                              use_semantic_planner=True)
    assert selected.planner is semantic
    with pytest.raises(ValueError, match="semantic planner is required"):
        ContractLegalRetrievalPipeline(None, object(), use_semantic_planner=True)


def test_generation_gate_requires_validated_evidence_without_circular_postchecks():
    assert not SelfCorrectionGenerationGate(validated_evidence_count=0).may_generate
    assert SelfCorrectionGenerationGate(validated_evidence_count=1).may_generate


@pytest.mark.parametrize(("grounded", "citation", "expected"), [
    (True, True, True), (False, True, False), (True, False, False), (False, False, False),
])
def test_post_generation_check_abstains_unless_grounded_and_citations_pass(grounded, citation, expected):
    result = SelfCorrectionGenCheckResult(
        groundedness_check_passed=grounded, citation_check_passed=citation,
    )
    assert result.may_publish is expected
