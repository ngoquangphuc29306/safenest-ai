"""Offline contract tests for Gemini embedding input preparation."""

import hashlib

from app.schemas.legal_chunker import MarkdownChunkingPolicy
from app.services.legal_embedding_input import (
    GEMINI_EMBEDDING_INPUT_POLICY_VERSION,
    build_document_embedding_input,
    build_query_embedding_text,
)
from app.services.legal_markdown_chunker import chunk_markdown
from app.services.legal_markdown_parser import LegalMarkdownParser


def parse(body: str):
    raw = (
        "---\ndocument_number: TEST/2026/NĐ-CP\ntitle: Quy định thử nghiệm\n"
        "document_type: Nghị định\ningest: true\n---\n" + body
    ).encode()
    return LegalMarkdownParser().parse_text(
        raw, document_id="test-doc", source_path="source/test.md"
    )


def test_document_input_is_deterministic_and_traceable():
    doc = parse(
        "## Chương I\n\n### Điều 1. Nghĩa vụ\n\n"
        "1. Bên thuê phải thực hiện nghĩa vụ sau:\n\n"
        "a) Không trả chậm quá 5.000.000 đồng trước ngày 01/01/2027.\n"
    )
    chunking = chunk_markdown(
        doc,
        corpus_revision="corpus-test",
        policy=MarkdownChunkingPolicy(target_tokens=1, soft_max_tokens=10, hard_max_tokens=900, min_tokens=0),
    )
    chunk = next(c for c in chunking.retrieval_chunks if c.point_label == "a")

    first = build_document_embedding_input(doc, chunking, chunk.chunk_id)
    second = build_document_embedding_input(doc, chunking, chunk.chunk_id)

    assert first == second
    assert first.source_text == chunk.source_text
    assert first.source_spans == chunk.source_spans
    assert first.scope_category == chunk.scope_category
    assert first.chunk_type == chunk.chunk_type.value
    assert first.amendment_roles == chunk.amendment_roles
    assert first.chunk_id == chunk.chunk_id
    assert first.document_id == doc.source.document_id
    assert first.source_sha256 == doc.source.source_sha256
    assert first.embedding_text_sha256 == hashlib.sha256(
        first.embedding_text.encode("utf-8")
    ).hexdigest()
    assert first.input_policy_version == GEMINI_EMBEDDING_INPUT_POLICY_VERSION
    assert "Điều 1" in first.embedding_text
    assert "Khoản 1" in first.embedding_text
    assert "1. Bên thuê phải thực hiện nghĩa vụ sau:" in first.embedding_text
    assert chunk.source_text in first.embedding_text
    assert first.generation_context
    assert first.retrieval_eligibility == "EXCLUDED_FROM_RETRIEVAL"
    assert first.eligibility == "BLOCKED"


def test_query_format_matches_gemini_embedding_2_search_instruction():
    assert build_query_embedding_text("Ai chịu tiền sửa chữa?") == (
        "task: search result | query: Ai chịu tiền sửa chữa?"
    )


def test_quoted_provision_is_explicit_and_context_keeps_instruction_separate():
    doc = parse(
        "### Điều 5. Sửa đổi, bổ sung Điều 9\n\n"
        "“Điều 9. Nghĩa vụ\n\n1. Bên thuê không được tự ý thay đổi kết cấu nhà.”\n"
    )
    chunking = chunk_markdown(
        doc,
        corpus_revision="corpus-test",
        policy=MarkdownChunkingPolicy(target_tokens=1, soft_max_tokens=10, hard_max_tokens=900, min_tokens=0),
    )
    quote = next(c for c in chunking.retrieval_chunks if c.scope_category == "amendment_quote")

    prepared = build_document_embedding_input(doc, chunking, quote.chunk_id)
    quote_fragments = [f for f in prepared.generation_context if f.scope_id == quote.scope_id]
    instruction_fragments = [f for f in prepared.generation_context if f.scope_id != quote.scope_id]

    assert "quoted provision" in prepared.embedding_text.lower()
    assert "not consolidated law" in prepared.embedding_text.lower()
    assert instruction_fragments
    assert quote_fragments
    assert all(f.document_id == doc.source.document_id for f in prepared.generation_context)
    assert "Sửa đổi, bổ sung Điều 9" not in prepared.source_text
    assert prepared.eligibility == "BLOCKED"
    assert "LEGAL_EFFECT_UNVERIFIED" in prepared.block_reasons
    assert prepared.scope_category == "amendment_quote"


def test_input_does_not_embed_full_parent_article():
    doc = parse(
        "### Điều 1. Nghĩa vụ\n\n"
        "1. Bên thuê có trách nhiệm sau đây:\n\n"
        "a) Thanh toán tiền thuê đúng hạn.\n\n"
        "2. Bên cho thuê có trách nhiệm bảo trì nhà.\n"
    )
    chunking = chunk_markdown(
        doc,
        corpus_revision="corpus-test",
        policy=MarkdownChunkingPolicy(target_tokens=1, soft_max_tokens=10, hard_max_tokens=900, min_tokens=0),
    )
    point = next(c for c in chunking.retrieval_chunks if c.point_label == "a")

    prepared = build_document_embedding_input(doc, chunking, point.chunk_id)
    assert "Điều 1 — Nghĩa vụ" in prepared.embedding_text
    assert "Bên cho thuê có trách nhiệm bảo trì nhà" not in prepared.embedding_text
    assert prepared.generation_context


def test_wrong_snapshot_and_unknown_chunk_fail_closed():
    doc = parse("### Điều 1. Nghĩa vụ\n\n1. Không trả chậm.\n")
    chunking = chunk_markdown(doc, corpus_revision="corpus-test")

    try:
        build_document_embedding_input(doc, chunking, "missing")
    except ValueError as exc:
        assert "UNKNOWN" in str(exc)
    else:
        raise AssertionError("unknown chunk must fail closed")

    changed = chunking.model_copy(update={"source_sha256": "0" * 64})
    try:
        build_document_embedding_input(doc, changed, chunking.retrieval_chunks[0].chunk_id)
    except ValueError as exc:
        assert "SNAPSHOT" in str(exc)
    else:
        raise AssertionError("wrong snapshot must fail closed")


def test_policy_limits_are_configuration_not_hidden_chunker_defaults():
    policy = MarkdownChunkingPolicy(target_tokens=400, soft_max_tokens=600, hard_max_tokens=900)
    doc = parse("### Điều 1. Nghĩa vụ\n\n1. Không trả chậm.\n")
    result = chunk_markdown(doc, corpus_revision="corpus-test", policy=policy)
    assert result.policy == policy


def test_retrieval_exclusion_cannot_be_escalated_by_embedding_preparation():
    doc = parse("### Điều 1. Nghĩa vụ\n\n1. Thanh toán đúng hạn.\n")
    result = chunk_markdown(doc, corpus_revision="corpus-test")
    chunk = result.retrieval_chunks[0]

    prepared = build_document_embedding_input(doc, result, chunk.chunk_id)

    assert chunk.retrieval_eligibility == "EXCLUDED_FROM_RETRIEVAL"
    assert prepared.retrieval_eligibility == "EXCLUDED_FROM_RETRIEVAL"
    assert prepared.eligibility == "BLOCKED"
    assert "RETRIEVAL_ELIGIBILITY_EXCLUDED" in prepared.block_reasons
