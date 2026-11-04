from collections import Counter

import pytest

from app.schemas.legal_chunker import (
    ChunkType,
    ChunkValidationStatus,
    EmbeddingEligibility,
    TokenCountStatus,
)
from app.schemas.legal_parser import LegalHtmlSource, LegalNodeKind, ParserStatus
from app.services.legal_chunker import ChunkingError, LegalChunker
from app.services.legal_embedding_segments import apply_embedding_plans
from app.services.legal_parser import LegalHtmlParser


def parse(html: str, document_id: str = "chunk-test"):
    return LegalHtmlParser().parse(
        LegalHtmlSource(document_id=document_id, raw_html=html.encode("utf-8"), dataset_revision="fixture-r1")
    )


def accepted_table_document():
    document = parse(
        '<p>Điều 1. Bảng</p><table><tr><th rowspan="2">Mức</th><th>Giá</th></tr>'
        "<tr><td>5.000 đồng</td></tr></table>"
    )
    return document.model_copy(
        update={"status": ParserStatus.ACCEPTED_FOR_CHUNKING, "issues": []}
    )


def test_article_without_clauses_is_parent_and_retrieval_unit() -> None:
    document = parse("<p>Điều 1. Phạm vi</p><p>Không được thu phí khác.</p>")

    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")

    assert len(result.parent_contexts) == 1
    assert len(result.retrieval_chunks) == 1
    chunk = result.retrieval_chunks[0]
    assert chunk.chunk_type is ChunkType.ARTICLE
    assert chunk.source_text == "Điều 1. Phạm vi\n\nKhông được thu phí khác."
    assert chunk.source_text in chunk.retrieval_text
    assert chunk.validation_status is ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT


def test_clause_children_keep_point_lead_in_negation_exception_money_and_dates() -> None:
    document = parse(
        "<p>Điều 5. Nghĩa vụ</p><p>1. Bên thuê phải đáp ứng điều kiện:</p>"
        "<p>a) Không được sửa, trừ trường hợp có đồng ý.</p>"
        "<p>b) Nộp 5.000 đồng ngày 01/01/2026.</p><p>2. Hoàn thành nghĩa vụ.</p>"
    )

    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")

    clauses = [chunk for chunk in result.retrieval_chunks if chunk.chunk_type is ChunkType.CLAUSE]
    assert len(clauses) == 2
    first = clauses[0].source_text
    for critical_text in ("Bên thuê phải đáp ứng điều kiện", "Không được", "trừ trường hợp", "5.000 đồng", "01/01/2026"):
        assert critical_text in first
    assert Counter(index for chunk in result.retrieval_chunks for index in chunk.source_block_indices) == Counter(
        range(len(document.blocks))
    )


def test_unknown_unclassified_content_is_preserved_and_requires_review() -> None:
    document = parse(
        "<p>Điều 1. Nội dung</p><p>1. Quy định chính.</p>"
        "<p>Đối với trường hợp đặc biệt thì áp dụng điều kiện khác.</p>"
    )
    assert any(node.kind is LegalNodeKind.UNKNOWN for node in document.nodes)

    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")

    assert any("trường hợp đặc biệt" in chunk.source_text for chunk in result.retrieval_chunks)
    assert result.validation_status is ChunkValidationStatus.NEEDS_REVIEW
    assert all(chunk.validation_status is not ChunkValidationStatus.ELIGIBLE_FOR_EMBEDDING for chunk in result.retrieval_chunks)


def test_long_article_is_never_truncated_and_token_status_is_unverified() -> None:
    text = "Nội dung pháp luật " * 400
    document = parse(f"<p>Điều 1. Nội dung</p><p>{text}</p>")

    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")
    chunk = result.retrieval_chunks[0]

    assert "Nội dung pháp luật" in chunk.source_text
    assert len(chunk.source_text) >= len(text)
    assert chunk.embedding_segment_candidates[0].text == chunk.retrieval_text
    assert chunk.embedding_segment_candidates[0].token_count is None
    assert chunk.embedding_segment_candidates[0].token_count_status is TokenCountStatus.TOKEN_COUNT_UNVERIFIED
    assert chunk.embedding_segment_candidates[0].model_revision is None
    assert chunk.embedding_segment_candidates[0].preprocessing_status == "NOT_APPLIED"
    assert chunk.embedding_segment_candidates[0].approved_for_embedding is False


def test_table_cells_and_merged_cell_metadata_are_preserved() -> None:
    result = LegalChunker().chunk(accepted_table_document(), corpus_revision="fixture-r1")
    table_chunks = [chunk for chunk in result.retrieval_chunks if chunk.chunk_type is ChunkType.TABLE]

    assert len(table_chunks) == 1
    cells = [cell for row in table_chunks[0].table_rows for cell in row.cells]
    assert [(cell.text, cell.rowspan, cell.column_index) for cell in cells] == [
        ("Mức", 2, 0), ("Giá", 1, 1), ("5.000 đồng", 1, 1)
    ]
    assert "rowspan=2" in table_chunks[0].retrieval_text


def test_amendment_quote_keeps_instruction_relation_and_never_claims_consolidation() -> None:
    document = parse(
        "<p>Điều 1. Sửa đổi</p><p>1. Khoản 6 Điều 4 được sửa đổi như sau:</p>"
        "<p>“6. Nội dung mới.</p><p>a) Điểm được trích dẫn.”</p>"
    )
    assert document.status is ParserStatus.ACCEPTED_FOR_CHUNKING

    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")

    quoted = next(chunk for chunk in result.retrieval_chunks if chunk.chunk_type is ChunkType.QUOTED_PROVISION)
    instruction = next(chunk for chunk in result.retrieval_chunks if chunk.chunk_type is ChunkType.AMENDMENT_INSTRUCTION)
    assert quoted.parent_node_id in instruction.source_node_ids
    assert quoted.legal_treatment == "NOT_VERIFIED_AS_CONSOLIDATED_LAW"
    assert quoted.embedding_eligibility is EmbeddingEligibility.BLOCKED_UNVERIFIED_QUOTED_PROVISION
    assert instruction.embedding_eligibility is EmbeddingEligibility.BLOCKED_UNVERIFIED_AMENDMENT
    assert quoted.embedding_segment_candidates[0].eligibility is EmbeddingEligibility.BLOCKED_UNVERIFIED_QUOTED_PROVISION
    assert instruction.embedding_segment_candidates[0].eligibility is EmbeddingEligibility.BLOCKED_UNVERIFIED_AMENDMENT
    assert quoted.production_citation_eligible is False
    assert instruction.production_citation_eligible is False
    assert "Khoản 6 Điều 4" in quoted.retrieval_text
    assert "Khoản 6 Điều 4" not in quoted.source_text


def test_repeated_article_numbers_have_distinct_scope_aware_ids() -> None:
    document = parse(
        "<p>Điều 1. Quyết định</p><p>QUY ĐỊNH</p>"
        "<p>(Ban hành kèm theo Quyết định)</p><p>Điều 1. Văn bản kèm theo</p>"
    )
    assert "multiple_document_scopes_detected" in {issue.code for issue in document.issues}
    assert document.status is ParserStatus.NEEDS_REVIEW
    with pytest.raises(ChunkingError):
        LegalChunker().chunk(document, corpus_revision="fixture-r1")


def test_readiness_failure_and_missing_revision_fail_closed() -> None:
    needs_review = parse("<p>Điều 1. A</p><p>Điều 1. B</p>")
    with pytest.raises(ChunkingError, match="duplicate_article_number_within_scope"):
        LegalChunker().chunk(needs_review, corpus_revision="fixture-r1")
    with pytest.raises(ChunkingError, match="CORPUS_REVISION_REQUIRED"):
        LegalChunker().chunk(parse("<p>Điều 1. A</p>"))


def test_empty_source_and_corrupt_ast_edges_are_rejected() -> None:
    empty = parse("")
    with pytest.raises(ChunkingError):
        LegalChunker().chunk(empty, corpus_revision="fixture-r1")

    document = parse("<p>Điều 1. A</p><p>1. B</p>")
    article, clause = document.nodes
    invalid_documents = [
        document.model_copy(
            update={"nodes": [article, clause.model_copy(update={"parent_id": "missing"})],
                    "status": ParserStatus.ACCEPTED_FOR_CHUNKING, "issues": []}
        ),
        document.model_copy(
            update={"nodes": [article.model_copy(update={"parent_id": clause.node_id}),
                               clause.model_copy(update={"parent_id": article.node_id})],
                    "status": ParserStatus.ACCEPTED_FOR_CHUNKING, "issues": []}
        ),
        document.model_copy(
            update={"nodes": [article, clause.model_copy(update={"node_id": article.node_id})],
                    "status": ParserStatus.ACCEPTED_FOR_CHUNKING, "issues": []}
        ),
        document.model_copy(
            update={"nodes": [article, clause.model_copy(update={"source_block_indices": [99]})],
                    "status": ParserStatus.ACCEPTED_FOR_CHUNKING, "issues": []}
        ),
        document.model_copy(
            update={"nodes": [article.model_copy(update={"scope_id": "other"}), clause],
                    "status": ParserStatus.ACCEPTED_FOR_CHUNKING, "issues": []}
        ),
    ]
    for invalid in invalid_documents:
        with pytest.raises(ChunkingError):
            LegalChunker().chunk(invalid, corpus_revision="fixture-r1")


def test_chunk_ids_are_deterministic_and_revision_scoped() -> None:
    document = parse("<p>Điều 1. A</p><p>1. B</p>")
    chunker = LegalChunker()

    first = chunker.chunk(document, corpus_revision="r1")
    repeated = chunker.chunk(document, corpus_revision="r1")
    other_revision = chunker.chunk(document, corpus_revision="r2")

    assert [chunk.chunk_id for chunk in first.retrieval_chunks] == [chunk.chunk_id for chunk in repeated.retrieval_chunks]
    assert first.retrieval_chunks[0].chunk_id != other_revision.retrieval_chunks[0].chunk_id


def test_source_spans_reconstruct_every_source_block_once() -> None:
    document = parse(
        "<p>Điều 5. Nghĩa vụ</p><p>1. Điều kiện chung.</p>"
        "<p>a) Không được vi phạm.</p><p>2. Ngoại lệ sau.</p>"
    )
    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")
    owned = [index for chunk in result.retrieval_chunks for index in chunk.source_block_indices]

    assert sorted(owned) == list(range(len(document.blocks)))
    assert len(owned) == len(set(owned))
    for chunk in result.retrieval_chunks:
        for span in chunk.source_spans:
            assert document.canonical_text[span.start:span.end] == next(
                block.text for block in document.blocks if block.block_index == span.block_index
            )


def test_shared_article_context_is_provenanced_for_each_clause() -> None:
    document = parse(
        "<p>Điều 5. Nghĩa vụ</p><p>1. Bên thuê phải đáp ứng điều kiện A.</p>"
        "<p>2. Bên thuê phải đáp ứng điều kiện B.</p>"
    )

    result = LegalChunker().chunk(document, corpus_revision="fixture-r1")
    clauses = [chunk for chunk in result.retrieval_chunks if chunk.chunk_type is ChunkType.CLAUSE]

    assert len(clauses) == 2
    assert all("Điều 5. Nghĩa vụ" in chunk.retrieval_context for chunk in clauses)
    assert all(chunk.context_source_node_ids for chunk in clauses)
    assert all(chunk.context_source_block_indices == [0] for chunk in clauses)
    assert clauses[1].source_text == "2. Bên thuê phải đáp ứng điều kiện B."
    assert all(chunk.production_citation_eligible is False for chunk in clauses)
    assert all(chunk.embedding_eligibility is EmbeddingEligibility.NOT_ASSESSED for chunk in clauses)


class WordCountPreprocessor:
    model_revision = "a" * 40
    tokenizer_id = "test-tokenizer"
    segmenter_id = "test-segmenter"
    segmenter_version = "test-segmenter-v1"
    preprocessing_version = "test-preprocess-v1"

    def prepare_and_count(self, text: str) -> tuple[str, int]:
        return text, len(text.split())


def test_embedding_planner_splits_only_at_points_and_retains_clause_context() -> None:
    document = parse(
        "<p>Điều 5. Nghĩa vụ</p><p>1. Bên thuê phải thực hiện:</p>"
        "<p>a) Không được làm hành vi A trong thời hạn 30 ngày.</p>"
        "<p>b) Trừ trường hợp có văn bản đồng ý của bên cho thuê.</p>"
    )
    original = LegalChunker().chunk(document, corpus_revision="fixture-r1")
    planned = apply_embedding_plans(document, original, WordCountPreprocessor(), max_input_tokens=40)
    clause = next(chunk for chunk in planned.retrieval_chunks if chunk.chunk_type is ChunkType.CLAUSE)

    assert len(clause.embedding_segment_candidates) == 2
    assert clause.source_text == next(chunk for chunk in original.retrieval_chunks if chunk.chunk_type is ChunkType.CLAUSE).source_text
    assert [candidate.source_text for candidate in clause.embedding_segment_candidates] == [
        "a) Không được làm hành vi A trong thời hạn 30 ngày.",
        "b) Trừ trường hợp có văn bản đồng ý của bên cho thuê.",
    ]
    assert all("Bên thuê phải thực hiện" in candidate.context_text for candidate in clause.embedding_segment_candidates)
    assert all(candidate.token_count is not None and candidate.token_count <= 40 for candidate in clause.embedding_segment_candidates)
    assert all(candidate.token_count_status is TokenCountStatus.VERIFIED for candidate in clause.embedding_segment_candidates)
    assert clause.embedding_eligibility is EmbeddingEligibility.ELIGIBLE_FOR_EXPERIMENTAL_EMBEDDING
    assert clause.production_citation_eligible is False


def test_embedding_planner_does_not_fragment_oversized_clause_without_points() -> None:
    document = parse("<p>Điều 1. Nội dung</p><p>1. " + "Nội dung " * 40 + "</p>")
    original = LegalChunker().chunk(document, corpus_revision="fixture-r1")
    planned = apply_embedding_plans(document, original, WordCountPreprocessor(), max_input_tokens=10)

    clause = next(chunk for chunk in planned.retrieval_chunks if chunk.chunk_type is ChunkType.CLAUSE)
    assert clause.validation_status is ChunkValidationStatus.NEEDS_REVIEW
    assert "TOKEN_LIMIT_NO_SAFE_LEGAL_BOUNDARY" in clause.validation_codes
    assert clause.embedding_segment_candidates == []
    assert "Nội dung Nội dung" in clause.source_text
