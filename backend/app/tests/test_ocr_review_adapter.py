"""Merged OCR compatibility, private intermediate cache and fenced worker boundary; no remote AI."""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext, MockAIAdapter
from app.integrations.ai.extraction_adapter import CandidateAssessment, ExtractionReviewAdapter
from app.integrations.ai.gemini_ocr import OcrProviderError
from app.schemas.extractions import ContractExtractionResult
from app.schemas.reviews import OverallRiskLevelEnum
from app.services.extractions import ContractExtractionService, DocumentExtractionError
from app.services.review_reports import generate_validated_report
from app.workers.bounded_ai import BoundedAdapter, TransientAIError


def result(contract_id):
    return ContractExtractionResult.model_validate(
        {
            "contract_id": str(contract_id),
            "method": "ocr",
            "input_quality": "degraded",
            "pages": [
                {
                    "page_number": 1,
                    "blocks": [{"text": "[DEMO] private OCR text", "uncertainty_spans": []}],
                }
            ],
            "metadata": {
                "provider": "gemini",
                "model": "fake-model",
                "attempts": 1,
                "latency_ms": 1,
            },
        }
    )


class CountingExtractor:
    def extract(self, contract_id, path, content_type):
        marker = path.parent / "extraction-count"
        count = int(marker.read_text()) + 1 if marker.exists() else 1
        marker.write_text(str(count))
        return result(contract_id)


class RegeneratingCandidate:
    def __call__(self, extraction, context, *, regeneration):
        assert (Path(context.work_dir) / "extraction-count").read_text() == "1"
        candidate = MockAIAdapter().analyze(context).candidate
        if not regeneration:
            candidate["invalid-private-field"] = "private-provider-error"
        return CandidateAssessment(candidate, False, OverallRiskLevelEnum.UNDETERMINED)


def make_context(directory=None):
    return AnalysisContext(
        uuid4(),
        uuid4(),
        "demo",
        b"synthetic",
        "image/png",
        5,
        str(directory) if directory else None,
    )


def test_bounded_regeneration_reuses_ocr_and_cleans_private_cache(tmp_path):
    context = make_context()
    adapter = BoundedAdapter(
        ExtractionReviewAdapter(CountingExtractor, RegeneratingCandidate()), workspace_root=tmp_path
    )
    with adapter.session(context) as active:
        report, status = generate_validated_report(active, context, lambda *_: [])
    assert status == "needs_attention" and "MOCK AI" in report.overall_assessment.limitations[0]
    assert list(tmp_path.iterdir()) == [tmp_path / ".recovery.lock"]


@pytest.mark.parametrize("change", ["contract", "review", "source", "mime"])
def test_cached_ocr_cannot_be_reused_for_other_identity(tmp_path, change):
    context = make_context(tmp_path)
    adapter = ExtractionReviewAdapter(CountingExtractor, RegeneratingCandidate())
    adapter.analyze(context)
    changed = replace(
        context,
        **{
            "contract": {"contract_id": uuid4()},
            "review": {"review_id": uuid4()},
            "source": {"source_bytes": b"different"},
            "mime": {"content_type": "application/pdf"},
        }[change],
    )
    with pytest.raises(ValueError, match="identity mismatch"):
        adapter.analyze(changed, regeneration=True)
    assert (tmp_path / "extraction-count").read_text() == "1"


def test_partial_cache_from_crash_is_not_used_and_final_cache_is_not_overwritten(tmp_path):
    context = make_context(tmp_path)
    partial = tmp_path / "ocr-cache-orphan.tmp"
    partial.write_text('{"unfinished":')
    adapter = ExtractionReviewAdapter(CountingExtractor, RegeneratingCandidate())
    adapter.analyze(context)
    complete = (tmp_path / "ocr-result.json").read_bytes()
    adapter.analyze(context, regeneration=True)
    assert (tmp_path / "ocr-result.json").read_bytes() == complete
    assert (tmp_path / "extraction-count").read_text() == "1"


def test_corrupt_committed_cache_fails_closed(tmp_path):
    (tmp_path / "ocr-result.json").write_text("invalid-json")
    with pytest.raises(ValueError):
        ExtractionReviewAdapter(CountingExtractor, RegeneratingCandidate()).analyze(
            make_context(tmp_path)
        )
    assert not (tmp_path / "extraction-count").exists()


def test_failure_before_atomic_cache_commit_retries_extraction_safely(tmp_path, monkeypatch):
    from app.integrations.ai import extraction_adapter

    original = extraction_adapter.os.replace
    monkeypatch.setattr(
        extraction_adapter.os,
        "replace",
        lambda *args: (_ for _ in ()).throw(OSError("simulated crash")),
    )
    adapter = ExtractionReviewAdapter(CountingExtractor, RegeneratingCandidate())
    context = make_context(tmp_path)
    with pytest.raises(OSError):
        adapter.analyze(context)
    assert not (tmp_path / "ocr-result.json").exists()
    assert not list(tmp_path.glob("ocr-cache-*.tmp"))
    monkeypatch.setattr(extraction_adapter.os, "replace", original)

    # Retry may repeat OCR after a crash, but never publishes a partial cache or durable artifact.
    def valid(extracted, context, *, regeneration):
        return CandidateAssessment(
            MockAIAdapter().analyze(context).candidate, False, OverallRiskLevelEnum.UNDETERMINED
        )

    ExtractionReviewAdapter(CountingExtractor, valid).analyze(context)
    assert (tmp_path / "extraction-count").read_text() == "2"


@pytest.mark.parametrize("retryable", [True, False])
def test_provider_retry_classification_preserves_safe_worker_contract(tmp_path, retryable, caplog):
    class FailedExtractor:
        def extract(self, *args):
            raise OcrProviderError("private-provider-error", retryable=retryable)

    with pytest.raises(TransientAIError if retryable else ValueError) as error:
        ExtractionReviewAdapter(FailedExtractor, RegeneratingCandidate()).analyze(
            make_context(tmp_path)
        )
    assert "private-provider-error" not in str(error.value) + caplog.text
    assert not (tmp_path / "ocr-result.json").exists()
    assert not list(tmp_path.glob("ocr-source-*"))


def test_unreadable_document_does_not_generate_fake_analysis(tmp_path):
    class Unreadable:
        def extract(self, *args):
            raise DocumentExtractionError("document_unreadable")

    def forbidden(*args, **kwargs):
        pytest.fail("Candidate must not be generated")

    output = ExtractionReviewAdapter(Unreadable, forbidden).analyze(make_context(tmp_path))
    assert output.candidate == {} and output.evidence.input_quality == "unreadable"


def test_candidate_cannot_mutate_quote_evidence(tmp_path):
    def mutate(extraction, context, *, regeneration):
        extraction.pages[0].blocks[0].text = "fabricated replacement"
        return CandidateAssessment(
            MockAIAdapter().analyze(context).candidate, False, OverallRiskLevelEnum.UNDETERMINED
        )

    output = ExtractionReviewAdapter(CountingExtractor, mutate).analyze(make_context(tmp_path))
    assert output.evidence.pages[1] == "[DEMO] private OCR text"


@pytest.mark.parametrize("mode", ["true", "invalid"])
def test_legacy_persistence_stops_before_io_in_job_mode(monkeypatch, mode):
    monkeypatch.setenv("MVP_REVIEW_API_ENABLED", mode)

    class NoIO:
        def __getattr__(self, _):
            pytest.fail("Legacy IO is forbidden in job mode")

    with pytest.raises(RuntimeError, match="Legacy persistence is disabled"):
        ContractExtractionService(NoIO(), NoIO(), NoIO()).extract_and_persist(uuid4(), uuid4())


def test_session_cannot_analyze_another_review(tmp_path):
    context = make_context()
    adapter = BoundedAdapter(MockAIAdapter(), workspace_root=tmp_path)
    with adapter.session(context) as active:
        with pytest.raises(ValueError, match="session identity"):
            active.analyze(replace(context, review_id=uuid4()))
