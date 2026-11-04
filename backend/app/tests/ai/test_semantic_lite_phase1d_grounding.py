"""Synthetic Phase 1D quote and query safety diagnostics; no private fixtures."""

import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.gemini_semantic_query_planner_lite import LiteProposal
from app.schemas.contract_legal_queries import (
    ClauseSourceSegment,
    ContractClause,
    LegalQuery,
    LegalQueryGeneration,
)
from app.services.contract_legal_retrieval import ContractLegalRetrievalPipeline
from app.services.semantic_legal_query_planning_lite import (
    GeminiSemanticLiteLegalQueryPlanner,
    _bind_quote,
)


def clause(text):
    return ContractClause(
        clause_id="synthetic-phase1d", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="unclassified", legal_issues=[], review_flags=[],
        source_segments=[ClauseSourceSegment(
            page_number=1, block_index=0, start_offset=0, end_offset=len(text),
            source_text=text, source_sha256=hashlib.sha256(text.encode()).hexdigest(),
        )],
    )


def plan(source, issues, queries):
    proposal = LiteProposal.model_validate({
        "status": "ready", "issues": issues, "queries": queries,
    })
    return GeminiSemanticLiteLegalQueryPlanner(provider=object()).validate_proposal(source, proposal)


def test_quote_missing_condition_outside_its_span_is_blocked():
    source = clause("Bên thuê mất cọc nếu tự ý trả phòng")
    with pytest.raises(ValueError, match="quote_omits_source_qualifier"):
        _bind_quote(source, "Bên thuê mất cọc")


def test_quote_with_full_condition_period_and_notification_method_binds():
    text = "Bên thuê thông báo qua tin nhắn điện thoại trước 20 ngày nếu trả phòng"
    source = clause(text)
    bound, attributes = _bind_quote(source, text)
    assert (bound.start_offset, bound.end_offset) == (0, len(text))
    assert attributes["time_periods"] and attributes["conditions"]
    assert source.source_segments[0].source_sha256


def test_repeated_quote_cannot_be_bound_uniquely():
    source = clause("Bên thuê mất cọc; Bên thuê mất cọc")
    with pytest.raises(ValueError, match="quote_unmatched_or_ambiguous"):
        _bind_quote(source, "Bên thuê mất cọc")


def test_complete_sentence_quote_must_not_inherit_next_trigger():
    source = clause("Bên thuê thông báo trước 20 ngày. Bên thuê mất cọc nếu vi phạm nội quy")
    _bind_quote(source, "Bên thuê thông báo trước 20 ngày.")


def test_query_missing_notice_period_is_partial():
    text = "Bên thuê phải thông báo trước 20 ngày"
    result = plan(clause(text),
                  [{"issue_code": "termination_notice", "exact_quote": text}],
                  [{"text": "Pháp luật quy định việc thông báo chấm dứt hợp đồng như thế nào?",
                    "issue_indexes": [0]}])
    assert result.status == "partial" and not result.planned_queries
    assert "SEMANTIC_QUERY_QUALIFIER_DROPPED" in result.review_flags


def test_query_missing_phone_message_method_must_be_flagged():
    text = "Bên thuê gửi thông báo qua tin nhắn điện thoại trước 20 ngày"
    result = plan(clause(text),
                  [{"issue_code": "termination_notice", "exact_quote": text}],
                  [{"text": "Bên thuê gửi thông báo trước 20 ngày theo quy định nào?",
                    "issue_indexes": [0]}])
    assert result.status == "partial" and not result.planned_queries


def test_sms_paraphrase_retains_the_source_backed_notification_method():
    text = "Bên thuê gửi thông báo bằng tin nhắn điện thoại trước 20 ngày"
    result = plan(clause(text),
                  [{"issue_code": "termination_notice", "exact_quote": text}],
                  [{"text": "Bên thuê gửi thông báo qua SMS trước 20 ngày theo quy định nào?",
                    "issue_indexes": [0]}])
    assert result.status == "ready" and len(result.planned_queries) == 1
    assert "SMS" in result.planned_queries[0].preserved_qualifiers


def test_phone_call_does_not_substitute_for_a_source_message():
    text = "Bên thuê gửi thông báo bằng tin nhắn điện thoại trước 20 ngày"
    result = plan(clause(text),
                  [{"issue_code": "termination_notice", "exact_quote": text}],
                  [{"text": "Bên thuê gửi thông báo qua điện thoại trước 20 ngày theo quy định nào?",
                    "issue_indexes": [0]}])
    assert result.status == "partial" and not result.planned_queries
    assert "LITE_QUERY_NOTIFICATION_METHOD_DROPPED" in result.review_flags


def test_combined_distinct_deposit_triggers_without_both_conditions_is_partial():
    first = "Bên thuê mất cọc nếu tự ý trả phòng"
    second = "Bên thuê mất cọc khi vi phạm nội quy"
    result = plan(clause(f"{first}; {second}"),
                  [{"issue_code": "deposit_loss", "exact_quote": first},
                   {"issue_code": "deposit_loss", "exact_quote": second}],
                  [{"text": "Pháp luật quy định Bên thuê mất cọc trong các trường hợp nào?",
                    "issue_indexes": [0, 1]}])
    assert result.status == "partial" and not result.planned_queries
    assert len(result.uncovered_issue_ids) == 2


def test_valid_sounding_query_referencing_unbound_issue_is_not_eligible():
    text = "Bên thuê phải thông báo trước 20 ngày"
    result = plan(clause(text),
                  [{"issue_code": "termination_notice", "exact_quote": text},
                   {"issue_code": "deposit_loss", "exact_quote": "mất toàn bộ cọc"}],
                  [{"text": "Bên thuê phải thông báo trước 20 ngày theo quy định nào?",
                    "issue_indexes": [0, 1]}])
    assert result.status == "partial" and not result.planned_queries
    assert "LITE_QUOTE_GROUNDING_FAILED" in result.review_flags
    assert "LITE_QUERY_0_REFERENCES_REJECTED_ISSUE" in result.review_flags


def test_partial_lite_plan_retrieves_only_independently_grounded_query(monkeypatch):
    import app.services.contract_legal_retrieval as pipeline_module

    text = "Bên thuê phải thông báo trước 20 ngày; Bên thuê mất cọc"
    source = clause(text)
    valid_query = "Bên thuê phải thông báo trước 20 ngày theo quy định nào?"
    candidate = LiteProposal.model_validate({
        "status": "ready",
        "issues": [
            {"issue_code": "termination_notice",
             "exact_quote": "Bên thuê phải thông báo trước 20 ngày"},
            {"issue_code": "deposit_loss", "exact_quote": "mất toàn bộ cọc"},
        ],
        "queries": [
            {"text": valid_query, "issue_indexes": [0]},
            {"text": "Bên thuê mất cọc theo quy định nào?", "issue_indexes": [0, 1]},
        ],
    })
    planner = GeminiSemanticLiteLegalQueryPlanner(provider=object())
    actual_plan = planner.validate_proposal(source, candidate)
    assert actual_plan.status == "partial" and len(actual_plan.planned_queries) == 1
    assert actual_plan.planned_queries[0].covers_issue_ids == [actual_plan.issues[0].issue_id]
    assert actual_plan.planned_queries[0].root_query_id == actual_plan.planned_queries[0].query_id
    assert "LITE_ISSUE_1_QUOTE_GROUNDING_FAILED" in actual_plan.review_flags
    assert "LITE_QUERY_1_REFERENCES_REJECTED_ISSUE" in actual_plan.review_flags

    class Retrieval:
        def __init__(self):
            self.calls = []

        def retrieve(self, query):
            self.calls.append(query)
            return []

        def expand(self, candidates):
            assert candidates == []
            return []

    class Planner:
        def plan_contract(self, clauses, *, ocr_run_id=None):
            assert clauses == [source] and ocr_run_id is None
            return [actual_plan]

    monkeypatch.setattr(pipeline_module, "extract_contract_clauses", lambda _extraction: [source])
    retrieval = Retrieval()
    pipeline = ContractLegalRetrievalPipeline(
        generator=None, retrieval=retrieval, semantic_planner=Planner(), use_semantic_planner=True,
    )
    result = pipeline.run(SimpleNamespace(ocr_run_id=None))
    assert retrieval.calls == [valid_query]
    assert result[0].query_plan.status == "partial"
    assert result[0].generation.status == "partial"
    assert "LITE_PARTIAL_ELIGIBLE_QUERIES_ONLY" in result[0].generation.review_flags
    assert len(result[0].query_runs) == 1
    assert result[0].query_runs[0].planned_query.root_query_id == actual_plan.planned_queries[0].query_id
    assert result[0].query_runs[0].validated_evidence == []

    actual_plan = actual_plan.model_copy(update={"source_identity_sha256": "0" * 64})
    stale = pipeline.run(SimpleNamespace(ocr_run_id=None))
    assert retrieval.calls == [valid_query]
    assert stale[0].generation.status == "insufficient_context"
    assert stale[0].query_runs == []

    unsafe = actual_plan.planned_queries[0].model_copy(update={
        "text": "Theo Điều 9, Bên thuê phải thông báo trước 20 ngày như thế nào?",
    })
    actual_plan = result[0].query_plan.model_copy(update={"planned_queries": [unsafe]})
    rejected = pipeline.run(SimpleNamespace(ocr_run_id=None))
    assert retrieval.calls == [valid_query]
    assert rejected[0].query_runs == []


def test_partial_generation_requires_queries_and_explicit_warning():
    base = {"clause_id": "synthetic", "status": "partial",
            "legal_issues": ["deposit_loss"],
            "queries": [LegalQuery(text="Pháp luật quy định tiền cọc như thế nào?")]}
    with pytest.raises(ValidationError):
        LegalQueryGeneration.model_validate(base)
    with pytest.raises(ValidationError):
        LegalQueryGeneration.model_validate({**base, "queries": [],
                                             "review_flags": ["UNRESOLVED_ISSUES"]})
    valid = LegalQueryGeneration.model_validate({**base,
        "review_flags": ["LITE_PARTIAL_ELIGIBLE_QUERIES_ONLY"]})
    assert valid.status == "partial"
