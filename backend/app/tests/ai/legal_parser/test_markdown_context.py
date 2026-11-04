"""Source-bound context assembly, without granting retrieval or legal approval."""

from pathlib import Path

import pytest

from app.services.legal_chunker import ChunkingError
from app.services.legal_markdown_chunker import chunk_markdown
from app.services.legal_markdown_context import assemble_context
from app.services.legal_markdown_parser import LegalMarkdownParser


def test_corpus_context_contains_parent_exceptions_and_quote_instruction():
    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not corpus.exists():
        pytest.skip("requires legal corpus sources, excluded from clean MVP PR")
    quote_count = 0
    for doc in LegalMarkdownParser().parse_corpus(corpus).documents:
        result = chunk_markdown(doc, corpus_revision="test")
        nodes = {n.node_id: n for n in doc.nodes}
        parents = {p.parent_context_id: p for p in result.parent_contexts}
        for chunk in result.retrieval_chunks:
            fragments = assemble_context(doc, result, chunk.chunk_id)
            indices = [f.span.block_index for f in fragments]
            assert len(indices) == len(set(indices))
            assert indices == sorted(indices)
            assert set(chunk.source_block_indices) <= set(indices)
            assert all(doc.canonical_text[f.span.start:f.span.end] == f.text for f in fragments)
            if chunk.parent_context_id:
                assert chunk.parent_expansion_required
                assert set(parents[chunk.parent_context_id].source_block_indices) <= set(indices)
            if chunk.scope_category == "amendment_quote":
                quote_count += 1
                assert chunk.amendment_context_node_ids
                for nid in chunk.amendment_context_node_ids:
                    assert nodes[nid].scope_id != chunk.scope_id
                    assert set(nodes[nid].source_block_indices) <= set(indices)
            assert not chunk.production_citation_eligible
            assert chunk.retrieval_eligibility == "EXCLUDED_FROM_RETRIEVAL"
    assert quote_count == 279


def test_context_rejects_wrong_snapshot_and_unknown_chunk():
    doc = LegalMarkdownParser().parse_text(
        "---\ndocument_number: TEST\ningest: true\n---\n### Điều 1. Phạm vi\n\nKhông thay đổi nội dung.\n".encode(),
        document_id="TEST", source_path="test.md",
    )
    result = chunk_markdown(doc, corpus_revision="test")
    with pytest.raises(ChunkingError):
        assemble_context(doc, result, "missing")
    bad = result.model_copy(update={"source_sha256": "0" * 64})
    with pytest.raises(ChunkingError):
        assemble_context(doc, bad, result.retrieval_chunks[0].chunk_id)
