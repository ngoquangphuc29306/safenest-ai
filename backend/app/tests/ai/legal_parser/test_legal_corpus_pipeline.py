import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.services.legal_corpus_pipeline import (
    LegalCorpusPipeline,
    PipelineConfigurationError,
    _atomic_json,
    iter_jsonl,
)
from app.services.legal_parser import LegalParserLimits
from scripts.legal_chunk_quality_report import audit_chunk_export


def write_jsonl(path: Path, rows) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def pipeline_run(tmp_path: Path, metadata_rows, content_rows, *, resume=False, revision="local:test", max_documents=None):
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    write_jsonl(metadata, metadata_rows)
    write_jsonl(content, content_rows)
    output = tmp_path / "output"
    pipeline = LegalCorpusPipeline(
        output,
        source="local",
        revision=revision,
        resume=resume,
        max_documents=max_documents,
        batch_size=2,
    )
    return pipeline.run(metadata_file=metadata, content_file=content), output


def test_local_pipeline_joins_by_string_id_and_quarantines_bad_records(tmp_path) -> None:
    metrics, output = pipeline_run(
        tmp_path,
        [
            {"id": "good", "title": "Observed title"},
            {"id": "review", "title": "Needs review"},
            {"id": "empty", "title": "Empty"},
            {"id": "no-content", "title": "No HTML"},
            {"id": "duplicate-meta", "title": "first"},
            {"id": "duplicate-meta", "title": "different"},
        ],
        [
            {"id": "good", "content_html": "<p>Điều 1. Phạm vi</p><p>Áp dụng quy định.</p>"},
            {"id": "good", "content_html": "<p>Điều 1. Phạm vi</p><p>Áp dụng quy định.</p>"},
            {"id": "review", "content_html": "<p>Điều 1. A</p><p>Điều 1. B</p>"},
            {"id": "empty", "content_html": "<html><body></body></html>"},
            {"id": "orphan", "content_html": "<p>Điều 1. Không có metadata.</p>"},
            {"id": "duplicate-meta", "content_html": "<p>Điều 1. Conflicting metadata.</p>"},
            {"id": "conflict-content", "content_html": "<p>Điều 1. First.</p>"},
            {"id": "conflict-content", "content_html": "<p>Điều 1. Second.</p>"},
        ],
    )

    documents = [json.loads(line) for line in (output / "documents.jsonl").read_text(encoding="utf-8").splitlines()]
    quarantine = [json.loads(line) for line in (output / "quarantine.jsonl").read_text(encoding="utf-8").splitlines()]
    chunks = [json.loads(line) for line in (output / "retrieval_chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {doc["document_id"]: doc["pipeline_status"] for doc in documents} == {
        "good": "chunked", "review": "needs_review", "empty": "rejected"
    }
    assert len(chunks) == 1
    assert {item["code"] for item in quarantine} >= {
        "PARSER_NEEDS_REVIEW", "PARSER_REJECTED", "CONTENT_WITHOUT_METADATA",
        "CONFLICTING_DUPLICATE_METADATA_ID", "CONFLICTING_DUPLICATE_CONTENT_ID",
        "METADATA_WITHOUT_CONTENT",
    }
    assert metrics["documents_chunked"] == 1
    assert metrics["joined_records"] == 3
    assert metrics["metadata_rows_read"] == 6
    assert metrics["identical_duplicate_content_rows"] == 1
    assert metrics["chunks_token_count_unverified"] == 1
    assert metrics["dataset_scan_complete"] is True
    assert metrics["legal_corpus_approved"] is False


def test_end_to_end_on_all_checked_in_parser_html_fixtures(tmp_path) -> None:
    fixture_dir = Path(__file__).parent / "fixtures" / "raw_html"
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "fixture-output"
    sources = sorted(fixture_dir.glob("*.html"))
    write_jsonl(metadata, [{"id": source.stem, "fixture_id": source.stem} for source in sources])
    write_jsonl(
        content,
        [{"id": source.stem, "content_html": source.read_text(encoding="utf-8")} for source in sources],
    )

    metrics = LegalCorpusPipeline(output, source="local", revision="fixture-20-v1").run(
        metadata_file=metadata, content_file=content
    )

    assert metrics["metadata_rows"] == 20
    assert metrics["content_rows_scanned"] == 20
    assert metrics["documents_parsed"] == 20
    assert metrics["documents_accepted"] > 0
    assert metrics["documents_needs_review"] > 0
    assert metrics["documents_rejected"] > 0
    assert metrics["chunks_token_count_unverified"] == metrics["retrieval_chunks"]
    report = audit_chunk_export(output)
    assert report["passed_structural_export_checks"] is True
    assert report["semantic_accuracy_verified"] is False
    assert report["production_citation_eligible_chunks"] == 0


def test_checkpoint_resume_is_idempotent_and_revision_pinned(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "one", "title": "One"}])
    write_jsonl(content, [{"id": "one", "content_html": "<p>Điều 1. A</p>"}])
    first = LegalCorpusPipeline(output, source="local", revision="local:r1")
    first.run(metadata_file=metadata, content_file=content)
    before = (output / "retrieval_chunks.jsonl").read_bytes()

    resumed = LegalCorpusPipeline(output, source="local", revision="local:r1", resume=True)
    metrics = resumed.run(metadata_file=metadata, content_file=content)

    assert metrics["checkpoint_skipped"] == 1
    assert (output / "retrieval_chunks.jsonl").read_bytes() == before
    with pytest.raises(PipelineConfigurationError, match="revision or pipeline version differs"):
        LegalCorpusPipeline(output, source="local", revision="local:r2", resume=True).run(
            metadata_file=metadata, content_file=content
        )


def test_resume_reprocesses_changed_source_hash(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "one", "title": "One"}])
    write_jsonl(content, [{"id": "one", "content_html": "<p>Điều 1. A</p>"}])
    LegalCorpusPipeline(output, source="local", revision="local:r1").run(
        metadata_file=metadata, content_file=content
    )
    write_jsonl(content, [{"id": "one", "content_html": "<p>Điều 1. B</p>"}])

    metrics = LegalCorpusPipeline(output, source="local", revision="local:r1", resume=True).run(
        metadata_file=metadata, content_file=content
    )

    assert metrics["chunked"] == 1
    payload = json.loads((output / "retrieval_chunks.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert "Điều 1. B" in payload["source_text"]


def test_resume_reprocesses_changed_metadata_hash(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "one", "title": "Old title"}])
    write_jsonl(content, [{"id": "one", "content_html": "<p>Điều 1. A</p>"}])
    LegalCorpusPipeline(output, source="local", revision="local:r1").run(
        metadata_file=metadata, content_file=content
    )
    write_jsonl(metadata, [{"id": "one", "title": "New title"}])

    LegalCorpusPipeline(output, source="local", revision="local:r1", resume=True).run(
        metadata_file=metadata, content_file=content
    )

    record = json.loads((output / "documents.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["metadata"]["title"] == "New title"


def test_checkpoint_is_not_marked_complete_for_sample(tmp_path) -> None:
    metrics, output = pipeline_run(
        tmp_path,
        [{"id": "a"}, {"id": "b"}],
        [{"id": "a", "content_html": "<p>Điều 1. A</p>"}, {"id": "b", "content_html": "<p>Điều 2. B</p>"}],
        max_documents=1,
    )

    manifest = json.loads((output / "run_manifest.json").read_text(encoding="utf-8"))
    assert metrics["content_rows_scanned"] == 1
    assert metrics["dataset_scan_complete"] is False
    assert manifest["dataset_scan_complete"] is False
    sample_metrics = json.loads((output / "metrics_sample_1.json").read_text(encoding="utf-8"))
    assert sample_metrics["max_documents"] == 1


def test_invalid_jsonl_and_wrong_record_shapes_are_recorded(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    metadata.write_text('{"id":"one"}\nnot-json\n', encoding="utf-8")
    content.write_text('{"id":"one","content_html":"<p>Điều 1. A</p>"}\n{"id":"bad","content_html":3}\n', encoding="utf-8")

    metrics = LegalCorpusPipeline(output, source="local", revision="local:r1").run(
        metadata_file=metadata, content_file=content
    )

    errors = [json.loads(line) for line in (output / "errors.jsonl").read_text(encoding="utf-8").splitlines()]
    assert metrics["error_count"] >= 2
    assert {error["code"] for error in errors} >= {"INVALID_JSONL", "INVALID_CONTENT_HTML"}


def test_per_document_chunk_failure_is_quarantined_without_stopping_batch(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "bad"}, {"id": "good"}])
    write_jsonl(content, [
        {"id": "bad", "content_html": "<p>Điều 1. A</p>"},
        {"id": "good", "content_html": "<p>Điều 2. B</p>"},
    ])
    pipeline = LegalCorpusPipeline(output, source="local", revision="local:r1")
    original = pipeline.chunker.chunk

    def fail_one(document, *, corpus_revision=None):
        if document.source.document_id == "bad":
            raise RuntimeError("simulated per-document failure")
        return original(document, corpus_revision=corpus_revision)

    pipeline.chunker.chunk = fail_one
    metrics = pipeline.run(metadata_file=metadata, content_file=content)
    documents = [json.loads(line) for line in (output / "documents.jsonl").read_text(encoding="utf-8").splitlines()]
    errors = [json.loads(line) for line in (output / "errors.jsonl").read_text(encoding="utf-8").splitlines()]

    assert {item["document_id"]: item["pipeline_status"] for item in documents} == {
        "bad": "failed", "good": "chunked"
    }
    assert metrics["documents_chunked"] == 1
    assert errors[0]["detail"] == "See error code; source content omitted."


def test_resume_retries_failed_document_and_clears_old_error(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "one"}])
    write_jsonl(content, [{"id": "one", "content_html": "<p>Điều 1. A</p>"}])
    pipeline = LegalCorpusPipeline(output, source="local", revision="local:r1")
    pipeline.chunker.chunk = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("temporary"))
    first = pipeline.run(metadata_file=metadata, content_file=content)
    assert first["status_counts"] == {"failed": 1}

    second = LegalCorpusPipeline(output, source="local", revision="local:r1", resume=True).run(
        metadata_file=metadata, content_file=content
    )

    assert second["status_counts"] == {"chunked": 1}
    assert second["error_count"] == 0


def test_parser_resource_limit_quarantines_oversized_document(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "large"}])
    write_jsonl(content, [{"id": "large", "content_html": "<p>Điều 1. Too large</p>"}])
    pipeline = LegalCorpusPipeline(
        output, source="local", revision="local:r1",
        parser_limits=LegalParserLimits(max_html_bytes=4),
    )

    metrics = pipeline.run(metadata_file=metadata, content_file=content)

    assert metrics["status_counts"] == {"rejected": 1}
    assert metrics["quarantine_distribution"] == {"PARSER_REJECTED": 1}


def test_jsonl_reader_bounds_oversized_lines_and_continues(tmp_path) -> None:
    source = tmp_path / "bounded.jsonl"
    source.write_text('{"id":"this-line-is-too-long"}\n{"id":"ok"}\n', encoding="utf-8")

    rows = list(iter_jsonl(source, max_line_bytes=14))

    assert rows[0][2] == "JSONL_LINE_TOO_LARGE"
    assert rows[1][1] == {"id": "ok"}


def test_empty_dataset_exports_valid_empty_artifacts(tmp_path) -> None:
    metrics, output = pipeline_run(tmp_path, [], [])

    assert metrics["documents_processed"] == 0
    for name in ("documents.jsonl", "parent_contexts.jsonl", "retrieval_chunks.jsonl", "quarantine.jsonl", "errors.jsonl"):
        assert (output / name).read_text(encoding="utf-8") == ""


def test_atomic_manifest_write_preserves_previous_file_on_failure(tmp_path) -> None:
    target = tmp_path / "metrics.json"
    target.write_text("previous", encoding="utf-8")
    with patch("app.services.legal_corpus_pipeline.json.dump", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            _atomic_json(target, {"value": 1})
    assert target.read_text(encoding="utf-8") == "previous"
    assert not target.with_name("metrics.json.tmp").exists()


def test_interrupted_export_invalidates_manifest_until_resume(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    write_jsonl(metadata, [{"id": "one"}])
    write_jsonl(content, [{"id": "one", "content_html": "<p>Điều 1. A</p>"}])
    LegalCorpusPipeline(output, source="local", revision="local:r1").run(
        metadata_file=metadata, content_file=content
    )
    assert (output / "run_manifest.json").exists()

    with patch("app.services.legal_corpus_pipeline._export_query", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            LegalCorpusPipeline(output, source="local", revision="local:r1", resume=True).run(
                metadata_file=metadata, content_file=content
            )
    assert not (output / "run_manifest.json").exists()

    LegalCorpusPipeline(output, source="local", revision="local:r1", resume=True).run(
        metadata_file=metadata, content_file=content
    )
    assert (output / "run_manifest.json").exists()


def test_huggingface_mode_fails_clearly_when_optional_library_missing(tmp_path) -> None:
    pipeline = LegalCorpusPipeline(
        tmp_path / "out", source="huggingface", revision="a" * 40
    )
    with patch.dict("sys.modules", {"datasets": None}):
        with pytest.raises(PipelineConfigurationError, match="optional `datasets` package"):
            pipeline.run()
