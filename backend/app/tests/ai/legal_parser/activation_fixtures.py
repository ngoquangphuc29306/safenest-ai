"""Explicit synthetic owner records for offline activation tests; never real approvals."""

import hashlib
import json
from datetime import datetime

from app.schemas.legal_activation import CorpusVerificationApproval, VerifiedDocumentRecord
from app.services.legal_corpus_activation import payload_hash, source_snapshot_hash
from app.services.legal_markdown_chunker import chunk_markdown
from app.services.legal_markdown_parser import LegalMarkdownParser


def _front_matter(meta: dict) -> str:
    """YAML front matter; strings are JSON-quoted (valid YAML), so any Vietnamese title or URL is safe."""
    lines = [f"{key}: {'true' if value is True else json.dumps(value, ensure_ascii=False)}" for key, value in meta.items()]
    return "---\n" + "\n".join(lines) + "\n---\n"


def approved_corpus(root, body=None, *, links=None, metadata=None):
    """``metadata`` overrides/extends the synthetic front matter (e.g. a real document number, title and source_url)."""
    body = body or "### Điều 1. Nghĩa vụ\n\n1. Không được thu quá 5.000.000 đồng.\n"
    root.mkdir(exist_ok=True, parents=True)
    (root / "source").mkdir(exist_ok=True)
    payload = {"policy": "bundle_amendment_wins", "links": links or []}
    (root / "version-links.json").write_text(json.dumps(payload), encoding="utf-8")
    meta = {"document_number": "TEST", "title": "Synthetic", "ingest": True, "conversion_status": "verified",
            "verified_at": "2026-01-01", "legal_status": "effective", "effective_from": "2026-01-01",
            "markdown_body_sha256": hashlib.sha256(body.strip().encode()).hexdigest(), **(metadata or {})}
    raw = (_front_matter(meta) + body).encode()
    path = root / "source/test.md"
    path.write_bytes(raw)
    doc = LegalMarkdownParser().parse_file(path, corpus_root=root, version_links=payload["links"])
    result = chunk_markdown(doc, corpus_revision="synthetic")
    record = VerifiedDocumentRecord(
        document_id=doc.source.document_id, document_number=meta["document_number"], source_path=doc.source.source_path,
        source_sha256=doc.source.source_sha256, canonical_sha256=doc.canonical_text_sha256,
        metadata_sha256=payload_hash(doc.document_metadata), effective_from=meta["effective_from"],
    )
    approval = CorpusVerificationApproval(
        approval_id="synthetic-test-only", authority="project_owner_session_confirmation",
        decision_source="synthetic-test-only", recorded_at=datetime.fromisoformat("2026-10-30T00:00:00+07:00"),
        assertion="SYNTHETIC TEST ONLY", parser_version=doc.parser_version,
        serializer_version=doc.serializer_version, chunker_version=result.chunker_version,
        version_links_sha256=payload_hash(payload), snapshot_sha256=source_snapshot_hash([record]),
        documents=[record],
    )
    return doc, result, approval
