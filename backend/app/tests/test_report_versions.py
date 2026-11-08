"""T8: report schema v1.0 (unchanged) and v1.1 (separate Coverage Ledger), with a reader that accepts both versions."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.reviews import (
    AnyContractReviewReport,
    ContractReviewReport,
    ContractReviewReportV1_1,
    ContractReviewResponse,
    VersionedContractReviewResponse,
)
from app.tests.test_coverage_case_b import review


@pytest.fixture
def case_b(tmp_path):
    report, status, ledger = review(tmp_path)
    v11 = {**report.model_dump(mode="json"), "schema_version": "1.1", "coverage": ledger.model_dump(mode="json")}
    return report, status, v11


def response(report, status):
    now = datetime.now(UTC).isoformat()
    return {"review_id": str(uuid4()), "contract_id": str(uuid4()), "status": status, "error_code": None,
            "created_at": now, "started_at": now, "completed_at": now, "report": report}


def test_v1_0_report_validates_unchanged_and_forbids_coverage(case_b):
    report, _, v11 = case_b
    assert ContractReviewReport.model_validate(report.model_dump(mode="json")) == report
    with pytest.raises(ValidationError):
        ContractReviewReport.model_validate({**report.model_dump(mode="json"), "coverage": v11["coverage"]})


def test_v1_1_requires_coverage_and_rejects_the_1_0_literal(case_b):
    _, _, v11 = case_b
    assert ContractReviewReportV1_1.model_validate(v11).coverage.scope == "extracted_clauses"
    with pytest.raises(ValidationError):
        ContractReviewReportV1_1.model_validate({k: v for k, v in v11.items() if k != "coverage"})
    with pytest.raises(ValidationError):
        ContractReviewReportV1_1.model_validate({**v11, "schema_version": "1.0"})
    with pytest.raises(ValidationError):
        ContractReviewReport.model_validate(v11)


def test_union_selects_class_by_schema_version(case_b):
    report, _, v11 = case_b
    reader = TypeAdapter(AnyContractReviewReport)
    assert type(reader.validate_python(report.model_dump(mode="json"))) is ContractReviewReport
    assert type(reader.validate_python(v11)) is ContractReviewReportV1_1
    with pytest.raises(ValidationError):
        reader.validate_python({**v11, "schema_version": "2.0"})


def test_versioned_response_reads_both_versions_and_the_api_model_stays_v1_0(case_b):
    report, status, v11 = case_b
    assert VersionedContractReviewResponse.model_validate(response(report.model_dump(mode="json"), status)).report == report
    assert type(VersionedContractReviewResponse.model_validate(response(v11, status)).report) is ContractReviewReportV1_1
    ContractReviewResponse.model_validate(response(report.model_dump(mode="json"), status))
    with pytest.raises(ValidationError):  # the API switches to the versioned reader with the OpenAPI update (T13)
        ContractReviewResponse.model_validate(response(v11, status))


def test_v1_1_ledger_links_must_match_findings(case_b):
    _, _, v11 = case_b
    items = v11["coverage"]["items"]
    linked = next(i for i, item in enumerate(items) if item["finding_id"])
    unknown = {**v11, "coverage": {**v11["coverage"], "items": [
        {**item, "finding_id": "finding-99"} if i == linked else item for i, item in enumerate(items)]}}
    with pytest.raises(ValidationError):
        ContractReviewReportV1_1.model_validate(unknown)
    with pytest.raises(ValidationError):  # a finding nobody links to
        ContractReviewReportV1_1.model_validate({**v11, "findings": [*v11["findings"], {**v11["findings"][0], "finding_id": "finding-x"}]})


def test_v1_1_is_a_contract_review_report_for_existing_consumers(case_b):
    _, _, v11 = case_b
    assert isinstance(ContractReviewReportV1_1.model_validate(v11), ContractReviewReport)
