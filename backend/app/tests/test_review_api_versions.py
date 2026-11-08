"""T13: the HTTP API reads both report versions (GET and list), and the coverage explanation is in v1.1 limitations only."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.core.review_config import ReviewSettings
from app.main import create_app
from app.schemas.reviews import (
    ContractReviewReport,
    ContractReviewReportV1_1,
    VersionedContractReviewResponse,
)
from app.services import coverage_text
from app.services.reviews import ReviewService
from app.tests.test_coverage_assembly import assemble, output_of

DOCS = Path(__file__).resolve().parents[3] / "docs"


def row(report, status, contract_id):
    now = datetime.now(UTC).isoformat()
    return {"review_id": str(uuid4()), "contract_id": str(contract_id), "status": status, "error_code": None,
            "created_at": now, "started_at": now, "completed_at": now, "report": report.model_dump(mode="json")}


@pytest.fixture
def reports(tmp_path):
    extraction, output = output_of(tmp_path, paraphrase=("deposit",))
    v11, s11 = assemble(output, extraction)
    extraction0, output0 = output_of(tmp_path / "v10", "1.0")
    v10, s10 = assemble(output0, extraction0, "1.0")
    return (v10, s10), (v11, s11)


class Repo:
    def __init__(self, rows):
        self.rows = rows

    def get_review(self, actor, review_id):
        return next(r for r in self.rows if UUID(r["review_id"]) == review_id)

    def rpc(self, name, **params):
        assert name == "list_my_contract_reviews"
        return self.rows


def test_get_and_list_validate_both_versions_and_expose_rejected_screening(reports):
    (v10, s10), (v11, s11) = reports
    contract = uuid4()
    rows = [row(v10, s10, contract), row(v11, s11, contract)]
    service = ReviewService(Repo(rows), ReviewSettings())
    first = service.get(uuid4(), UUID(rows[0]["review_id"]))
    second = service.get(uuid4(), UUID(rows[1]["review_id"]))
    assert type(first.report) is ContractReviewReport and type(second.report) is ContractReviewReportV1_1
    rejected = [item for item in second.report.coverage.items if item.outcome == "risk_rejected"]
    assert len(rejected) == 1 and rejected[0].completion == "incomplete" and rejected[0].incomplete_reasons == ["items_rejected"]
    page = service.history(uuid4(), contract, 20, 0)
    assert [type(item.report) for item in page.items] == [ContractReviewReport, ContractReviewReportV1_1]


def test_http_routes_use_the_versioned_reader():
    schema = create_app().openapi()
    get = schema["paths"]["/api/v1/reviews/{review_id}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert get["$ref"].endswith("/VersionedContractReviewResponse")
    page = schema["components"]["schemas"]["ReviewPage"]["properties"]["items"]["items"]
    assert page["$ref"].endswith("/VersionedContractReviewResponse")
    assert "ContractReviewReportV1_1" in schema["components"]["schemas"]


def test_v1_1_limitations_explain_coverage_without_claiming_legal_verification(reports):
    (v10, _), (v11, _) = reports
    lines = v11.overall_assessment.limitations
    assert coverage_text.TEXT_COVERAGE_SCOPE in lines
    summary = coverage_text.TEXT_COVERAGE_SUMMARY.format(total=5, risk_accepted=3, risk_rejected=1, no_risk_selected=1,
                                                         not_screened=0)
    assert summary in lines and not any(coverage_text.asserts_safety(line) for line in lines)
    assert coverage_text.TEXT_COVERAGE_SCOPE not in v10.overall_assessment.limitations


def test_v1_1_schema_artifact_matches_runtime_models():
    from app.schemas.coverage import CoverageLedger
    from app.schemas.reviews import LLMCandidateReport

    artifact = json.loads((DOCS / "ai/schemas/contract_review-1.1.json").read_text(encoding="utf-8"))
    assert artifact == {m.__name__: m.model_json_schema() for m in (
        VersionedContractReviewResponse, ContractReviewReportV1_1, CoverageLedger, LLMCandidateReport)}


def test_v1_1_example_validates_and_is_synthetic():
    text = (DOCS / "api/examples/review-v1.1.synthetic.json").read_text(encoding="utf-8")
    response = VersionedContractReviewResponse.model_validate(json.loads(text))
    assert type(response.report) is ContractReviewReportV1_1
    assert "eyJ" not in text and "supabase.co" not in text and "service_role" not in text
