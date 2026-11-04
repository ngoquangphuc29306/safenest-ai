"""Deterministic Gemini Embedding 2 input formatting for legal chunks."""

from __future__ import annotations

import hashlib

from app.core.config import GeminiEmbeddingSettings
from app.schemas.gemini_embedding import GenerationContextFragment, LegalEmbeddingInput
from app.schemas.legal_activation import DocumentActivation
from app.schemas.legal_chunker import MarkdownChunkingResult
from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.services.legal_chunker import ChunkingError
from app.services.legal_corpus_activation import context_hash, payload_hash
from app.services.legal_markdown_context import assemble_context

GEMINI_EMBEDDING_INPUT_POLICY_VERSION = "gemini-embedding-2-retrieval-v1"
_STRUCTURAL_CHUNKER_VERSION = "legal-markdown-chunker-v0.1.1"
_SERIALIZER_VERSION = "legal-markdown-source-blocks-v2"


def build_query_embedding_text(query: str) -> str:
    """Gemini Embedding 2 asymmetric search query format from Google's guidance."""
    normalized = query.strip()
    if not normalized:
        raise ValueError("query must not be empty")
    return f"task: search result | query: {normalized}"


def build_document_embedding_input(
    document: ParsedMarkdownLegalDocument,
    chunking: MarkdownChunkingResult,
    chunk_id: str,
    *,
    settings: GeminiEmbeddingSettings | None = None,
    max_parent_lead_in_characters: int = 600,
    activation: DocumentActivation | None = None,
) -> LegalEmbeddingInput:
    """Build source text, concise embedding text and full expandable evidence separately."""
    settings = settings or GeminiEmbeddingSettings()
    if max_parent_lead_in_characters < 0:
        raise ValueError("max_parent_lead_in_characters must be non-negative")
    if (
        chunking.document_id != document.source.document_id
        or chunking.source_sha256 != document.source.source_sha256
    ):
        raise ChunkingError(["EMBEDDING_SOURCE_SNAPSHOT_MISMATCH"])
    if chunking.chunker_version != _STRUCTURAL_CHUNKER_VERSION:
        raise ChunkingError(["UNSUPPORTED_CHUNKER_VERSION"])
    if document.serializer_version != _SERIALIZER_VERSION:
        raise ChunkingError(["UNSUPPORTED_SERIALIZER_VERSION"])
    chunk = next((item for item in chunking.retrieval_chunks if item.chunk_id == chunk_id), None)
    if chunk is None:
        raise ChunkingError(["UNKNOWN_EMBEDDING_CHUNK"])
    if chunk.source_sha256 != document.source.source_sha256 or not chunk.source_text:
        raise ChunkingError(["EMBEDDING_CHUNK_SOURCE_MISMATCH"])

    context_fragments = assemble_context(document, chunking, chunk_id)
    generated_context = [
        GenerationContextFragment(
            document_id=fragment.document_id,
            source_sha256=fragment.source_sha256,
            scope_id=fragment.scope_id,
            source_span=fragment.span,
            text=fragment.text,
        )
        for fragment in context_fragments
    ]
    blocks = {block.block_index: block for block in document.blocks}
    owners = {index: node for node in document.nodes for index in node.source_block_indices}
    parent_leadin = _short_parent_leadin(
        chunk, document, blocks, owners, max_parent_lead_in_characters
    )
    title = _document_title(document.document_metadata)
    identity = _legal_identity(chunk)
    body_parts = [identity]
    if parent_leadin:
        body_parts.append("Parent lead-in (source text): " + parent_leadin)
    if chunk.scope_category == "amendment_quote":
        body_parts.insert(0, "Source status: quoted provision; amendment search material, not consolidated law.")
    elif "amendment_instruction" in chunk.amendment_roles or chunk.chunk_type.value == "amendment_instruction":
        body_parts.insert(0, "Source status: amendment instruction; target resolution retained separately.")
    if chunk.scope_category == "appendix":
        body_parts.insert(0, "Scope: appendix.")
    body_parts.append(chunk.source_text)
    embedding_text = f"title: {title or 'none'} | text: " + "\n".join(body_parts)

    block_reasons = _eligibility_block_reasons(chunk)
    decision = None
    if activation is not None:
        decision = activation.decisions.get(chunk_id)
        if (
            activation.document_id != document.source.document_id
            or activation.source_sha256 != document.source.source_sha256
            or decision is None
            or decision.chunk_payload_sha256 != payload_hash(chunk.model_dump(mode="json"))
            or decision.context_sha256 != context_hash(context_fragments)
        ):
            raise ChunkingError(["ACTIVATION_EVIDENCE_MISMATCH"])
        block_reasons = list(decision.block_reasons)
    return LegalEmbeddingInput(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        source_sha256=chunk.source_sha256,
        scope_id=chunk.scope_id,
        source_spans=chunk.source_spans,
        source_text=chunk.source_text,
        embedding_text=embedding_text,
        embedding_text_sha256=hashlib.sha256(embedding_text.encode("utf-8")).hexdigest(),
        generation_context=generated_context,
        scope_category=chunk.scope_category,
        chunk_type=chunk.chunk_type.value,
        amendment_roles=chunk.amendment_roles,
        legal_treatment=chunk.legal_treatment,
        model_id=settings.model,
        model_revision=settings.model_revision,
        output_dimensionality=settings.output_dimensionality,
        input_policy_version=settings.input_policy_version,
        parser_version=chunk.parser_version,
        serializer_version=chunk.serializer_version,
        chunker_version=chunk.chunker_version,
        corpus_revision=chunk.corpus_revision,
        structural_eligibility=(
            "ELIGIBLE" if decision and decision.structural_status == "STRUCTURAL_ACCEPTED"
            else chunk.structural_eligibility
        ),
        legal_effect_verification=(decision.legal_verification_status if decision else chunk.legal_effect_verification),
        retrieval_eligibility=(decision.retrieval_eligibility if decision else chunk.retrieval_eligibility),
        activation_decision=decision,
        review_flags=list(chunk.validation_codes),
        block_reasons=block_reasons,
        eligibility="BLOCKED" if block_reasons else "ELIGIBLE",
    )


def _document_title(metadata: dict) -> str | None:
    document_number = metadata.get("document_number")
    title = metadata.get("title")
    parts = [str(value).strip() for value in (document_number, title) if value]
    return " — ".join(parts) or None


def _legal_identity(chunk) -> str:
    parts = []
    for item in chunk.hierarchy_path:
        label = _hierarchy_label(item.node_type, item.label, item.title)
        if label and label not in parts:
            parts.append(label)
    own_labels = []
    if chunk.article_number:
        own_labels.append(f"Điều {chunk.article_number}")
    if chunk.clause_number:
        own_labels.append(f"Khoản {chunk.clause_number}")
    if chunk.point_label:
        own_labels.append(f"Điểm {chunk.point_label}")
    for label in own_labels:
        if label not in parts:
            parts.append(label)
    return "Hierarchy: " + " > ".join(parts) if parts else "Hierarchy: unresolved"


def _hierarchy_label(node_type: str, label: str | None, title: str | None) -> str | None:
    prefixes = {
        "part": "Phần",
        "chapter": "Chương",
        "section": "Mục",
        "subsection": "Tiểu mục",
        "article": "Điều",
        "clause": "Khoản",
        "point": "Điểm",
        "appendix": "Phụ lục",
    }
    prefix = prefixes.get(node_type)
    identity = f"{prefix} {label}" if prefix and label else None
    if title:
        return f"{identity} — {title}" if identity else title
    return identity


def _short_parent_leadin(chunk, document, blocks: dict, owners: dict, max_characters: int) -> str:
    if not chunk.parent_node_id or max_characters == 0:
        return ""
    nodes = {node.node_id: node for node in document.nodes}
    parent = nodes.get(chunk.parent_node_id)
    if parent is None or parent.scope_id != chunk.scope_id:
        return ""
    ancestor_ids = {parent.node_id}
    current = parent
    while current.parent_id:
        current = nodes.get(current.parent_id)
        if current is None or current.scope_id != chunk.scope_id:
            break
        ancestor_ids.add(current.node_id)
    source_indices = set(chunk.source_block_indices)
    selected = []
    total = 0
    for index in sorted(chunk.context_source_block_indices):
        block = blocks.get(index)
        owner = owners.get(index)
        if (
            block is None
            or owner is None
            or owner.scope_id != chunk.scope_id
            or owner.node_id not in ancestor_ids
            or index in source_indices
        ):
            continue
        candidate = block.text.strip()
        if not candidate:
            continue
        added = len(candidate) + (2 if selected else 0)
        if total + added > max_characters:
            break
        selected.append(candidate)
        total += added
    return "\n\n".join(selected)


def _eligibility_block_reasons(chunk) -> list[str]:
    reasons = []
    if chunk.structural_eligibility != "ELIGIBLE":
        reasons.append("STRUCTURAL_REVIEW_REQUIRED")
    if chunk.validation_status.value != "valid_for_offline_experiment":
        reasons.append("CHUNK_VALIDATION_NOT_ACCEPTED")
    if chunk.embedding_eligibility.value != "eligible_for_experimental_embedding":
        reasons.append("EMBEDDING_ELIGIBILITY_NOT_GRANTED")
    if chunk.retrieval_eligibility != "ELIGIBLE":
        reasons.append("RETRIEVAL_ELIGIBILITY_EXCLUDED")
    if chunk.scope_category == "amendment_quote":
        reasons.append("QUOTED_PROVISION_NOT_CONSOLIDATED")
    if (
        chunk.chunk_type.value == "amendment_instruction"
        or "amendment_instruction" in chunk.amendment_roles
        or chunk.amendment_role == "instruction"
    ):
        reasons.append("AMENDMENT_INSTRUCTION_EXCLUDED")
    if chunk.chunk_type.value == "quoted_provision" or "quoted_provision" in chunk.amendment_roles:
        reasons.append("QUOTED_PROVISION_NOT_CONSOLIDATED")
    if chunk.validation_codes:
        reasons.append("CHUNK_HAS_REVIEW_FLAGS")
    if chunk.legal_effect_verification != "VERIFIED":
        reasons.append("LEGAL_EFFECT_UNVERIFIED")
    return sorted(set(reasons))
