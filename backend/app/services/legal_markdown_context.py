"""Assemble source-linked context; this does not authorize retrieval or citations."""

from dataclasses import dataclass

from app.schemas.legal_chunker import MarkdownChunkingResult, SourceSpan
from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.services.legal_chunker import ChunkingError


@dataclass(frozen=True)
class ContextFragment:
    document_id: str
    source_sha256: str
    scope_id: str
    span: SourceSpan
    text: str


def assemble_context(
    document: ParsedMarkdownLegalDocument,
    result: MarkdownChunkingResult,
    chunk_id: str,
) -> list[ContextFragment]:
    """Deduplicate by source identity, retaining boundaries between scopes/fragments."""
    if (
        result.document_id != document.source.document_id
        or result.source_sha256 != document.source.source_sha256
    ):
        raise ChunkingError(["CONTEXT_SNAPSHOT_MISMATCH"])
    chunk = next((c for c in result.retrieval_chunks if c.chunk_id == chunk_id), None)
    if chunk is None:
        raise ChunkingError(["UNKNOWN_CONTEXT_CHUNK"])
    if chunk.document_id != result.document_id or chunk.source_sha256 != result.source_sha256:
        raise ChunkingError(["CONTEXT_SNAPSHOT_MISMATCH"])
    nodes = {n.node_id: n for n in document.nodes}
    if any(nid not in nodes or nodes[nid].scope_id != chunk.scope_id for nid in chunk.source_node_ids):
        raise ChunkingError(["INVALID_CONTEXT_SOURCE_NODE"])
    expected_indices = sorted(i for nid in chunk.source_node_ids for i in nodes[nid].source_block_indices)
    if expected_indices != chunk.source_block_indices:
        raise ChunkingError(["CONTEXT_SOURCE_OWNERSHIP"])
    indices = set(chunk.source_block_indices) | set(chunk.context_source_block_indices)
    if chunk.parent_context_id:
        parent = next(
            (p for p in result.parent_contexts if p.parent_context_id == chunk.parent_context_id),
            None,
        )
        if (
            not parent or parent.scope_id != chunk.scope_id
            or parent.source_sha256 != result.source_sha256
            or parent.document_id != result.document_id
        ):
            raise ChunkingError(["MISSING_REQUIRED_PARENT_CONTEXT"])
        indices.update(parent.source_block_indices)
    if chunk.scope_category == "amendment_quote" and not chunk.amendment_context_node_ids:
        raise ChunkingError(["MISSING_AMENDMENT_SOURCE_CONTEXT"])
    for nid in chunk.amendment_context_node_ids:
        if nid not in nodes:
            raise ChunkingError(["DANGLING_AMENDMENT_CONTEXT"])
        indices.update(nodes[nid].source_block_indices)
    blocks = {b.block_index: b for b in document.blocks}
    owners = {i: n for n in document.nodes for i in n.source_block_indices}
    fragments = []
    for index in sorted(indices):
        if index not in blocks or index not in owners:
            raise ChunkingError(["MISSING_CONTEXT_SOURCE_BLOCK"])
        block = blocks[index]
        start, end = block.canonical_text_span
        if document.canonical_text[start:end] != block.text:
            raise ChunkingError(["CONTEXT_SOURCE_FIDELITY"])
        fragments.append(ContextFragment(
            document_id=document.source.document_id,
            source_sha256=document.source.source_sha256,
            scope_id=owners[index].scope_id,
            span=SourceSpan(block_index=index, start=start, end=end),
            text=block.text,
        ))
    return fragments
