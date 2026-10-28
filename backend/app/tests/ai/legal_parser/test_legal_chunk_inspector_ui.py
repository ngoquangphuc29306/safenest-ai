"""Optional Streamlit interaction smoke; skipped when UI extra is not installed."""

import json
import sys
from pathlib import Path

import pytest

from app.services.legal_corpus_pipeline import LegalCorpusPipeline
from scripts.legal_source_snapshot import capture_snapshot

streamlit = pytest.importorskip("streamlit")


def test_status_switch_keeps_chunked_and_quarantined_views_usable(tmp_path, monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    rows = [
        {"id": "accepted", "content_html": "<p>Điều 1. Không được thu phí.</p>"},
        {
            "id": "review",
            "content_html": "<p>Điều 1. A</p><p>1. Quy định.</p><p>Đoạn chưa đánh số.</p>",
        },
    ]
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    metadata.write_text(
        "".join(json.dumps({"id": row["id"]}) + "\n" for row in rows), encoding="utf-8"
    )
    content.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    output = tmp_path / "output"
    LegalCorpusPipeline(output, source="local", revision="local:test").run(
        metadata_file=metadata, content_file=content
    )
    source_db = tmp_path / "sources.sqlite"
    capture_snapshot(source_db, revision="local:test", rows=iter(rows), max_documents=2)
    script = Path(__file__).parents[4] / "scripts" / "legal_chunk_inspector.py"
    monkeypatch.setattr(
        sys,
        "argv",
        [str(script), "--", "--output-dir", str(output), "--source-db", str(source_db)],
    )
    app = AppTest.from_file(str(script)).run(timeout=30)
    app.selectbox(key="pipeline_status_filter").set_value("chunked").run(timeout=30)
    assert not app.exception
    assert not app.error
    app.selectbox(key="pipeline_status_filter").set_value("chunk_needs_review").run(timeout=30)
    assert not app.exception
    assert any("quarantine" in item.value for item in app.error)
