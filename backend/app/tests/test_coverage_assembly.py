"""T10: parent-side assembly of report v1.1 (validated Coverage Ledger inside the digest-bound report) and v1.0 unchanged."""

from dataclasses import replace
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext, PipelineOutput
from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.provenance import report_digest
from app.schemas.reviews import ContractReviewReport, ContractReviewReportV1_1, OverallRiskLevelEnum
from app.services.review_reports import _generate_validated_report, generate_validated_report
from app.tests.coverage_fixtures import CANARY
from app.tests.test_coverage_generator import generate


def output_of(tmp_path, version="1.1", **model):
    extraction, assessment, _ = generate(tmp_path, version, **model)
    evidence = evidence_from_extraction(extraction, contract_id=extraction.contract_id, evidence_sufficient=False,
                                        assessed_risk=OverallRiskLevelEnum.UNDETERMINED)
    output = PipelineOutput(assessment.candidate, replace(evidence, input_quality=assessment.input_quality),
                            coverage_draft=assessment.coverage_draft)
    return extraction, output


class Fixed:
    def __init__(self, *outputs):
        self.outputs, self.calls = list(outputs), 0

    def analyze(self, context, *, regeneration=False):
        self.calls += 1
        return self.outputs[min(self.calls, len(self.outputs)) - 1]


def context_for(extraction, version):
    return AnalysisContext(uuid4(), extraction.contract_id, "dev-legal-rag-local", b"", "image/png", 60, "w",
                           schema_version=version)


def assemble(output, extraction, version="1.1", attempts=1):
    return generate_validated_report(Fixed(output), context_for(extraction, version), lambda *_: [], candidate_attempts=attempts)


def test_assembly_builds_v1_1_with_backend_assigned_finding_ids(tmp_path):
    extraction, output = output_of(tmp_path)
    report, status = assemble(output, extraction)
    assert type(report) is ContractReviewReportV1_1 and report.schema_version == "1.1" and status == "completed"
    linked = sorted(item.finding_id for item in report.coverage.items if item.finding_id)
    assert linked == sorted(f.finding_id for f in report.findings) and len(linked) == 4
    assert report.coverage.summary.no_risk_selected == 1 and report.coverage.legal_verification == "not_performed"
    assert all(f.legal_references == [] and f.severity.value == "informational" for f in report.findings)


def test_the_validation_digest_covers_the_ledger(tmp_path):
    extraction, output = output_of(tmp_path)
    report, _, _, receipt = _generate_validated_report(Fixed(output), context_for(extraction, "1.1"), lambda *_: [],
                                                       candidate_attempts=1)
    assert receipt.artifact_digest == report_digest(report.model_dump(mode="json"))
    without = {k: v for k, v in report.model_dump(mode="json").items() if k != "coverage"}
    assert receipt.artifact_digest != report_digest({**without, "schema_version": "1.0"})


def hostile(output, **draft_update):
    return replace(output, coverage_draft=output.coverage_draft.model_copy(update=draft_update))


@pytest.mark.parametrize("mutate", ["drop_entry", "span_out_of_bounds", "wrong_scope", "missing", "quality"])
def test_assembly_rejects_hostile_or_inconsistent_drafts(tmp_path, mutate):
    extraction, output = output_of(tmp_path, paraphrase=("deposit",))
    draft = output.coverage_draft
    if mutate == "drop_entry":
        bad = hostile(output, entries=draft.entries[:-1],
                      extraction=draft.extraction.model_copy(update={"clauses_extracted": len(draft.entries) - 1}))
    elif mutate == "span_out_of_bounds":
        entry = draft.entries[0]
        span = entry.segments[0].model_copy(update={"page_end": 10**6, "block_end": 10**6})
        bad = hostile(output, entries=[entry.model_copy(update={"segments": [span]}), *draft.entries[1:]])
    elif mutate == "wrong_scope":
        index = next(i for i, e in enumerate(draft.entries) if e.quote is not None)
        entries = list(draft.entries)
        entries[index] = entries[index].model_copy(update={"quote_scope": "first_segment"})
        bad = hostile(output, entries=entries)
    elif mutate == "missing":
        bad = replace(output, coverage_draft=None)
    else:
        bad = replace(output, evidence=replace(output.evidence, input_quality="acceptable"))
    with pytest.raises(ValueError) as caught:
        assemble(bad, extraction)
    assert str(caught.value) == "Invalid trusted pipeline metadata" and CANARY not in str(caught.value)


def test_v1_0_review_rejects_a_coverage_draft_and_stays_unchanged(tmp_path):
    extraction, output = output_of(tmp_path, "1.0")
    report, _ = assemble(output, extraction, "1.0")
    assert type(report) is ContractReviewReport and report.schema_version == "1.0" and "coverage" not in report.model_dump()
    _, v11 = output_of(tmp_path / "b")
    with pytest.raises(ValueError):
        assemble(replace(output, coverage_draft=v11.coverage_draft), extraction, "1.0")


def test_unsupported_schema_version_is_refused(tmp_path):
    extraction, output = output_of(tmp_path)
    with pytest.raises(ValueError):
        assemble(output, extraction, "2.0")


def test_regeneration_uses_only_the_accepted_attempts_draft(tmp_path):
    extraction, output = output_of(tmp_path)
    broken = replace(output, candidate={"not": "a candidate"}, coverage_draft=output.coverage_draft)
    adapter = Fixed(broken, output)
    report, _ = generate_validated_report(adapter, context_for(extraction, "1.1"), lambda *_: [], candidate_attempts=2)
    assert adapter.calls == 2 and type(report) is ContractReviewReportV1_1
