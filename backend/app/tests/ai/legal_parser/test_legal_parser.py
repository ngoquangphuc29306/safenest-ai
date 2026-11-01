from pathlib import Path

from app.schemas.legal_parser import LegalHtmlSource, ParserStatus
from app.services.legal_parser import (
    AnnotationEvaluator,
    DraftAnnotationExporter,
    LegalDatasetAdapter,
    LegalHtmlParser,
    LegalStructureValidator,
    iter_fixture_sources,
)


def parse(html: str, document_id: str = "synthetic"):
    return LegalHtmlParser().parse(LegalHtmlSource(document_id=document_id, raw_html=html.encode()))


def test_empty_html_is_rejected_with_zero_indexable_nodes() -> None:
    result = LegalHtmlParser().parse(
        LegalHtmlSource(document_id="synthetic-empty", raw_html=b"<html><body></body></html>")
    )

    assert result.status is ParserStatus.REJECTED
    assert result.nodes == []
    assert "empty_source_content" in {issue.code for issue in result.issues}


def test_parser_preserves_hierarchy_continuations_and_critical_tokens() -> None:
    result = parse(
        "<p>Phần I</p><p>Chương I</p><div><strong>Điều 1. Phạm vi</strong></div>"
        "<p>1. Không được tăng giá, trừ trường hợp đã thỏa thuận.</p><p>a) Áp dụng từ 01/01/2026.</p>"
        "<p>Theo khoản 2 Điều 5, thời hạn là 30 ngày.</p>"
    )

    assert [node.kind.value for node in result.nodes[:5]] == ["part", "chapter", "article", "clause", "point"]
    assert "Không được tăng giá, trừ trường hợp đã thỏa thuận." in result.canonical_text
    assert result.integrity.source_coverage_ratio == 1


def test_amendment_quote_keeps_points_inside_quoted_subtree() -> None:
    result = parse(
        "<p>Điều 1. Sửa đổi quy định</p>"
        "<p>1. Khoản 6 Điều 4 được sửa đổi, bổ sung như sau:</p>"
        "<p>“6. Nội dung được thay thế:</p><p>a) Điểm A.</p><p>b) Điểm B.</p><p>c) Điểm C.”</p>",
        "synthetic-132934",
    )

    instruction = next(node for node in result.nodes if node.amendment_role and node.amendment_role.value == "amendment_instruction")
    quoted_points = [node for node in result.nodes if node.amendment_role and node.kind.value == "point"]
    quoted_clause = next(node for node in result.nodes if node.amendment_role and node.kind.value == "clause")
    assert instruction.amendment_target_verified is False
    assert len(quoted_points) == 3
    assert all(point.parent_id == quoted_clause.node_id for point in quoted_points)


def test_new_amendment_instruction_closes_previous_quote_without_misclassification() -> None:
    result = parse(
        "<p>Điều 1. Sửa đổi</p><p>1. Khoản 6 Điều 4 được sửa đổi như sau:</p>"
        "<p>“6. Nội dung đang được trích dẫn</p><p>5. Khoản 2, Điều 11 được sửa đổi như sau:</p>",
        "synthetic-130974",
    )

    assert "inferred_quote_boundary_before_new_amendment" in {issue.code for issue in result.issues}
    second_instruction = [node for node in result.nodes if node.amendment_role and node.raw_text.startswith("5.")]
    assert len(second_instruction) == 1
    assert second_instruction[0].amendment_role.value == "amendment_instruction"


def test_attachment_scope_duplicate_article_and_unclosed_quote_are_flagged() -> None:
    scoped = parse(
        "<p>Điều 1. Quyết định chính</p><p>QUY ĐỊNH</p><p>(Ban hành kèm theo Quyết định)</p>"
        "<p>Điều 1. Quy định đính kèm</p>",
        "synthetic-134516",
    )
    articles = [node for node in scoped.nodes if node.kind.value == "article"]
    assert len({node.scope_id for node in articles}) == 2

    duplicate = parse("<p>Điều 22. A</p><p>Điều 22. B</p>", "synthetic-137463")
    assert "duplicate_article_number_within_scope" in {issue.code for issue in duplicate.issues}
    assert [node.label_raw for node in duplicate.nodes if node.kind.value == "article"] == ["22", "22"]

    unclosed = parse("<p>Điều 1. A</p><p>1. Khoản 1 Điều 2 được sửa đổi như sau:</p><p>“1. Chưa đóng</p>")
    assert "unclosed_amendment_quote" in {issue.code for issue in unclosed.issues}


def test_tables_are_structured_and_not_misclassified_as_articles() -> None:
    result = parse("<table><tr><th rowspan='2'>Điều 1</th><th>Tiêu đề</th></tr><tr><td colspan='2'>không áp dụng</td></tr></table>")

    table = result.blocks[0]
    assert table.kind.value == "table"
    assert table.table_rows[0].cells[0].rowspan == 2
    assert table.table_rows[1].cells[0].colspan == 2
    assert not any(node.kind.value == "article" for node in result.nodes)


def test_validator_rejects_invalid_edges_and_draft_gold_cannot_claim_accuracy() -> None:
    result = parse("<p>Điều 1. A</p><p>1. B</p>")
    invalid_nodes = list(result.nodes)
    invalid_nodes[1] = invalid_nodes[1].model_copy(update={"parent_id": "missing"})
    assert LegalStructureValidator().validate(result.model_copy(update={"nodes": invalid_nodes})).status is ParserStatus.REJECTED

    draft = DraftAnnotationExporter().export(result)
    report = AnnotationEvaluator().evaluate([result], [draft])
    assert report.authoritative_metrics_available is False
    assert report.documents[0].metrics == {}


def test_dataset_adapter_uses_opaque_ids_and_surfaces_dangling_relationships() -> None:
    adapter = LegalDatasetAdapter()
    joined = adapter.join_metadata_and_content(
        [{"id": "A-01"}], [{"id": "A-01", "content_html": "<p>Điều 1. A</p>"}], dataset_revision="test"
    )
    assert joined.sources[0].document_id == "A-01"
    issues = adapter.validate_relationships([{"doc_id": "A-01", "other_doc_id": "missing"}], {"A-01"})
    assert issues[0].code == "unresolved_document_relationship"


def test_all_provided_raw_html_fixtures_parse_deterministically() -> None:
    fixture_directory = Path(__file__).parent / "fixtures" / "raw_html"
    sources = iter_fixture_sources(fixture_directory)
    parser = LegalHtmlParser()
    first = [parser.parse(source) for source in sources]
    second = [parser.parse(source) for source in sources]

    assert len(first) == 20
    assert [document.integrity.deterministic_artifact_sha256 for document in first] == [
        document.integrity.deterministic_artifact_sha256 for document in second
    ]
    assert sum(document.status is ParserStatus.REJECTED for document in first) >= 1
