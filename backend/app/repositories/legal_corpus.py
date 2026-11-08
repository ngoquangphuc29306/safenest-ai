"""Exact small-corpus retrieval through the DRAFT's verified-active view only.

No encoder, model download, public endpoint, ingest or automatic database execution.
Pipeline identity is supplied explicitly by trusted AI configuration after approval.
"""

import json
import math
import re
from dataclasses import dataclass
from hashlib import sha256

import httpx

from app.integrations.ai.provenance import ComponentMetadata, operation
from app.integrations.supabase.client import get_supabase_client
from app.schemas.legal_resolution import CorpusChunk

MODEL = "bkai-foundation-models/vietnamese-bi-encoder"
DIMENSION = 768
MAX_EXACT_ROWS = 1000


class LegalCorpusError(ValueError):
    """Safe trusted-pipeline failure; never includes returned rows or SDK details."""


@dataclass(frozen=True)
class EmbeddingPipeline:
    corpus_version: str
    model_revision: str
    preprocessing_version: str
    segmenter_id: str
    segmenter_version: str

    def __post_init__(self):
        if not re.fullmatch(r"[0-9a-f]{40}", self.model_revision):
            raise ValueError("A pinned revision is required")
        for value in (
            self.corpus_version,
            self.preprocessing_version,
            self.segmenter_id,
            self.segmenter_version,
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Pipeline identity must be explicit")


def unit_vector(value) -> tuple[float, ...]:
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, (list, tuple)) or len(value) != DIMENSION:
        raise ValueError("Expected 768 dimensions")
    if any(type(v) not in {int, float} or not math.isfinite(v) for v in value):
        raise ValueError("Vector components must be finite numbers")
    norm = math.sqrt(math.fsum(v * v for v in value))
    if abs(norm - 1) > 0.001:
        raise ValueError("Expected L2 normalized vector")
    return tuple(float(v) / norm for v in value)


class LegalCorpusRepository:
    def __init__(self, client=None):
        self.client = client

    def read_verified_chunks(self, pipeline: EmbeddingPipeline) -> tuple[CorpusChunk, ...]:
        """Bounded metadata lookup for Phase 1; no base grants, SQL or URL fetch.

        A complete response from this view does not prove embedding coverage. The
        resolver must compare against a separately approved corpus inventory.
        """
        with operation(ComponentMetadata(
            stage="retrieval", provider="postgresql", pipeline_version="legal-corpus-read-v1",
            corpus_version=pipeline.corpus_version, embedding_model=MODEL,
            embedding_revision=pipeline.model_revision, dimension=DIMENSION,
            preprocessing_version=pipeline.preprocessing_version,
            segmenter_id=pipeline.segmenter_id, segmenter_version=pipeline.segmenter_version,
        )):
            try:
                client = self.client if self.client is not None else get_supabase_client()
                query = client.table("legal_retrieval_embeddings").select(
                    ",".join(CorpusChunk.model_fields), count="exact"
                ).eq("embedding_model", MODEL)
                for field in (
                    "corpus_version", "model_revision", "preprocessing_version",
                    "segmenter_id", "segmenter_version",
                ):
                    query = query.eq(field, getattr(pipeline, field))
                response = query.order("legal_chunk_id").order("embedding_id").limit(
                    MAX_EXACT_ROWS + 1
                ).execute()
                if (
                    not isinstance(response.data, list) or type(response.count) is not int
                    or response.count != len(response.data) or response.count > MAX_EXACT_ROWS
                ):
                    raise LegalCorpusError("Incomplete bounded corpus response")
                rows = tuple(CorpusChunk.model_validate(row) for row in response.data)
                if len({row.legal_chunk_id for row in rows}) != len(rows):
                    raise LegalCorpusError("Ambiguous corpus chunk identity")
                for row in rows:
                    if any(getattr(row, field) != getattr(pipeline, field) for field in (
                        "corpus_version", "model_revision", "preprocessing_version",
                        "segmenter_id", "segmenter_version",
                    )) or row.content_sha256 != sha256(row.chunk_text.encode("utf-8")).hexdigest():
                        raise LegalCorpusError("Corpus snapshot or pipeline mismatch")
                return rows
            except httpx.TransportError:
                # Preserve the worker's existing bounded transient retry classification.
                raise httpx.TransportError("Legal corpus transport unavailable") from None
            except LegalCorpusError:
                raise
            except Exception:
                raise LegalCorpusError("Legal corpus lookup failed") from None

    def exact_cosine(self, embedding, pipeline: EmbeddingPipeline, *, top_k: int) -> list[dict]:
        # Describes the index pipeline used, never claims an encoder was invoked here.
        with operation(ComponentMetadata(
            stage="retrieval", provider="postgresql", pipeline_version="legal-exact-cosine-v1",
            corpus_version=pipeline.corpus_version, embedding_model=MODEL,
            embedding_revision=pipeline.model_revision, dimension=DIMENSION,
            preprocessing_version=pipeline.preprocessing_version,
            segmenter_id=pipeline.segmenter_id, segmenter_version=pipeline.segmenter_version,
        )):
            return self._exact_cosine(embedding, pipeline, top_k=top_k)

    def _exact_cosine(self, embedding, pipeline: EmbeddingPipeline, *, top_k: int) -> list[dict]:
        query_vector = unit_vector(embedding)
        if type(top_k) is not int or not 1 <= top_k <= MAX_EXACT_ROWS:
            raise ValueError("Invalid top-k")
        client = self.client if self.client is not None else get_supabase_client()
        query = (
            client.table("legal_retrieval_embeddings")
            .select(
                "legal_document_id,document_number,official_source_url,effective_from,effective_until,"
                "legal_chunk_id,article_number,clause_number,chunk_text,corpus_version,embedding,"
                "embedding_id,embedding_model,model_revision,preprocessing_version,segmenter_id,segmenter_version",
                count="exact",
            )
            .eq("embedding_model", MODEL)
        )
        for field in (
            "corpus_version",
            "model_revision",
            "preprocessing_version",
            "segmenter_id",
            "segmenter_version",
        ):
            query = query.eq(field, getattr(pipeline, field))
        response = (
            query.order("legal_chunk_id").order("embedding_id").limit(MAX_EXACT_ROWS + 1).execute()
        )
        rows = response.data
        if not isinstance(rows, list) or response.count != len(rows) or len(rows) > MAX_EXACT_ROWS:
            raise ValueError("Exact retrieval requires a complete bounded corpus response")
        result = []
        for row in rows:
            if row["embedding_model"] != MODEL or any(
                row[field] != getattr(pipeline, field)
                for field in (
                    "corpus_version",
                    "model_revision",
                    "preprocessing_version",
                    "segmenter_id",
                    "segmenter_version",
                )
            ):
                raise ValueError("Mismatched corpus pipeline")
            vector = unit_vector(row["embedding"])
            similarity = max(
                -1.0, min(1.0, math.fsum(a * b for a, b in zip(query_vector, vector, strict=True)))
            )
            # No vector or private reviewer/arbitrary metadata crosses this interface.
            result.append(
                {
                    key: row[key]
                    for key in (
                        "legal_document_id",
                        "document_number",
                        "official_source_url",
                        "effective_from",
                        "effective_until",
                        "legal_chunk_id",
                        "article_number",
                        "clause_number",
                        "chunk_text",
                        "corpus_version",
                    )
                }
                | {"cosine_similarity": similarity}
            )
        result.sort(key=lambda row: (-row["cosine_similarity"], row["legal_chunk_id"]))
        return result[:top_k]
