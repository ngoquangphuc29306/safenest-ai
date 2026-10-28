import json

import pytest

from scripts.legal_quality_audit_v03 import compare_runs


def _write_run(path, *, status, revision="r1", source_hash="a" * 64):
    path.mkdir()
    (path / "documents.jsonl").write_text(
        json.dumps(
            {
                "document_id": "one",
                "source_sha256": source_hash,
                "dataset_revision": revision,
                "pipeline_status": status,
                "parser_version": "parser-1",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (path / "metrics.json").write_text(
        json.dumps(
            {
                "revision": revision,
                "pipeline_version": path.name,
                "status_counts": {status: 1},
                "parent_contexts": 0,
                "retrieval_chunks": 0,
            }
        ),
        encoding="utf-8",
    )
    (path / "run_manifest.json").write_text(
        json.dumps({"parser_version": "parser-1"}), encoding="utf-8"
    )


def test_before_after_comparison_is_source_hash_bound(tmp_path) -> None:
    before, after = tmp_path / "before", tmp_path / "after"
    _write_run(before, status="needs_review")
    _write_run(after, status="chunk_needs_review")
    result = compare_runs(before, after)
    assert result["documents_compared"] == 1
    assert result["transitions"] == [
        {"from": "needs_review", "to": "chunk_needs_review", "documents": 1}
    ]
    assert not result["legal_accuracy_verified"]
    _write_run_invalid = after / "documents.jsonl"
    _write_run_invalid.write_text(
        _write_run_invalid.read_text(encoding="utf-8").replace("a" * 64, "b" * 64),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Source hashes differ"):
        compare_runs(before, after)


def test_comparison_rejects_manifest_parser_version_mismatch(tmp_path) -> None:
    before, after = tmp_path / "before", tmp_path / "after"
    _write_run(before, status="chunked")
    _write_run(after, status="chunked")
    (after / "run_manifest.json").write_text(
        json.dumps({"parser_version": "stale-parser"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="manifest parser version differs"):
        compare_runs(before, after)
