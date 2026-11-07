"""Internal corpus evidence. None of these models are HTTP or LLM output schemas."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from app.schemas.reviews import LegalReference

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Nonblank = Annotated[StrictStr, Field(min_length=1, pattern=r"\S")]


class InternalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievalRequest(InternalModel):
    # Supplied by report assembly, never selected by an LLM or HTTP client.
    corpus_version: Nonblank
    search_hints: tuple[StrictStr, ...]


class RetrievalCandidate(InternalModel):
    # Repository-produced locator ONLY. It must be rehydrated before citation admission.
    legal_chunk_id: UUID


class CorpusChunk(InternalModel):
    """Selected columns from the owner-access verified_active view, not a base table."""

    legal_document_id: UUID
    document_number: Nonblank
    issuing_authority: Nonblank
    official_source_url: Nonblank
    source_sha256: Hash
    effective_from: date | None
    effective_until: date | None
    legal_chunk_id: UUID
    chunk_index: Annotated[StrictInt, Field(ge=0)]
    article_number: Nonblank | None
    clause_number: Nonblank | None
    chunk_text: Nonblank
    content_sha256: Hash
    corpus_version: Nonblank
    embedding_id: UUID
    embedding_model: Literal["bkai-foundation-models/vietnamese-bi-encoder"]
    model_revision: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    preprocessing_version: Nonblank
    segmenter_id: Nonblank
    segmenter_version: Nonblank


class ReviewedChunk(InternalModel):
    legal_chunk_id: UUID
    chunk_index: Annotated[StrictInt, Field(ge=0)]
    content_sha256: Hash
    article_number: Nonblank
    clause_number: Nonblank | None


class ReviewedCitation(InternalModel):
    """Explicit trusted curation input, NEVER constructed from generated candidates.

    Complete context (including exceptions) and source authenticity require external
    reviewer approval. Hashes/labels alone cannot provide that approval.
    """

    legal_document_id: UUID
    document_number: Nonblank
    issuing_authority: Nonblank
    official_source_url: Nonblank
    source_sha256: Hash
    corpus_version: Nonblank
    article_number: Nonblank
    clause_number: Nonblank | None
    effective_from: date | None
    effective_until: date | None
    chunks: tuple[ReviewedChunk, ...] = Field(min_length=1)
    context_complete: bool = False


@dataclass(frozen=True)
class ResolutionResult:
    references: tuple[LegalReference, ...] = ()
    limitations: tuple[str, ...] = ()
    # Paired with references in their FINAL order, from the same admission pass.
    # Internal curation context, never serialized into the report/LLM schemas.
    reviewed_citations: tuple[ReviewedCitation, ...] = ()
