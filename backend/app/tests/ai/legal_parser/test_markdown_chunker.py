"""Source-bound Markdown chunking and fail-closed invariants."""

from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.legal_chunker import MarkdownChunkingPolicy, MarkdownChunkingResult
from app.services.legal_chunker import ChunkingError, LegalChunker
from app.services.legal_markdown_chunker import chunk_markdown, validate_markdown_chunks
from app.services.legal_markdown_parser import LegalMarkdownParser


def parse(body):
    return LegalMarkdownParser().parse_text(
        ("---\ndocument_number: TEST\ningest: true\n---\n" + body).encode(),
        document_id="test",
        source_path="test.md",
    )


def test_short_article_and_public_dispatch():
    doc = parse("### Điều 1. Nghĩa vụ\n\nKhông trả quá 5.000.000 đồng trước ngày 01/01/2027.\n")
    result = LegalChunker().chunk(doc, corpus_revision="test")
    assert len(result.retrieval_chunks) == 1
    assert (
        result.retrieval_chunks[0].source_text
        == "### Điều 1. Nghĩa vụ\n\nKhông trả quá 5.000.000 đồng trước ngày 01/01/2027."
    )
    assert result.retrieval_chunks[0].article_number == "1"


def test_long_clause_points_context_exception_and_determinism():
    doc = parse(
        "### Điều 1. Quyền\n\n1. Bên thuê có các quyền sau:\n\na) Không thanh toán quá 5.000.000 đồng.\n\nb) Yêu cầu sửa chữa trước ngày 01/01/2027.\n\n2. Trừ trường hợp có thỏa thuận khác.\n\n### Điều 2. Khác\n\n1. Không liên quan.\n"
    )
    policy = MarkdownChunkingPolicy(
        min_tokens=1, target_tokens=2, soft_max_tokens=3, hard_max_tokens=4
    )
    result = chunk_markdown(doc, corpus_revision="test", policy=policy)
    point = next(c for c in result.retrieval_chunks if c.point_label == "a")
    assert point.article_number == "1"
    assert point.clause_number == "1"
    assert point.point_label == "a"
    assert "Bên thuê có các quyền sau" in point.retrieval_context
    parent = next(
        p for p in result.parent_contexts if p.parent_context_id == point.parent_context_id
    )
    assert "Trừ trường hợp" in parent.source_text
    assert "Không liên quan" not in parent.source_text
    assert point.validation_status.value == "needs_review"
    assert result == chunk_markdown(doc, corpus_revision="test", policy=policy)
    assert MarkdownChunkingResult.model_validate_json(result.model_dump_json()) == result
    assert not validate_markdown_chunks(doc, result)


@pytest.mark.parametrize(
    "defect", ["parent", "cycle", "duplicate", "span", "block", "scope", "eligibility", "hash"]
)
def test_malformed_input_fails_closed(defect):
    doc = parse("### Điều 1. Tên\n\n1. Không được bỏ nội dung.\n")
    if defect == "parent":
        doc.nodes[-1].parent_id = "missing"
    if defect == "cycle":
        doc.nodes[0].parent_id = doc.nodes[-1].node_id
    if defect == "duplicate":
        doc.nodes.append(doc.nodes[-1])
    if defect == "span":
        doc.nodes[-1].canonical_text_span = (0, 1)
    if defect == "block":
        doc.blocks.pop()
    if defect == "scope":
        doc.nodes[-1].scope_id = "missing"
    if defect == "eligibility":
        doc.node_eligibility.clear()
    if defect == "hash":
        doc.canonical_text_sha256 = "0" * 64
    with pytest.raises(ChunkingError):
        chunk_markdown(doc, corpus_revision="test")


def test_policy_rejects_contradiction():
    with pytest.raises(ValidationError):
        MarkdownChunkingPolicy(target_tokens=1000)


def test_full_corpus_scope_source_amendments_and_tables():
    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not corpus.exists():
        pytest.skip("requires legal corpus sources, excluded from clean MVP PR")
    report = LegalMarkdownParser().parse_corpus(corpus)
    assert len(report.documents) == 20
    roles = set()
    scope_types = set()
    for doc in report.documents:
        result = chunk_markdown(doc, corpus_revision="test")
        assert not validate_markdown_chunks(doc, result)
        ownership = Counter(i for c in result.retrieval_chunks for i in c.source_block_indices)
        assert ownership == Counter({b.block_index: 1 for b in doc.blocks})
        for c in result.retrieval_chunks:
            assert c.retrieval_eligibility == "EXCLUDED_FROM_RETRIEVAL"
            assert c.token_count_status.value == "TOKEN_COUNT_UNVERIFIED"
            roles.update(c.amendment_roles)
            scope_types.add(c.scope_category)
            if c.table_rows:
                assert "TABLE_CONTEXT_REVIEW" in c.validation_codes
    assert roles == {"amendment_instruction", "quoted_provision"}
    assert scope_types == {"document", "appendix", "amendment_quote"}


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("source_text", "invented law", "SOURCE_FIDELITY"),
        ("retrieval_context", "invented context", "CONTEXT_TEXT_MISMATCH"),
        ("parent_context_id", "missing", "INVALID_PARENT_CONTEXT"),
    ],
)
def test_export_validator_catches_tampered_artifacts(field, value, code):
    doc = parse("### Điều 1. Tên\n\n1. Không được bỏ nội dung.\n")
    result = chunk_markdown(doc, corpus_revision="test")
    bad = result.model_copy(
        update={"retrieval_chunks": [result.retrieval_chunks[0].model_copy(update={field: value})]}
    )
    assert code in validate_markdown_chunks(doc, bad)


def test_table_structure_retained_and_context_review_required():
    doc = parse("### Điều 1. Mức giá\n\n| Loại | Số tiền |\n| --- | --- |\n| A | 5.000 đồng |\n")
    result = chunk_markdown(doc, corpus_revision="test")
    chunk = next(c for c in result.retrieval_chunks if c.table_source_blocks)
    table = chunk.table_source_blocks[0]
    assert table.table_rows == next(b.table_rows for b in doc.blocks if b.table_rows)
    assert "5.000 đồng" in chunk.source_text
    assert "TABLE_CONTEXT_REVIEW" in chunk.validation_codes


def test_policy_and_revision_change_identity_without_changing_source():
    doc = parse("### Điều 1. Tên\n\n1. Không thay đổi.\n")
    a = chunk_markdown(doc, corpus_revision="a")
    b = chunk_markdown(doc, corpus_revision="b")
    assert a.retrieval_chunks[0].chunk_id != b.retrieval_chunks[0].chunk_id
    assert a.retrieval_chunks[0].source_text == b.retrieval_chunks[0].source_text
