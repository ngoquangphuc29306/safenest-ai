from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
import yaml

from app.schemas.legal_parser import AmendmentRole, LegalNodeKind, ParserStatus
from app.services.legal_markdown_parser import LegalMarkdownParser, MarkdownParseError

CORPUS = Path(__file__).parents[4] / "data" / "legal-corpus"


def _parse(markdown: str, *, document_id: str = "fixture", metadata: dict | None = None):
    if metadata is None:
        metadata = {"document_number": document_id, "ingest": True}
    body_match = re.match(r"\A---\r?\n.*?\r?\n---\r?\n(.*)\Z", markdown, re.S)
    body = body_match.group(1) if body_match else markdown
    raw = "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=True) + "---\n" + body
    return LegalMarkdownParser().parse_text(
        raw.encode("utf-8"),
        document_id=document_id,
        source_path=f"source/{document_id}.md",
        metadata=metadata,
    )


def test_markdown_parser_preserves_nested_hierarchy_and_exact_source_offsets() -> None:
    metadata = {"title": "Văn bản", "document_number": "fixture", "ingest": True}
    markdown = (
        "---\ntitle: Văn bản\ndocument_number: fixture\ningest: true\n---\n"
        "# Văn bản\n\n## Chương I. Quy định chung\n\n"
        "#### Mục 1. Phạm vi\n\n### Điều 1. Nghĩa vụ\n\n"
        "1. Bên thuê không được đơn phương chấm dứt, trừ trường hợp luật định.\n\n"
        "a) Phải báo trước 30 ngày và hoàn trả 5.000.000 đồng.\n\n"
        "Đoạn tiếp nối giữ nguyên điều kiện.\n"
    )
    result = _parse(markdown, metadata=metadata)

    assert result.canonical_text == markdown.split("---\n", 2)[-1]
    parsed_source = "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=True) + "---\n" + result.canonical_text
    assert result.source.source_sha256 == hashlib.sha256(parsed_source.encode()).hexdigest()
    chapter = next(node for node in result.nodes if node.kind is LegalNodeKind.CHAPTER)
    section = next(node for node in result.nodes if node.kind is LegalNodeKind.SECTION)
    article = next(node for node in result.nodes if node.kind is LegalNodeKind.ARTICLE)
    clause = next(node for node in result.nodes if node.kind is LegalNodeKind.CLAUSE)
    point = next(node for node in result.nodes if node.kind is LegalNodeKind.POINT)
    continuation = next(node for node in result.nodes if node.raw_text.startswith("Đoạn tiếp nối"))
    assert section.parent_id == chapter.node_id
    assert article.parent_id == section.node_id
    assert clause.parent_id == article.node_id
    assert point.parent_id == clause.node_id
    assert continuation.parent_id == clause.node_id
    for node in result.nodes:
        start, end = node.canonical_text_span
        assert result.canonical_text[start:end] == node.raw_text
    assert "không" in result.canonical_text and "trừ trường hợp" in result.canonical_text
    assert "30 ngày" in result.canonical_text and "5.000.000 đồng" in result.canonical_text


def test_markdown_parser_marks_amendment_instructions_and_quoted_text_without_consolidating() -> None:
    result = _parse(
        "---\ndocument_role: amendment\n---\n"
        "# Văn bản sửa đổi\n\n### Điều 1. Sửa đổi khoản 2 Điều 3\n\n"
        "Khoản 2 Điều 3 được sửa đổi như sau:\n\n"
        "“2. Bên thuê không phải trả khoản phí này, trừ trường hợp đã thỏa thuận.”\n",
        metadata={"document_number": "9/2026/QH15", "document_role": "amendment", "ingest": True},
    )

    instructions = [node for node in result.nodes if node.amendment_role is AmendmentRole.INSTRUCTION]
    quoted = [node for node in result.nodes if node.amendment_role is AmendmentRole.QUOTED_PROVISION]
    assert instructions
    assert quoted
    assert all(node.amendment_target_verified is False for node in instructions + quoted)
    assert "consolidated" not in result.model_dump_json().lower()
    assert "không phải" in " ".join(node.raw_text for node in quoted)
    assert "trừ trường hợp" in " ".join(node.raw_text for node in quoted)


def test_markdown_table_keeps_cells_and_header_relationships() -> None:
    result = _parse(
        "---\ntitle: Bảng\n---\n# Bảng\n\n### Điều 1. Mức giá\n\n"
        "| Đối tượng | Giá (đồng/kWh) |\n| --- | ---: |\n| Sinh hoạt | 1.984 |\n"
    )
    table = next(block for block in result.blocks if block.table_rows)
    assert table.kind.value == "table"
    assert table.table_rows[0].cells[0].is_header is True
    assert table.table_rows[1].cells[1].text == "1.984"
    assert any(issue.code == "table_parse_uncertain" for issue in result.issues)
    assert result.status is ParserStatus.NEEDS_REVIEW


def test_corpus_parser_reads_only_ingest_documents_and_attaches_version_links() -> None:
    if not CORPUS.exists():
        pytest.skip("requires legal corpus sources, excluded from clean MVP PR")
    result = LegalMarkdownParser().parse_corpus(CORPUS)

    assert len(result.documents) == 20
    assert all(document.document_metadata["ingest"] is True for document in result.documents)
    assert all("raw/" not in document.source.source_path for document in result.documents)
    amendment = next(
        document
        for document in result.documents
        if document.document_metadata["document_number"] == "347/2026/NĐ-CP"
    )
    assert amendment.version_links
    assert amendment.version_links[0]["policy"] == "bundle_amendment_wins"
    assert any(node.amendment_role is AmendmentRole.INSTRUCTION for node in amendment.nodes)
    assert not any(node.amendment_target_verified for node in amendment.nodes)
    for document in result.documents:
        source_file = CORPUS / document.source.source_path
        assert document.source.source_path.startswith("source/")
        assert hashlib.sha256(source_file.read_bytes()).hexdigest() == document.source.source_sha256


def test_corpus_parser_builds_appendix_groups_without_losing_bulleted_rows() -> None:
    if not CORPUS.exists():
        pytest.skip("requires legal corpus sources, excluded from clean MVP PR")
    result = LegalMarkdownParser().parse_corpus(CORPUS)
    appendix_doc = next(
        document
        for document in result.documents
        if document.document_metadata.get("chunking_strategy") == "appendix_groups"
    )
    group = next(node for node in appendix_doc.nodes if node.kind is LegalNodeKind.APPENDIX and node.label_raw == "1")
    rows = [node for node in appendix_doc.nodes if "1.811" in node.raw_text]
    assert rows
    assert rows[0].parent_id is not None
    assert any(node.parent_id == group.node_id for node in appendix_doc.nodes)
    assert appendix_doc.canonical_text.lstrip().startswith("# Phụ lục")


def test_markdown_parser_rejects_duplicate_yaml_keys_and_skips_ingest_false() -> None:
    with pytest.raises(MarkdownParseError, match="duplicate"):
        LegalMarkdownParser().parse_text(
            b"---\ningest: true\ningest: false\n---\n# X\n",
            document_id="duplicate",
            source_path="source/duplicate.md",
        )

    skipped = LegalMarkdownParser().parse_text(
        b"---\ningest: false\n---\n# Raw source\n",
        document_id="raw",
        source_path="raw/raw.md",
    )
    assert skipped is None


def test_version_links_are_provenance_only_and_do_not_merge_body_text() -> None:
    body = "---\ndocument_number: 2/2026/QH15\ndocument_role: amendment\ningest: true\n---\n# Amendment\n\n### Điều 1. Sửa đổi Điều 2\n\nNội dung mới.\n"
    link = {
        "policy": "bundle_amendment_wins",
        "base_document": "1/2020/QH15",
        "amendment_document": "2/2026/QH15",
        "effective_from": "2026-01-01",
        "article_map": [{"amendment_article": "1", "base_articles": ["2"]}],
    }
    result = LegalMarkdownParser().parse_text(
        body.encode(),
        document_id="2/2026/QH15",
        source_path="source/amendment.md",
        metadata={"document_number": "2/2026/QH15", "document_role": "amendment", "ingest": True},
        version_links=[link],
    )
    assert result.canonical_text == body.split("---\n", 2)[-1]
    assert result.version_links == [link]
    assert "Nội dung gốc" not in result.canonical_text


def test_actual_corpus_has_complete_source_coverage_and_stable_document_ids() -> None:
    if not CORPUS.exists():
        pytest.skip("requires legal corpus sources, excluded from clean MVP PR")
    parser = LegalMarkdownParser()
    first = parser.parse_corpus(CORPUS)
    second = parser.parse_corpus(CORPUS)
    assert [doc.integrity.deterministic_artifact_sha256 for doc in first.documents] == [
        doc.integrity.deterministic_artifact_sha256 for doc in second.documents
    ]
    assert all(document.status is not ParserStatus.REJECTED for document in first.documents)
    for document in first.documents:
        assert document.integrity.source_coverage_ratio == 1
        assert not document.integrity.missing_block_indices
        assert not document.integrity.duplicate_block_indices
        assert hashlib.sha256(document.canonical_text.encode()).hexdigest() == document.canonical_text_sha256
        assert document.source.source_sha256
        for block in document.blocks:
            start, end = block.canonical_text_span
            assert document.canonical_text[start:end] == block.text
