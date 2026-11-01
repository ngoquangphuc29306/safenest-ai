"""Versioned storage and bounded ingestion contracts, independent of HTTP APIs."""

from __future__ import annotations

import hashlib
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, model_validator

from app.schemas.gemini_embedding import LegalEmbeddingInput
from app.schemas.legal_activation import payload_hash
from app.schemas.legal_chunker import MarkdownLegalChunk, ParentContext

STORAGE_VERSION = "legal-rag-storage-v1"


class VectorNamespace(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    storage_version: Literal["legal-rag-storage-v1"] = STORAGE_VERSION
    dataset_kind: Literal["corpus", "synthetic"] = "corpus"
    model_id: str
    model_revision: str | None = None
    output_dimensionality: Literal[768] = 768
    input_policy_version: str
    eligibility_policy_version: str
    embedding_generation: str = Field(min_length=1)
    corpus_snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    input_set_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    approval_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    usable_input_tokens: int = Field(gt=0, le=8192)

    @property
    def namespace_id(self) -> str:
        return payload_hash(self.model_dump(mode="json"))


class IngestionItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    chunk: MarkdownLegalChunk
    request: LegalEmbeddingInput

    @model_validator(mode="after")
    def matching_source(self):
        decision = self.request.activation_decision
        if (
            decision is None or not decision.indexing_eligible
            or self.request.eligibility != "ELIGIBLE"
            or self.chunk.chunk_id != self.request.chunk_id
            or decision.chunk_payload_sha256 != payload_hash(self.chunk.model_dump(mode="json"))
        ):
            raise ValueError("ingestion item requires matching eligible source evidence")
        return self


def validate_stored_source(item: IngestionItem, document: dict, parent: ParentContext | None) -> None:
    """Source checks shared by ingestion and retrieval expansion."""
    request, chunk = item.request, item.chunk
    if document.get("document_id") != chunk.document_id or document.get("source_sha256") != chunk.source_sha256:
        raise ValueError("missing document version")
    source = document.get("canonical_text", "")
    if hashlib.sha256(source.encode()).hexdigest() != document.get("canonical_sha256"):
        raise ValueError("document canonical snapshot mismatch")
    if chunk.source_text != "\n\n".join(source[s.start:s.end] for s in chunk.source_spans):
        raise ValueError("chunk source fidelity mismatch")
    for fragment in request.generation_context:
        span = fragment.source_span
        if source[span.start:span.end] != fragment.text:
            raise ValueError("generation context fidelity mismatch")
    for node_id in chunk.source_node_ids:
        if document["node_index"].get(node_id, {}).get("scope_id") != chunk.scope_id:
            raise ValueError("invalid source-node reference")
    for node_id in [*chunk.context_parent_ids, *chunk.amendment_context_node_ids]:
        if node_id not in document["node_index"]:
            raise ValueError("invalid context-node reference")
    if chunk.parent_context_id:
        if parent is None or (
            parent.parent_context_id, parent.document_id, parent.source_sha256, parent.scope_id
        ) != (chunk.parent_context_id, chunk.document_id, chunk.source_sha256, chunk.scope_id):
            raise ValueError("invalid parent-context reference")
        fragments = {f.source_span.block_index: f for f in request.generation_context}
        if any(
            span.block_index not in fragments or fragments[span.block_index].source_span != span
            or fragments[span.block_index].scope_id != parent.scope_id for span in parent.source_spans
        ) or parent.source_text != "\n\n".join(fragments[s.block_index].text for s in parent.source_spans):
            raise ValueError("parent context does not match validated source fragments")


class IngestionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    namespace: VectorNamespace
    expected_host: str = Field(pattern=r"^[a-z0-9.-]+$")
    environment: Literal["development", "production"]
    documents: dict[str, dict]
    contexts: dict[str, ParentContext]
    items: list[IngestionItem]
    corpus_counts: dict[str, int]
    batch_size: int = Field(default=5, ge=1, le=20)
    max_api_requests: int = Field(gt=0)
    max_embedding_tokens: int = Field(gt=0)
    price_usd_per_million_tokens: float = Field(default=0.20, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_plan(self):
        ids = [item.chunk.chunk_id for item in self.items]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("ingestion plan requires unique nonempty items")
        for item in self.items:
            item = IngestionItem.model_validate(item.model_dump())
            request, chunk = item.request, item.chunk
            ns = self.namespace
            if (
                request.model_id != ns.model_id or request.model_revision != ns.model_revision
                or request.output_dimensionality != ns.output_dimensionality
                or request.input_policy_version != ns.input_policy_version
                or request.activation_decision.policy_version != ns.eligibility_policy_version
                or request.activation_decision.approval_sha256 != ns.approval_sha256
            ):
                raise ValueError("namespace/input version mismatch")
            validate_stored_source(item, self.documents.get(chunk.document_id, {}),
                                   self.contexts.get(chunk.parent_context_id) if chunk.parent_context_id else None)
        return self

    def manifest(self) -> dict:
        """No vectors or complete source text; this exact manifest is the execution boundary."""
        rows = []
        for item in self.items:
            c, r = item.chunk, item.request
            d = r.activation_decision
            rows.append({
                "chunk_id": c.chunk_id, "document_id": c.document_id,
                "source_path": c.source_path, "source_sha256": c.source_sha256,
                "source_spans": [s.model_dump() for s in c.source_spans],
                "scope_id": c.scope_id, "scope_category": c.scope_category,
                "chunk_type": c.chunk_type.value, "article_number": c.article_number,
                "clause_number": c.clause_number, "point_label": c.point_label,
                "embedding_text_sha256": r.embedding_text_sha256,
                "chunk_payload_sha256": d.chunk_payload_sha256,
                "context_sha256": d.context_sha256,
                "estimated_tokens_bytes_div_4": (len(r.embedding_text.encode()) + 3) // 4,
                "token_count_status": "TOKEN_COUNT_UNVERIFIED",
                "parent_context_id": c.parent_context_id,
                "requires_parent_expansion": d.requires_parent_expansion,
                "requires_amendment_context": d.requires_amendment_context,
                "review_required": d.review_required, "review_flags": d.review_flags,
                "independent_citation_eligible": d.independent_citation_eligible,
                "amendment_roles": c.amendment_roles,
            })
        return {
            "namespace_id": self.namespace.namespace_id,
            "namespace": self.namespace.model_dump(mode="json"),
            "destination": {"host": self.expected_host, "environment": self.environment},
            "batch_size": self.batch_size, "max_api_requests": self.max_api_requests,
            "max_embedding_tokens": self.max_embedding_tokens,
            "price_usd_per_million_tokens": self.price_usd_per_million_tokens,
            "document_payload_sha256": {d: payload_hash(p) for d, p in sorted(self.documents.items())},
            "context_payload_sha256": {c: payload_hash(p.model_dump(mode="json")) for c, p in sorted(self.contexts.items())},
            "items": rows,
        }

    @property
    def manifest_sha256(self) -> str:
        return payload_hash(self.manifest())

    @property
    def run_id(self) -> str:
        return self.manifest_sha256


class VectorSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    namespace: VectorNamespace
    vector: list[StrictFloat]
    limit: int = Field(default=10, ge=1, le=100)
    document_id: str | None = None
    scope_category: Literal["document", "appendix", "amendment_quote"] | None = None
    approximate: bool = False

    @model_validator(mode="after")
    def valid_vector(self):
        validate_vector(self.vector)
        return self


def validate_vector(vector: list[float]) -> None:
    if len(vector) != 768 or any(isinstance(x, bool) or not math.isfinite(x) for x in vector):
        raise ValueError("vector must contain 768 finite components")
    if not any(x != 0 for x in vector):
        raise ValueError("zero vector is not searchable with cosine distance")
