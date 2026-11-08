"""Task 10A: screening status fields on the public MVP risk DTO."""
from __future__ import annotations

import hashlib
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.mvp_contract_review import (
    MvpContractRiskItem,
    MvpContractRiskReport,
    MvpScreeningCoverage,
)

TEXT = "Bên A được tăng giá thuê bất cứ lúc nào."


def _item_payload(**overrides):
    payload = {
        "clause_id": "c1",
        "source_text": TEXT,
        "source_segments": [{
            "page_number": 1, "block_index": 0, "start_offset": 0, "end_offset": len(TEXT),
            "source_text": TEXT, "source_sha256": hashlib.sha256(TEXT.encode()).hexdigest(),
        }],
        "source_identity_sha256": "a" * 64,
        "issue_explanation": "x",
        "reasoning_status": "deterministic_only",
        "legal_context_explanation": "x",
        "legal_context_status": "no_validated_reference",
        "attention_level": "human_review_needed",
        "attention_basis": "x",
        "retrieval_status": "insufficient_information",
    }
    payload.update(overrides)
    return payload


def _complete(**overrides):
    values = dict(screening_status="complete", screening_incomplete_reasons=[],
                  screening_windows_total=1, screening_windows_completed=1)
    values.update(overrides)
    return _item_payload(**values)


def _coverage(**overrides):
    values = dict(
        total_clauses=1, eligible_clauses=1, complete_clauses=1, incomplete_clauses=0,
        incomplete_by_reason={}, requests_used=2, input_tokens_used=100, output_tokens_used=50,
        requests_limit=60, input_tokens_limit=60_000, output_tokens_limit=30_720,
    )
    values.update(overrides)
    return MvpScreeningCoverage(**values)


def _report(items, **overrides):
    return MvpContractRiskReport(
        contract_id=uuid4(), ocr_run_id=uuid4(), status="needs_review", items=items, **overrides,
    )


def test_old_report_without_screening_fields_parses_as_incomplete():
    item = MvpContractRiskItem.model_validate(_item_payload())
    report = _report([item])
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["not_recorded"]
    assert (item.screening_windows_total, item.screening_windows_completed) == (0, 0)
    assert report.screening_status == "incomplete"
    assert report.screening_coverage is None


def test_request_count_is_not_capped_by_the_dto_but_never_negative():
    # The real limit belongs to ScreeningBudget, which is configurable above 60.
    for count in (0, 60, 61, 500):
        assert MvpContractRiskItem.model_validate(
            _item_payload(reasoning_request_count=count)).reasoning_request_count == count
    with pytest.raises(ValidationError):
        MvpContractRiskItem.model_validate(_item_payload(reasoning_request_count=-1))


def test_complete_item_requires_all_windows_completed():
    assert MvpContractRiskItem.model_validate(_complete()).screening_status == "complete"
    for total, done in [(0, 0), (2, 1), (1, 0)]:
        with pytest.raises(ValidationError):
            MvpContractRiskItem.model_validate(_complete(
                screening_windows_total=total, screening_windows_completed=done))


def test_complete_item_cannot_carry_incomplete_reasons():
    with pytest.raises(ValidationError):
        MvpContractRiskItem.model_validate(_complete(screening_incomplete_reasons=["provider_error"]))


def test_incomplete_item_requires_a_reason():
    with pytest.raises(ValidationError):
        MvpContractRiskItem.model_validate(_item_payload(
            screening_status="incomplete", screening_incomplete_reasons=[]))
    ok = MvpContractRiskItem.model_validate(_item_payload(
        screening_status="incomplete", screening_incomplete_reasons=["budget_exhausted"],
        screening_windows_total=3, screening_windows_completed=1))
    assert ok.screening_incomplete_reasons == ["budget_exhausted"]


def test_windows_completed_never_exceeds_total():
    with pytest.raises(ValidationError):
        MvpContractRiskItem.model_validate(_item_payload(
            screening_incomplete_reasons=["provider_error"],
            screening_windows_total=1, screening_windows_completed=2))


def test_clause_without_selectable_text_has_its_own_incomplete_reason():
    item = MvpContractRiskItem.model_validate(_item_payload(
        screening_incomplete_reasons=["no_selectable_text"]))
    assert item.screening_status == "incomplete"
    assert item.screening_windows_total == 0


def test_unknown_reason_is_rejected():
    with pytest.raises(ValidationError):
        MvpContractRiskItem.model_validate(_item_payload(screening_incomplete_reasons=["made_up"]))


def test_report_complete_requires_items_and_every_item_complete():
    complete = MvpContractRiskItem.model_validate(_complete())
    incomplete = MvpContractRiskItem.model_validate(
        _item_payload(screening_incomplete_reasons=["provider_error"]))
    ok = _report([complete], screening_status="complete", screening_coverage=_coverage())
    assert ok.screening_status == "complete"
    with pytest.raises(ValidationError):
        _report([complete, incomplete], screening_status="complete")
    with pytest.raises(ValidationError):
        _report([], screening_status="complete")


def test_coverage_counts_must_add_up():
    assert _coverage().complete_clauses == 1
    with pytest.raises(ValidationError):
        _coverage(complete_clauses=1, incomplete_clauses=1)  # 2 != total_clauses 1
    with pytest.raises(ValidationError):
        _coverage(requests_used=-1)


def test_coverage_reason_keys_are_closed_vocabulary():
    cov = _coverage(total_clauses=2, complete_clauses=1, incomplete_clauses=1,
                    incomplete_by_reason={"budget_exhausted": 1})
    assert cov.incomplete_by_reason == {"budget_exhausted": 1}
    with pytest.raises(ValidationError):
        _coverage(total_clauses=2, complete_clauses=1, incomplete_clauses=1,
                  incomplete_by_reason={"made_up": 1})



def test_coverage_complete_cannot_exceed_eligible():
    with pytest.raises(ValidationError):
        _coverage(total_clauses=2, eligible_clauses=1, complete_clauses=2, incomplete_clauses=0)


@pytest.mark.parametrize("field,used,limit", [
    ("requests", 61, 60), ("input_tokens", 60_001, 60_000), ("output_tokens", 30_721, 30_720),
])
def test_coverage_usage_never_exceeds_its_limit(field, used, limit):
    with pytest.raises(ValidationError):
        _coverage(**{f"{field}_used": used, f"{field}_limit": limit})
    assert _coverage(**{f"{field}_used": limit, f"{field}_limit": limit})


def _complete_item():
    return MvpContractRiskItem.model_validate(_complete())


def _blocked_item():
    return MvpContractRiskItem.model_validate(
        _item_payload(screening_incomplete_reasons=["source_blocked"]))


def _failed_item():
    return MvpContractRiskItem.model_validate(_item_payload(
        screening_incomplete_reasons=["provider_error", "budget_exhausted"]))


def test_report_with_matching_coverage_is_valid():
    items = [_complete_item(), _blocked_item(), _failed_item()]
    cov = _coverage(total_clauses=3, eligible_clauses=2, complete_clauses=1, incomplete_clauses=2,
                    incomplete_by_reason={"source_blocked": 1, "provider_error": 1,
                                          "budget_exhausted": 1})
    assert _report(items, screening_coverage=cov).screening_status == "incomplete"
    all_ok = _report([_complete_item()], screening_status="complete", screening_coverage=_coverage())
    assert all_ok.screening_status == "complete"


@pytest.mark.parametrize("cov", [
    dict(total_clauses=2, eligible_clauses=2, complete_clauses=1, incomplete_clauses=1),  # item count
    dict(complete_clauses=0, incomplete_clauses=1),  # complete count (the item is complete)
    dict(eligible_clauses=0),  # eligible count
    dict(total_clauses=1, complete_clauses=1, incomplete_clauses=0,
         incomplete_by_reason={"provider_error": 1}),  # reason count
])
def test_report_rejects_coverage_that_disagrees_with_items(cov):
    with pytest.raises(ValidationError):
        _report([_complete_item()], screening_status="complete", screening_coverage=_coverage(**cov))


def test_report_status_must_follow_coverage():
    with pytest.raises(ValidationError):  # all complete but status left at the default
        _report([_complete_item()], screening_coverage=_coverage())
    cov = _coverage(total_clauses=1, eligible_clauses=0, complete_clauses=0, incomplete_clauses=1,
                    incomplete_by_reason={"source_blocked": 1})
    with pytest.raises(ValidationError):  # incomplete coverage, status claims complete
        _report([_blocked_item()], screening_status="complete", screening_coverage=cov)


def test_complete_report_without_coverage_is_rejected():
    with pytest.raises(ValidationError):
        _report([_complete_item()], screening_status="complete")


def test_old_report_without_coverage_stays_incomplete_even_if_items_are_complete():
    report = _report([_complete_item()])
    assert report.screening_status == "incomplete"
    assert report.screening_coverage is None
