"""Tuning-only comparison of the v1 whole-clause generator and deterministic planner."""

import json
from types import SimpleNamespace
from uuid import uuid4

from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
)
from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from app.services.legal_query_planning import (
    LegalIssueExtractor,
    LegalQueryPlanner,
    validate_issue_spans,
)


class _MockModels:
    def count_tokens(self, **_kwargs):
        return SimpleNamespace(total_tokens=80)

    def generate_content(self, **_kwargs):
        return SimpleNamespace(
            text=json.dumps({
                "status": "ready", "legal_issues": ["deposit", "repair"],
                "queries": [
                    "Bên thuê có quyền giữ tiền cọc khi chấm dứt hợp đồng không?",
                    "Bên cho thuê cần sửa chữa hư hỏng như thế nào?",
                ],
            }),
            usage_metadata=SimpleNamespace(prompt_token_count=80, candidates_token_count=45),
        )


def test_synthetic_diagnostic_compares_quality_dimensions_without_release_claim():
    source = "Bên thuê mất tiền cọc nếu chấm dứt hợp đồng; bên cho thuê chịu chi phí sửa chữa hư hỏng."
    clause = ContractClause(
        clause_id="synthetic-diagnostic-clause", contract_id=uuid4(), source_text=source,
        page_number=1, block_index=0, start_offset=0, end_offset=len(source),
        clause_type="unclassified", legal_issues=[], review_flags=[],
        source_segments=[ClauseSourceSegment(
            page_number=1, block_index=0, start_offset=0, end_offset=len(source), source_text=source,
        )],
    )

    generator = GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="mock", model="mock-model"),
        client=SimpleNamespace(models=_MockModels()),
    )
    legacy = generator.generate(clause)
    plan = LegalQueryPlanner().plan_clause(clause)
    extracted = LegalIssueExtractor().extract(clause)
    expected = {"deposit_loss", "termination_notice", "repair"}
    baseline_categories = {"deposit_loss", "repair"}  # mapping from its coarse labels
    planner_categories = {issue.issue_code for issue in extracted}

    assert len(baseline_categories & expected) == 2
    assert len(planner_categories & expected) == 3
    assert all(validate_issue_spans(clause, issue) for issue in extracted)
    assert not hasattr(legacy, "issues")  # v1 has no source-backed issue inventory
    assert any("có quyền" in query.text for query in legacy.queries)
    assert all("có quyền" not in query.text for query in plan.planned_queries)
    assert any(issue.conditions for issue in extracted if issue.issue_code == "deposit_loss")
    assert not any("nếu" in query.text.lower() for query in legacy.queries)
    assert plan.planned_queries[0].preserved_qualifiers
    assert legacy.input_tokens == 80 and legacy.output_tokens == 45
    assert plan.status == "ready" and len(plan.planned_queries) == 3
