"""Pinned-model token counting and structure-aware embedding segment planning."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.schemas.legal_chunker import (
    ChunkingResult,
    ChunkType,
    ChunkValidationStatus,
    EmbeddingEligibility,
    EmbeddingSegmentCandidate,
    LegalChunk,
    SourceSpan,
    TokenCountStatus,
)
from app.schemas.legal_parser import LegalNode, LegalNodeKind, ParsedLegalDocument, SourceBlock

BKAI_MODEL_ID = "bkai-foundation-models/vietnamese-bi-encoder"
BKAI_MODEL_REVISION = "84f9d9ada0d1a3c37557398b9ae9fcedcdf40be0"
BKAI_MAX_INPUT_TOKENS = 256
WORD_SEGMENTER_ID = "pyvi.ViTokenizer"
WORD_SEGMENTER_VERSION = "pyvi-0.1.1"
PREPROCESSING_VERSION = "bkai-phobert-pyvi-v0.1"


class TextPreprocessor(Protocol):
    """A deterministic segmenter and tokenizer counter for one pinned model."""

    model_revision: str
    tokenizer_id: str
    segmenter_id: str
    segmenter_version: str
    preprocessing_version: str

    def prepare_and_count(self, text: str) -> tuple[str, int]:
        """Return the exact model input and token count including special tokens."""


class BkaiPhoBertPreprocessor:
    """Use the model revision's PhoBERT tokenizer with its documented PyVi segmenter."""

    def __init__(self, *, model_revision: str = BKAI_MODEL_REVISION) -> None:
        if not re.fullmatch(r"[a-f0-9]{40}", model_revision):
            raise ValueError("BKAI model revision must be a full lowercase 40-character commit SHA.")
        try:
            from pyvi import ViTokenizer
            from transformers import PhobertTokenizer
        except ImportError as exc:
            raise RuntimeError(
                "BKAI token counting requires the optional transformers and pyvi dependencies."
            ) from exc
        self.model_revision = model_revision
        self.tokenizer_id = BKAI_MODEL_ID
        self.segmenter_id = WORD_SEGMENTER_ID
        self.segmenter_version = WORD_SEGMENTER_VERSION
        self.preprocessing_version = PREPROCESSING_VERSION
        self._word_segment = ViTokenizer.tokenize
        self._tokenizer = PhobertTokenizer.from_pretrained(
            BKAI_MODEL_ID,
            revision=model_revision,
        )
        if type(self._tokenizer).__name__ != "PhobertTokenizer":
            raise RuntimeError("Loaded tokenizer class differs from the pinned BKAI tokenizer contract.")

    def prepare_and_count(self, text: str) -> tuple[str, int]:
        segmented = self._word_segment(text)
        encoded = self._tokenizer(
            segmented,
            add_special_tokens=True,
            truncation=False,
            padding=False,
        )
        return segmented, len(encoded["input_ids"])


@dataclass(frozen=True)
class ChunkEmbeddingPlan:
    chunk: LegalChunk
    candidates: tuple[EmbeddingSegmentCandidate, ...]
    issues: tuple[str, ...]


def apply_embedding_plans(
    document: ParsedLegalDocument,
    result: ChunkingResult,
    preprocessor: TextPreprocessor,
    *,
    max_input_tokens: int = BKAI_MAX_INPUT_TOKENS,
) -> ChunkingResult:
    if max_input_tokens < 1:
        raise ValueError("max_input_tokens must be positive.")
    plans = [
        plan_chunk_embedding(document, chunk, preprocessor, max_input_tokens=max_input_tokens)
        for chunk in result.retrieval_chunks
    ]
    chunks = [plan.chunk for plan in plans]
    needs_review = any(chunk.validation_status is ChunkValidationStatus.NEEDS_REVIEW for chunk in chunks)
    codes = sorted(set(result.validation_codes).union(issue for plan in plans for issue in plan.issues))
    return result.model_copy(
        update={
            "retrieval_chunks": chunks,
            "validation_status": ChunkValidationStatus.NEEDS_REVIEW if needs_review else result.validation_status,
            "validation_codes": codes,
        }
    )


def plan_chunk_embedding(
    document: ParsedLegalDocument,
    chunk: LegalChunk,
    preprocessor: TextPreprocessor,
    *,
    max_input_tokens: int = BKAI_MAX_INPUT_TOKENS,
) -> ChunkEmbeddingPlan:
    if chunk.chunk_type in {
        ChunkType.PREAMBLE,
        ChunkType.STRUCTURAL_CONTEXT,
        ChunkType.AMENDMENT_INSTRUCTION,
        ChunkType.QUOTED_PROVISION,
        ChunkType.UNRESOLVED,
    }:
        return ChunkEmbeddingPlan(chunk=chunk, candidates=(), issues=())
    if chunk.validation_status is not ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT:
        return _block_chunk(chunk, "CHUNK_REQUIRES_REVIEW")

    prepared, token_count = preprocessor.prepare_and_count(chunk.retrieval_text)
    if token_count <= max_input_tokens:
        candidate = _candidate(
            chunk,
            ordinal=0,
            text=prepared,
            source_text=chunk.source_text,
            context_text=chunk.retrieval_context,
            source_block_indices=chunk.source_block_indices,
            source_spans=chunk.source_spans,
            context_source_block_indices=chunk.context_source_block_indices,
            context_source_spans=chunk.context_source_spans,
            token_count=token_count,
            preprocessor=preprocessor,
        )
        updated = chunk.model_copy(
            update={
                "embedding_segment_candidates": [candidate],
                "embedding_eligibility": EmbeddingEligibility.ELIGIBLE_FOR_EXPERIMENTAL_EMBEDDING,
                "token_count_status": TokenCountStatus.VERIFIED,
            }
        )
        return ChunkEmbeddingPlan(chunk=updated, candidates=(candidate,), issues=())

    if chunk.chunk_type is not ChunkType.CLAUSE:
        return _block_chunk(chunk, "TOKEN_LIMIT_NO_SAFE_LEGAL_BOUNDARY")

    nodes = {node.node_id: node for node in document.nodes}
    members = [nodes[node_id] for node_id in chunk.source_node_ids if node_id in nodes]
    clauses = [node for node in members if node.kind is LegalNodeKind.CLAUSE]
    if len(clauses) != 1:
        return _block_chunk(chunk, "TOKEN_LIMIT_CLAUSE_BOUNDARY_UNRESOLVED")
    clause = clauses[0]
    point_nodes = sorted(
        (
            node for node in document.nodes
            if node.kind is LegalNodeKind.POINT
            and _has_ancestor(node, clause.node_id, nodes)
            and set(node.source_block_indices).issubset(chunk.source_block_indices)
        ),
        key=lambda node: (node.order, node.node_id),
    )
    if not point_nodes:
        return _block_chunk(chunk, "TOKEN_LIMIT_NO_SAFE_LEGAL_BOUNDARY")

    blocks = {block.block_index: block for block in document.blocks}
    article = next(
        (node for node in reversed(_ancestors(clause, nodes)) if node.kind is LegalNodeKind.ARTICLE),
        None,
    )
    context_nodes = [node for node in (article, clause) if node is not None]
    all_point_blocks = {index for point in point_nodes for index in point.source_block_indices}
    context_block_indices = sorted(
        {
            index
            for node in context_nodes
            for index in node.source_block_indices
            if index not in all_point_blocks
        }
    )
    context_parts = [chunk.retrieval_context] if chunk.retrieval_context else []
    context_parts.extend(
        node.raw_text
        for node in context_nodes
        if node.raw_text and not any(node.raw_text in existing for existing in context_parts)
    )
    context_text = "\n\n".join(context_parts)

    groups: list[list[LegalNode]] = []
    current: list[LegalNode] = []
    for point in point_nodes:
        trial = [*current, point]
        trial_text, _ = _point_source(trial, blocks)
        _, trial_count = preprocessor.prepare_and_count(_render(context_text, trial_text))
        if trial_count <= max_input_tokens:
            current = trial
            continue
        if not current:
            return _block_chunk(chunk, "POINT_WITH_REQUIRED_CONTEXT_EXCEEDS_TOKEN_LIMIT")
        groups.append(current)
        current = [point]
        single_text, _ = _point_source(current, blocks)
        _, single_count = preprocessor.prepare_and_count(_render(context_text, single_text))
        if single_count > max_input_tokens:
            return _block_chunk(chunk, "POINT_WITH_REQUIRED_CONTEXT_EXCEEDS_TOKEN_LIMIT")
    if current:
        groups.append(current)

    candidates: list[EmbeddingSegmentCandidate] = []
    for ordinal, group in enumerate(groups):
        source_text, source_indices = _point_source(group, blocks)
        rendered = _render(context_text, source_text)
        prepared, count = preprocessor.prepare_and_count(rendered)
        context_indices = [index for index in context_block_indices if index not in source_indices]
        candidates.append(
            _candidate(
                chunk,
                ordinal=ordinal,
                text=prepared,
                source_text=source_text,
                context_text=context_text,
                source_block_indices=source_indices,
                source_spans=[
                    SourceSpan(
                        block_index=index,
                        start=blocks[index].canonical_text_span[0],
                        end=blocks[index].canonical_text_span[1],
                    )
                    for index in source_indices
                ],
                token_count=count,
                preprocessor=preprocessor,
                context_source_block_indices=context_indices,
                context_source_spans=[
                    SourceSpan(
                        block_index=index,
                        start=blocks[index].canonical_text_span[0],
                        end=blocks[index].canonical_text_span[1],
                    )
                    for index in context_indices
                ],
            )
        )

    covered = [index for candidate in candidates for index in candidate.source_block_indices]
    expected = [index for point in point_nodes for index in point.source_block_indices]
    if sorted(covered) != sorted(expected):
        return _block_chunk(chunk, "POINT_SEGMENT_SOURCE_COVERAGE_MISMATCH")
    if any(candidate.token_count is None or candidate.token_count > max_input_tokens for candidate in candidates):
        return _block_chunk(chunk, "TOKEN_LIMIT_VERIFICATION_FAILED")

    updated = chunk.model_copy(
        update={
            "embedding_segment_candidates": candidates,
            "embedding_eligibility": EmbeddingEligibility.ELIGIBLE_FOR_EXPERIMENTAL_EMBEDDING,
            "token_count_status": TokenCountStatus.VERIFIED,
        }
    )
    return ChunkEmbeddingPlan(chunk=updated, candidates=tuple(candidates), issues=())


def _candidate(
    chunk: LegalChunk,
    *,
    ordinal: int,
    text: str,
    source_text: str,
    context_text: str,
    source_block_indices: list[int],
    source_spans: Sequence[SourceSpan],
    token_count: int,
    preprocessor: TextPreprocessor,
    context_source_block_indices: list[int] | None = None,
    context_source_spans: Sequence[SourceSpan] = (),
) -> EmbeddingSegmentCandidate:
    identity = {
        "chunk_id": chunk.chunk_id,
        "ordinal": ordinal,
        "source_blocks": source_block_indices,
        "preprocessing_version": preprocessor.preprocessing_version,
        "model_revision": preprocessor.model_revision,
    }
    segment_id = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return EmbeddingSegmentCandidate(
        segment_id=f"segment:{segment_id}",
        text=text,
        target_model_id=BKAI_MODEL_ID,
        model_revision=preprocessor.model_revision,
        tokenizer_id=preprocessor.tokenizer_id,
        tokenizer_revision=preprocessor.model_revision,
        segmenter_id=preprocessor.segmenter_id,
        segmenter_version=preprocessor.segmenter_version,
        preprocessing_version=preprocessor.preprocessing_version,
        preprocessing_status="APPLIED",
        segment_order=ordinal,
        source_text=source_text,
        context_text=context_text,
        source_block_indices=source_block_indices,
        source_spans=list(source_spans),
        context_source_block_indices=context_source_block_indices or [],
        context_source_spans=list(context_source_spans),
        token_count=token_count,
        token_count_status=TokenCountStatus.VERIFIED,
        eligibility=EmbeddingEligibility.ELIGIBLE_FOR_EXPERIMENTAL_EMBEDDING,
    )


def _block_chunk(chunk: LegalChunk, code: str) -> ChunkEmbeddingPlan:
    updated = chunk.model_copy(
        update={
            "embedding_segment_candidates": [],
            "embedding_eligibility": EmbeddingEligibility.NEEDS_REVIEW,
            "validation_status": ChunkValidationStatus.NEEDS_REVIEW,
            "validation_codes": sorted(set([*chunk.validation_codes, code])),
        }
    )
    return ChunkEmbeddingPlan(chunk=updated, candidates=(), issues=(code,))


def _render(context: str, source: str) -> str:
    prefix = f"[CONTEXT]\n{context}\n" if context else ""
    return f"{prefix}[SOURCE]\n{source}"


def _point_source(points: Sequence[LegalNode], blocks: dict[int, SourceBlock]) -> tuple[str, list[int]]:
    indexes = sorted({index for point in points for index in point.source_block_indices})
    return "\n\n".join(blocks[index].text for index in indexes), indexes


def _ancestors(node: LegalNode, nodes: dict[str, LegalNode]) -> list[LegalNode]:
    result: list[LegalNode] = []
    parent_id = node.parent_id
    while parent_id is not None:
        parent = nodes.get(parent_id)
        if parent is None:
            return []
        result.append(parent)
        parent_id = parent.parent_id
    return list(reversed(result))


def _has_ancestor(node: LegalNode, ancestor_id: str, nodes: dict[str, LegalNode]) -> bool:
    return any(parent.node_id == ancestor_id for parent in _ancestors(node, nodes))
