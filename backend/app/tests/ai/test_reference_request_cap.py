"""Task 10D review fix: a clause with optional references may need 3 requests (count, recount
without references, generate), so it may start only when 3 are left; otherwise 2 suffice.

These tests use the real reasoner with a mocked SDK, so they count the requests that would
really be sent, not what the budget believes.
"""

from uuid import uuid4

import pytest

from app.schemas.contract_legal_queries import ContractClause, LegalQueryGeneration
from app.schemas.legal_retrieval import SourceCheckedReferenceContext
from app.services import mvp_contract_review as mvp_module
from app.services.mvp_contract_review import MvpContractReviewService
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.test_gemini_token_preflight import Sdk as _Sdk
from app.tests.ai.test_gemini_token_preflight import reasoner
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval, fake_evidence

TEXT = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
REFERENCE = "Tài liệu tham khảo tổng hợp về tiền đặt cọc."
CONTRACT_ID = uuid4()
PAYLOAD = {"items": [{"issue_code": "deposit", "risk_type": "deposit_terms",
                      "focus_quote": "hoàn trả khi hợp đồng kết thúc", "related_quotes": []}],
           "legal_notes": []}


def Sdk(**kwargs):  # noqa: N802 - same name as the shared double, with a payload that fits TEXT
    return _Sdk(payload=PAYLOAD, **kwargs)


class NoQueries:
    """Query generator that suggests a topic but asks for no retrieval: no references at all."""

    def generate(self, clause):
        return LegalQueryGeneration(clause_id=clause.clause_id, status="uncertain",
                                    legal_issues=["deposit"])


def clause(clause_id):
    return ContractClause(
        clause_id=clause_id, contract_id=CONTRACT_ID, source_text=TEXT,
        page_number=1, block_index=0, start_offset=0, end_offset=len(TEXT),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(TEXT), "source_text": TEXT, "source_sha256": "a" * 64}],
    )


def run(monkeypatch, sdk, *, clauses=("c1",), with_references=True, max_requests=60):
    evidence, expanded = fake_evidence()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context",
                        lambda _item: SourceCheckedReferenceContext(expanded=expanded))
    generator = (Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"])
                 if with_references else NoQueries())
    retrieval = Retrieval(candidates=[evidence.expanded.candidate], contexts=[expanded])
    service = MvpContractReviewService(
        generator, retrieval, reasoner=reasoner(sdk),
        screening_limits=ScreeningLimits(max_requests=max_requests))
    report = service.review_clauses([clause(cid) for cid in clauses], contract_id=CONTRACT_ID,
                                    ocr_run_id=uuid4())
    return report, {item.clause_id: item for item in report.items}


def over_when_referenced(prompt):
    return 3000 if REFERENCE in prompt else 400


def test_a_clause_with_references_does_not_start_with_only_two_requests_left(monkeypatch):
    sdk = Sdk(count=over_when_referenced)
    report, items = run(monkeypatch, sdk, max_requests=2)
    assert sdk.seen == []                                   # not a single SDK call
    item = items["c1"]
    assert item.reference_contexts                          # the references really were available
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["budget_exhausted"]
    assert item.reasoning_status == "deterministic_only" and item.reasoning_request_count == 0
    assert report.screening_coverage.requests_used == 0


def test_a_clause_with_references_starts_with_three_and_uses_exactly_three(monkeypatch):
    sdk = Sdk(count=over_when_referenced)
    report, items = run(monkeypatch, sdk, max_requests=3)
    assert sdk.kinds == ["count", "count", "generate"]      # count, recount without references, generate
    assert items["c1"].screening_status == "complete"
    assert "REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET" in items["c1"].review_flags
    cov = report.screening_coverage
    assert cov.requests_used == 3 == cov.requests_limit     # charged once, not twice
    assert "SCREENING_BUDGET_OVERRUN" not in report.review_flags


def test_references_that_fit_still_need_three_to_start_but_use_only_two(monkeypatch):
    sdk = Sdk(count=400)
    report, items = run(monkeypatch, sdk, max_requests=3)
    assert sdk.kinds == ["count", "generate"]               # the recount was not needed
    assert items["c1"].screening_status == "complete"
    assert "REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET" not in items["c1"].review_flags
    assert report.screening_coverage.requests_used == 2


def test_a_clause_without_references_starts_with_exactly_two(monkeypatch):
    sdk = Sdk(count=400)
    report, items = run(monkeypatch, sdk, with_references=False, max_requests=2)
    assert sdk.kinds == ["count", "generate"]
    assert not items["c1"].reference_contexts
    assert items["c1"].screening_status == "complete" and report.screening_coverage.requests_used == 2


def test_without_references_one_request_left_is_not_enough(monkeypatch):
    sdk = Sdk(count=400)
    _, items = run(monkeypatch, sdk, with_references=False, max_requests=1)
    assert sdk.seen == [] and items["c1"].screening_incomplete_reasons == ["budget_exhausted"]


@pytest.mark.parametrize(("max_requests", "second_starts"), [(4, False), (5, True)])
def test_the_next_clause_with_references_needs_three_left_after_the_first(
        monkeypatch, max_requests, second_starts):
    sdk = Sdk(count=400)                                    # references fit: the first clause uses 2
    report, items = run(monkeypatch, sdk, clauses=("c1", "c2"), max_requests=max_requests)
    calls = len(sdk.seen)
    assert calls == (4 if second_starts else 2)
    assert items["c1"].screening_status == "complete"
    if second_starts:
        assert items["c2"].screening_status == "complete"
        assert report.screening_coverage.requests_used == 4
    else:
        assert items["c2"].screening_incomplete_reasons == ["budget_exhausted"]
        assert items["c2"].reasoning_status == "deterministic_only"
        assert report.screening_coverage.requests_used == 2
        assert report.screening_status == "incomplete"
    assert report.screening_coverage.requests_used <= max_requests


def test_a_failing_recount_is_charged_its_two_requests_and_never_completes(monkeypatch):
    calls = {"n": 0}

    def count(prompt):
        calls["n"] += 1
        if calls["n"] == 2:
            raise TimeoutError()
        return 3000

    sdk = Sdk(count=count)
    report, items = run(monkeypatch, sdk, max_requests=3)
    assert sdk.kinds == ["count", "count"]                  # no generate after the recount failed
    item = items["c1"]
    assert item.screening_incomplete_reasons == ["provider_error"]
    assert item.reasoning_request_count == 2
    cov = report.screening_coverage
    assert (cov.requests_used, cov.input_tokens_used, cov.output_tokens_used) == (2, 0, 0)
    assert "SCREENING_BUDGET_OVERRUN" not in report.review_flags


def test_a_failing_first_count_costs_one_request_and_does_not_recount(monkeypatch):
    sdk = Sdk(count_error=TimeoutError())
    report, items = run(monkeypatch, sdk, max_requests=3)
    assert sdk.kinds == ["count"]
    assert items["c1"].screening_incomplete_reasons == ["provider_error"]
    assert report.screening_coverage.requests_used == 1


def test_still_over_the_limit_after_the_recount_costs_two_requests_and_no_generate(monkeypatch):
    sdk = Sdk(count=3000)
    report, items = run(monkeypatch, sdk, max_requests=3)
    assert sdk.kinds == ["count", "count"]
    assert items["c1"].reasoning_error_code == "input_token_budget"
    assert items["c1"].screening_status == "incomplete"
    assert report.screening_coverage.requests_used == 2


def test_the_queue_stops_calling_once_a_three_request_clause_cannot_start(monkeypatch):
    sdk = Sdk(count=over_when_referenced)
    report, items = run(monkeypatch, sdk, clauses=("c1", "c2", "c3"), max_requests=5)
    # c1 uses 3 (recount); c2 would need 3 more but only 2 are left: c2 and c3 are never called
    assert sdk.kinds == ["count", "count", "generate"]
    assert items["c1"].screening_status == "complete"
    assert [items[c].screening_incomplete_reasons for c in ("c2", "c3")] == [["budget_exhausted"]] * 2
    assert report.screening_coverage.requests_used == 3
