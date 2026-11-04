"""Offline safety checks for compact semantic planning."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.gemini_semantic_query_planner import SemanticIssueProposal
from app.integrations.ai.gemini_semantic_query_planner_lite import (
    GeminiSemanticLiteProvider,
    LiteProposal,
    lite_transport_schema,
)
from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from app.services.semantic_legal_query_planning_lite import (
    GeminiSemanticLiteLegalQueryPlanner,
)


def clause(*segments, review_flags=None):
    source_segments = []
    for page, text in enumerate(segments, 1):
        source_segments.append(ClauseSourceSegment(
            page_number=page, block_index=0, start_offset=10, end_offset=10 + len(text),
            source_text=text, source_sha256=f"{page:x}" * 64,
        ))
    first = source_segments[0]
    return ContractClause(
        clause_id="synthetic-lite", contract_id=uuid4(),
        source_text="\n".join(segments), page_number=1, block_index=0,
        start_offset=first.start_offset, end_offset=first.end_offset,
        clause_type="unclassified", legal_issues=[], review_flags=review_flags or [],
        source_segments=source_segments,
    )


def proposal(quote, query, *, issue_code="termination_notice", status="ready"):
    return LiteProposal.model_validate({
        "status": status, "issues": [{"issue_code": issue_code, "exact_quote": quote}],
        "queries": [{"text": query, "issue_indexes": [0]}],
    })


def planner():
    return GeminiSemanticLiteLegalQueryPlanner(provider=object())


def test_transport_is_shallow_and_taxonomy_matches_original():
    schema = lite_transport_schema()
    encoded = json.dumps(schema, ensure_ascii=False)
    assert "$ref" not in encoded and "$defs" not in encoded
    assert set(schema["properties"]) == {"status", "issues", "queries"}
    assert set(schema["properties"]["issues"]["items"]["properties"]) == {
        "issue_code", "exact_quote",
    }
    assert set(LiteProposal.model_fields["issues"].annotation.__args__[0]
               .model_fields["issue_code"].annotation.__args__) == set(
        SemanticIssueProposal.model_fields["issue_code"].annotation.__args__
    )
    with pytest.raises(ValidationError):
        LiteProposal.model_validate({"status": "ready", "issues": [{
            "issue_code": "invented", "exact_quote": "text",
        }]})


def test_exact_quote_derives_absolute_hash_bound_span_and_query_lineage():
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng thuê phòng"
    source = clause("Mở đầu.", text)
    candidate = proposal(text, "Pháp luật quy định Bên thuê phải báo trước 20 ngày "
                         "nếu chấm dứt hợp đồng thuê phòng như thế nào?")
    plan = planner().validate_proposal(source, candidate, ocr_run_id=uuid4())
    assert plan.status == "ready"
    assert plan.planner_version.endswith("v2-lite")
    assert plan.issues[0].source_spans[0].page_number == 2
    assert plan.issues[0].source_spans[0].start_offset == 10
    assert plan.issues[0].source_spans[0].source_sha256 == "2" * 64
    assert plan.issues[0].time_periods[0].value == "20 ngày"
    assert plan.planned_queries[0].root_query_id == plan.planned_queries[0].query_id
    assert plan.planned_queries[0].covers_issue_ids == [plan.issues[0].issue_id]


@pytest.mark.parametrize("quote", ["không có trong hợp đồng", "Bên thuê", "mất cọc"])
def test_unmatched_ambiguous_and_qualifier_omitting_quotes_block(quote):
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng. Bên thuê mất cọc."
    source = clause(text)
    candidate = proposal(quote, "Pháp luật quy định Bên thuê phải báo trước 20 ngày "
                         "nếu chấm dứt hợp đồng như thế nào?")
    plan = planner().validate_proposal(source, candidate)
    assert plan.status == "blocked"
    assert plan.planned_queries == []
    assert "LITE_QUOTE_GROUNDING_FAILED" in plan.review_flags


def test_query_missing_period_is_partial_and_not_retrievable():
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng"
    plan = planner().validate_proposal(
        clause(text), proposal(text, "Pháp luật quy định việc chấm dứt hợp đồng như thế nào?"),
    )
    assert plan.status == "partial"
    assert not plan.planned_queries
    assert plan.uncovered_issue_ids


def test_condition_exception_and_consequence_stay_bound_to_query():
    text = "Bên thuê mất cọc nếu trả phòng trước 20 ngày, trừ khi chủ nhà đồng ý"
    source = clause(text)
    valid = proposal(text, f"Pháp luật quy định thế nào khi {text}?", issue_code="deposit_loss")
    plan = planner().validate_proposal(source, valid)
    assert plan.status == "ready"
    assert plan.issues[0].conditions and plan.issues[0].exceptions
    assert plan.issues[0].consequences and plan.issues[0].time_periods
    assert any("trừ khi" in value for value in plan.planned_queries[0].preserved_qualifiers)
    dropped = proposal(text, "Pháp luật quy định Bên thuê mất cọc nếu trả phòng trước 20 ngày thế nào?",
                       issue_code="deposit_loss")
    rejected = planner().validate_proposal(source, dropped)
    assert rejected.status == "partial" and not rejected.planned_queries


def test_source_blockers_and_unsupported_identifier_fail_closed():
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng"
    blocked = clause(text, review_flags=["CLAUSE_CONTINUATION_UNRESOLVED"])
    assert planner().plan_clause(blocked).status == "blocked"
    plan = planner().validate_proposal(
        clause(text), proposal(text, "Theo Điều 9, Bên thuê phải báo trước 20 ngày "
                                "nếu chấm dứt hợp đồng như thế nào?"),
    )
    assert plan.status == "partial" and not plan.planned_queries


def test_mock_provider_uses_compact_schema_and_one_generation():
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng"
    candidate = proposal(text, "Pháp luật quy định Bên thuê phải báo trước 20 ngày "
                         "nếu chấm dứt hợp đồng như thế nào?")

    class Models:
        calls = 0

        def count_tokens(self, **kwargs):
            assert kwargs["model"] == "gemini-3.5-flash-lite"
            return SimpleNamespace(total_tokens=100)

        def generate_content(self, **kwargs):
            self.calls += 1
            config = kwargs["config"]
            assert "notification method" in kwargs["contents"]
            assert "distinct deposit-forfeiture triggers" in kwargs["contents"]
            assert config.response_json_schema == lite_transport_schema()
            assert config.response_mime_type == "application/json"
            assert config.temperature is None
            return SimpleNamespace(text=candidate.model_dump_json(), candidates=[])

    models = Models()
    provider = GeminiSemanticLiteProvider(model="gemini-3.5-flash-lite", api_key="mock",
                                          client=SimpleNamespace(models=models))
    plan = GeminiSemanticLiteLegalQueryPlanner(provider=provider).plan_clause(clause(text))
    assert models.calls == 1 and plan.status == "ready"


def test_output_budget_and_invalid_json_are_distinct_provider_failures():
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng"

    class Models:
        def count_tokens(self, **_kwargs):
            return SimpleNamespace(total_tokens=100)

        def generate_content(self, **_kwargs):
            return SimpleNamespace(text="{", candidates=[])

    provider = GeminiSemanticLiteProvider(model="gemini-3.5-flash-lite", api_key="mock",
                                          client=SimpleNamespace(models=Models()))
    plan = GeminiSemanticLiteLegalQueryPlanner(provider=provider).plan_clause(clause(text))
    assert plan.status == "blocked"
    assert "SEMANTIC_PLANNER_PROVIDER_INVALID_RESPONSE" in plan.review_flags
