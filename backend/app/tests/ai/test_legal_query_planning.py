"""Synthetic tests for source-grounded issue extraction and query planning."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.contract_legal_queries import (
    ClauseSourceSegment,
    ContractClause,
    LegalIssueSourceSpan,
)
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
)
from app.services.contract_legal_retrieval import ContractLegalRetrievalPipeline
from app.services.legal_query_planning import (
    LegalIssueExtractor,
    LegalQueryPlanner,
    LegalQueryPlanningBudget,
    validate_issue_spans,
)


def make_clause(text: str, *, flags: list[str] | None = None,
                segments: list[ClauseSourceSegment] | None = None) -> ContractClause:
    contract_id = uuid4()
    if segments is None:
        segments = [ClauseSourceSegment(
            page_number=1, block_index=0, start_offset=0, end_offset=len(text), source_text=text,
        )]
    return ContractClause(
        clause_id="synthetic-clause", contract_id=contract_id,
        source_text="\n".join(item.source_text for item in segments),
        page_number=segments[0].page_number, block_index=segments[0].block_index,
        start_offset=segments[0].start_offset, end_offset=segments[0].end_offset,
        clause_type="unclassified", legal_issues=[], review_flags=flags or [],
        source_segments=segments,
    )


def test_extracts_multiple_grounded_issues_and_qualifier_attributes():
    text = (
        "Bên thuê mất tiền cọc nếu chấm dứt hợp đồng; phải báo trước 20 ngày. "
        "Bên cho thuê được khấu trừ chi phí sửa chữa và hoàn trả tiền cọc. "
        "Chủ nhà được tăng giá thuê và phí dịch vụ khi có thông báo."
    )
    clause = make_clause(text)
    issues = LegalIssueExtractor().extract(clause)
    codes = {issue.issue_code for issue in issues}
    assert {"deposit_loss", "deposit_deduction_refund", "termination_notice",
            "repair", "rent_service_adjustment"} <= codes
    assert all(validate_issue_spans(clause, issue) for issue in issues)
    deposit = next(issue for issue in issues if issue.issue_code == "deposit_loss")
    assert deposit.conditions
    termination = next(issue for issue in issues if issue.issue_code == "termination_notice")
    assert "20 ngày" in [attribute.value for attribute in termination.time_periods]
    assert all(text[span.start_offset:span.end_offset] == span.source_text
               for span in deposit.source_spans)


@pytest.mark.parametrize(("text", "expected"), [
    ("Chủ nhà chỉ được vào phòng khi khẩn cấp; không được phá khóa vì vi phạm nội quy.",
     {"room_access", "house_rules"}),
    ("Bên thuê mất tiền cọc nếu chấm dứt sớm; bên cho thuê khấu trừ chi phí và hoàn trả phần còn lại.",
     {"deposit_loss", "deposit_deduction_refund", "termination_notice"}),
    ("Bên thuê phải báo trước 20 ngày khi trả phòng.", {"termination_notice", "tenant_obligation"}),
    ("Chủ nhà được điều chỉnh giá thuê và phí dịch vụ khi có thông báo.",
     {"rent_service_adjustment"}),
    ("Bên cho thuê sửa chữa hư hỏng, trừ trường hợp bên thuê gây thiệt hại phải bồi thường.",
     {"repair", "compensation"}),
])
def test_issue_taxonomy_for_contract_scenarios(text, expected):
    issues = LegalIssueExtractor().extract(make_clause(text))
    assert expected <= {issue.issue_code for issue in issues}


def test_issue_attributes_are_local_to_the_source_sentence():
    clause = make_clause(
        "Bên thuê mất tiền cọc nếu chấm dứt sớm. "
        "Bên cho thuê phải sửa chữa hệ thống điện trừ trường hợp hư hỏng do bên thuê gây ra."
    )
    issues = LegalIssueExtractor().extract(clause)
    deposit = next(issue for issue in issues if issue.issue_code == "deposit_loss")
    repair = next(issue for issue in issues if issue.issue_code == "repair")
    assert all("bên cho thuê" not in attribute.value.lower() for attribute in deposit.actors)
    assert repair.exceptions


def test_multi_page_issue_span_maps_each_page_and_hash():
    first = "Điều 1. Bên thuê phải báo trước 20"
    second = "ngày nếu chấm dứt hợp đồng thuê phòng."
    segments = [
        ClauseSourceSegment(page_number=1, block_index=0, start_offset=4, end_offset=4 + len(first),
                            source_text=first, source_sha256="a" * 64),
        ClauseSourceSegment(page_number=2, block_index=0, start_offset=0, end_offset=len(second),
                            source_text=second, source_sha256="b" * 64),
    ]
    clause = make_clause("", segments=segments)
    issue = next(item for item in LegalIssueExtractor().extract(clause)
                 if item.issue_code == "termination_notice")
    assert {span.page_number for span in issue.source_spans} == {1, 2}
    assert {span.source_sha256 for span in issue.source_spans} == {"a" * 64, "b" * 64}
    assert validate_issue_spans(clause, issue)


@pytest.mark.parametrize("flag", [
    "OCR_UNCERTAIN_SPAN", "CLAUSE_CONTINUATION_UNRESOLVED", "CLAUSE_BOUNDARY_UNCERTAIN",
])
def test_ocr_and_segmentation_blockers_propagate_without_clearing(flag):
    clause = make_clause("Bên thuê mất tiền cọc khi chấm dứt hợp đồng.", flags=[flag])
    plan = LegalQueryPlanner().plan_clause(clause)
    assert plan.status == "blocked"
    assert flag in plan.review_flags
    assert plan.uncovered_issue_ids
    assert not plan.planned_queries


def test_budget_overflow_is_partial_and_lists_every_uncovered_issue():
    clause = make_clause(
        "Bên thuê mất tiền cọc. Bên thuê phải báo trước 20 ngày khi chấm dứt hợp đồng. "
        "Bên cho thuê vào phòng khi khẩn cấp. Bên thuê phải sửa chữa hư hỏng và bồi thường thiệt hại. "
        "Chủ nhà được tăng giá thuê và ban hành nội quy nhà trọ."
    )
    planner = LegalQueryPlanner(LegalQueryPlanningBudget(max_issues_per_clause=2, max_queries_per_clause=1))
    plan = planner.plan_clause(clause)
    assert plan.status == "partial"
    assert plan.uncovered_issue_ids
    assert "ISSUE_BUDGET_EXCEEDED" in plan.review_flags
    assert len(plan.planned_queries) <= 1


def test_contract_query_budget_overflow_is_partial_and_reports_uncovered():
    contract = uuid4()
    clauses = [make_clause("Bên thuê mất tiền cọc."), make_clause("Chủ nhà vào phòng khi khẩn cấp.")]
    clauses = [item.model_copy(update={"contract_id": contract, "clause_id": f"clause-{index}"})
               for index, item in enumerate(clauses)]
    plans = LegalQueryPlanner(LegalQueryPlanningBudget(max_queries_per_contract=1)).plan_contract(clauses)
    assert plans[0].status == "ready"
    assert plans[1].status == "partial"
    assert plans[1].uncovered_issue_ids
    assert "CONTRACT_QUERY_BUDGET_EXCEEDED" in plans[1].review_flags


def test_contract_planning_rejects_mixed_contract_batches():
    clauses = [make_clause("Bên thuê mất tiền cọc."), make_clause("Chủ nhà vào phòng khi khẩn cấp.")]
    with pytest.raises(ValueError, match="cannot mix contract identities"):
        LegalQueryPlanner().plan_contract(clauses)


def test_neutral_templates_have_no_unverified_legal_identifiers_or_presupposition():
    clause = make_clause("Bên thuê phải báo trước 20 ngày để chấm dứt hợp đồng.")
    plan = LegalQueryPlanner().plan_clause(clause)
    assert plan.status == "ready"
    assert all("Điều " not in query.text and "Bộ luật" not in query.text
               for query in plan.planned_queries)
    assert all("được phép" not in query.text and "trái pháp luật" not in query.text
               for query in plan.planned_queries)
    assert all(query.source_spans and query.covers_issue_ids for query in plan.planned_queries)


def test_clause_identifiers_are_not_copied_into_queries_without_approved_mapping():
    clause = make_clause("Điều 4. Bên thuê phải báo trước 20 ngày khi chấm dứt hợp đồng.")
    plan = LegalQueryPlanner().plan_clause(clause)
    assert all("Điều 4" not in query.text for query in plan.planned_queries)
    assert plan.status == "ready"


def test_span_validator_rejects_corrupted_provenance():
    clause = make_clause("Bên thuê mất tiền cọc.")
    issue = LegalIssueExtractor().extract(clause)[0]
    corrupt = issue.model_copy(update={"source_spans": [issue.source_spans[0].model_copy(
        update={"source_text": "không phải OCR"},
    )]})
    assert not validate_issue_spans(clause, corrupt)
    with pytest.raises(ValidationError):
        LegalIssueSourceSpan(page_number=1, block_index=0, start_offset=0, end_offset=2,
                             source_text="wrong", segment_index=0)


def test_distinct_clause_provenance_is_preserved_for_duplicate_templates():
    contract = uuid4()
    clauses = [make_clause("Bên thuê phải báo trước 20 ngày khi chấm dứt hợp đồng."),
               make_clause("Bên thuê phải báo trước 20 ngày khi chấm dứt hợp đồng.")]
    clauses = [item.model_copy(update={"contract_id": contract,
                                       "clause_id": f"synthetic-clause-{i}",
                                       "source_segments": [item.source_segments[0].model_copy(update={
                                           "source_sha256": ("a" if i == 0 else "b") * 64,
                                       })]}) for i, item in enumerate(clauses)]
    plans = LegalQueryPlanner().plan_contract(clauses)
    assert all(plan.status == "ready" for plan in plans)
    assert plans[0].planned_queries[0].clause_id != plans[1].planned_queries[0].clause_id
    assert "CROSS_CLAUSE_DUPLICATE_QUERY_RETAINED" in plans[1].review_flags


def test_partial_plan_never_calls_hybrid_retrieval():
    text = "Bên thuê mất tiền cọc và phải báo trước 20 ngày khi chấm dứt hợp đồng."
    extraction = ContractExtractionResult(
        contract_id=uuid4(), method="ocr", input_quality="acceptable",
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=text)])],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
    )

    class MustNotCall:
        def retrieve(self, _query):
            pytest.fail("partial plans must not reach retrieval")

        def expand(self, _candidates):
            pytest.fail("partial plans must not expand retrieval context")

    class UnusedGenerator:
        def generate(self, _clause):
            pytest.fail("planner path must not call the legacy generator")

    result = ContractLegalRetrievalPipeline(
        UnusedGenerator(), MustNotCall(),
        planner=LegalQueryPlanner(LegalQueryPlanningBudget(max_queries_per_clause=1)),
    ).run(extraction)
    assert result[0].query_plan is not None
    assert result[0].query_plan.status == "partial"
    assert not result[0].query_runs
    assert result[0].generation.status == "insufficient_context"


def test_planner_ready_path_runs_only_bound_neutral_queries():
    text = "Bên thuê mất tiền cọc nếu chấm dứt hợp đồng."
    extraction = ContractExtractionResult(
        contract_id=uuid4(), method="ocr", input_quality="acceptable",
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=text)])],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
    )

    class Retrieval:
        def __init__(self):
            self.queries = []

        def retrieve(self, query):
            self.queries.append(query)
            return []

        def expand(self, candidates):
            return []

    retrieval = Retrieval()
    result = ContractLegalRetrievalPipeline(None, retrieval).run(extraction)[0]
    assert result.query_plan.status == "ready"
    assert result.query_plan.ocr_run_id == extraction.ocr_run_id
    assert result.generation.status == "ready"
    assert retrieval.queries == [query.text for query in result.query_plan.planned_queries]
    assert result.query_runs and not result.query_runs[0].validated_evidence
    assert result.query_runs[0].planned_query.query_id == result.query_plan.planned_queries[0].query_id
    assert result.query_runs[0].planned_query.root_query_id == result.query_plan.planned_queries[0].query_id
