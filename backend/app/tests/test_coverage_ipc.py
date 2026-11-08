"""T7: typed ``coverage_draft`` across the closed child->parent protocol. The spawn tests need the hardened workspace ACL
environment (see the plan's Global Constraints). No network, no Gemini, no database."""

from uuid import uuid4

import pytest

from app.integrations.ai.adapter import (
    AnalysisContext,
    AnalysisEvidence,
    MockAIAdapter,
    PipelineOutput,
)
from app.integrations.ai.extraction_adapter import require_coverage_for_version
from app.integrations.ai.provenance import ProvenanceError
from app.schemas.coverage import (
    CoverageDraft,
    CoverageDraftEntry,
    CoverageExtraction,
    CoveragePreamble,
    CoverageSpan,
)
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.workers.bounded_ai import BoundedAdapter, classify_child_message, parse_coverage_draft

PAGE = "Điều 1. Đối tượng\nBên A cho Bên B thuê phòng."
DRAFT = CoverageDraft(
    extraction=CoverageExtraction(pages=1, clauses_extracted=1, structure="article_headings", uncertain_spans=0,
                                  numbering_gap_count=0, numbering_gaps=[],
                                  preamble=CoveragePreamble(classification="none", pages=0, end_page_offset=0)),
    entries=[CoverageDraftEntry(clause_id="a" * 64, article_number=1, outcome="not_screened", completion="incomplete",
                                incomplete_reasons=["no_reasoner"], source="clear",
                                segments=[CoverageSpan(page=1, page_start=0, page_end=len(PAGE), block_index=0, block_start=0,
                                                       block_end=len(PAGE))])])


def context(version="1.1"):
    return AnalysisContext(uuid4(), uuid4(), "demo", b"fake", "image/jpeg", 20, schema_version=version)


class CoverageAdapter:
    """Module-level so the spawn bootstrap can pickle it."""

    def analyze(self, context, *, regeneration=False):
        evidence = AnalysisEvidence(InputQualityEnum.DEGRADED, {1: PAGE}, False, OverallRiskLevelEnum.UNDETERMINED)
        return PipelineOutput(MockAIAdapter()._analyze(context).candidate, evidence, coverage_draft=DRAFT)


class HostileDraft:
    def model_dump(self, mode="json"):
        return {**DRAFT.model_dump(mode="json"), "note": "free text from the child"}


class HostileAdapter(CoverageAdapter):
    def analyze(self, context, *, regeneration=False):
        output = super().analyze(context)
        return PipelineOutput(output.candidate, output.evidence, coverage_draft=HostileDraft())


def test_context_and_output_default_to_v1_0_without_coverage():
    assert AnalysisContext(uuid4(), uuid4(), "demo", b"", "image/png", 10).schema_version == "1.0"
    evidence = AnalysisEvidence(InputQualityEnum.DEGRADED, {1: PAGE}, False, OverallRiskLevelEnum.UNDETERMINED)
    assert PipelineOutput({}, evidence).coverage_draft is None


@pytest.mark.parametrize("message", [{"coverage": {}}, {"candidate": {}, "evidence": {}, "coverage": {}, "x": 1},
                                     {"error": "PIPELINE_ERROR", "coverage": {}}, {"candidate": {}, "coverage": {}}])
def test_closed_protocol_accepts_coverage_only_with_candidate_and_evidence(message):
    with pytest.raises(ProvenanceError):
        classify_child_message(message)


def test_closed_protocol_final_shapes():
    assert classify_child_message({"candidate": {}, "evidence": {}, "coverage": {}}) == "final"
    assert classify_child_message({"candidate": {}, "evidence": {}}) == "final"


@pytest.mark.parametrize("raw", [None, [], "x", {**DRAFT.model_dump(mode="json"), "note": "x"},
                                 {**DRAFT.model_dump(mode="json"),
                                  "entries": [DRAFT.entries[0].model_dump(mode="json")] * 21}])
def test_parse_rejects_malformed_or_oversized_drafts(raw):
    with pytest.raises(ValueError):
        parse_coverage_draft(raw)


def test_parse_accepts_a_valid_draft():
    assert parse_coverage_draft(DRAFT.model_dump(mode="json")) == DRAFT


@pytest.mark.parametrize(("version", "draft", "quality", "ok"), [
    ("1.0", None, InputQualityEnum.DEGRADED, True),
    ("1.0", DRAFT, InputQualityEnum.DEGRADED, False),
    ("1.1", DRAFT, InputQualityEnum.DEGRADED, True),
    ("1.1", None, InputQualityEnum.DEGRADED, False),
    ("1.1", None, InputQualityEnum.UNREADABLE, True),   # an unreadable document has no report, hence no ledger
    ("1.1", DRAFT, InputQualityEnum.UNREADABLE, False),
    ("2.0", None, InputQualityEnum.DEGRADED, False),
])
def test_adapter_version_rule(version, draft, quality, ok):
    if ok:
        require_coverage_for_version(version, draft, quality)
    else:
        with pytest.raises(ValueError):
            require_coverage_for_version(version, draft, quality)


def test_spawn_round_trip_carries_the_draft():
    assert BoundedAdapter(CoverageAdapter()).analyze(context()).coverage_draft == DRAFT


def test_hostile_coverage_payload_fails_closed():
    with pytest.raises(ValueError):
        BoundedAdapter(HostileAdapter()).analyze(context())


def test_legacy_final_message_without_coverage_still_parses():
    assert BoundedAdapter(MockAIAdapter()).analyze(context("1.0")).coverage_draft is None
