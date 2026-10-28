import hashlib
import json
import sqlite3

import pytest
from pydantic import ValidationError

from app.schemas.legal_chunk_review import LocalChunkReview
from app.schemas.legal_parser import LegalHtmlSource
from app.services.legal_chunk_review import append_review, load_inspection, verify_chunk_spans
from app.services.legal_chunker import LegalChunker
from app.services.legal_parser import LegalHtmlParser
from scripts.legal_source_snapshot import capture_snapshot


def test_review_is_independent_observation_with_source_and_version_binding(tmp_path) -> None:
    review = LocalChunkReview(
        reviewer="reviewer-1",
        document_id="doc-1",
        chunk_id="chunk-1",
        source_sha256="a" * 64,
        dataset_revision="revision-1",
        parser_version="parser-1",
        chunker_version="chunker-1",
        source_fidelity="pass",
        parent_scope="uncertain",
        conditions="fail",
        exceptions="not_applicable",
        negation="pass",
        numbers="pass",
        notes="Cần xem lại điều kiện.",
    )
    path = tmp_path / "reviews.jsonl"
    append_review(path, review)
    append_review(path, review)
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 2
    assert all(item["review_status"] == "observation_only" for item in records)
    assert all("approved" not in item for item in records)
    with pytest.raises(ValidationError):
        LocalChunkReview.model_validate({**review.model_dump(), "legal_corpus_approved": True})


def test_source_snapshot_revision_and_conflicting_id_fail_closed(tmp_path) -> None:
    path = tmp_path / "source.sqlite"
    rows = [{"id": "one", "content_html": "<p>Điều 1. A</p>"}]
    assert capture_snapshot(path, revision="r1", rows=iter(rows), max_documents=1) == 1
    with pytest.raises(ValueError, match="revision mismatch"):
        capture_snapshot(path, revision="r2", rows=iter(rows), max_documents=1)
    with pytest.raises(ValueError, match="Conflicting source ID"):
        capture_snapshot(path, revision="r1", rows=iter([{"id": "one", "content_html": "changed"}]), max_documents=1)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT raw_html FROM source_snapshots").fetchone()[0] == rows[0]["content_html"]


def test_inspector_requires_matching_raw_source_hash_and_checks_spans(tmp_path) -> None:
    source = tmp_path / "source.sqlite"
    checkpoint = tmp_path / "checkpoint.sqlite"
    html = "<p>Điều 1. Không được thu 5.000 đồng, trừ trường hợp đã thỏa thuận.</p>"
    digest = hashlib.sha256(html.encode()).hexdigest()
    capture_snapshot(source, revision="r1", rows=iter([{"id": "one", "content_html": html}]), max_documents=1)
    with sqlite3.connect(checkpoint) as db:
        db.execute("CREATE TABLE document_runs(document_id TEXT,source_sha256 TEXT,status TEXT,document_json TEXT)")
        db.execute("CREATE TABLE parent_rows(parent_id TEXT,document_id TEXT,payload TEXT)")
        db.execute("CREATE TABLE chunk_rows(chunk_id TEXT,document_id TEXT,payload TEXT)")
        db.execute("CREATE TABLE quarantine(document_id TEXT,code TEXT,payload TEXT)")
        db.execute("INSERT INTO document_runs VALUES(?,?,?,?)", ("one", digest, "chunked", json.dumps({"document_id": "one"})))
        db.commit()
    loaded = load_inspection(checkpoint, source, "one")
    assert loaded["raw_html"] == html
    parsed = LegalHtmlParser().parse(LegalHtmlSource(document_id="one", raw_html=html.encode()))
    chunk = LegalChunker().chunk(parsed, corpus_revision="r1").retrieval_chunks[0]
    assert verify_chunk_spans(parsed.canonical_text, chunk.model_dump(mode="json"))
    tampered = {**chunk.model_dump(mode="json"), "source_text": "Được thu 5.000 đồng"}
    assert not verify_chunk_spans(parsed.canonical_text, tampered)
    invalid_span = chunk.model_dump(mode="json")
    invalid_span["source_spans"][0]["start"] = -1
    assert not verify_chunk_spans(parsed.canonical_text, invalid_span)
    with sqlite3.connect(checkpoint) as db:
        db.execute("UPDATE document_runs SET source_sha256='" + "0" * 64 + "'")
        db.commit()
    with pytest.raises(ValueError, match="Source hash"):
        load_inspection(checkpoint, source, "one")
