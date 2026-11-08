"""Synthetic vectors and mocked SDK reads, no real encoder or pgvector database."""

import json

import httpx
import pytest
from supabase import ClientOptions, create_client

from app.repositories.legal_corpus import (
    MODEL,
    EmbeddingPipeline,
    LegalCorpusRepository,
    unit_vector,
)

PIPELINE = EmbeddingPipeline("demo", "a" * 40, "demo-v1", "demo-segmenter", "1")


def axis(position, sign=1):
    return [sign if n == position else 0 for n in range(768)]


def row(number, vector):
    return {
        "legal_document_id": f"97000000-0000-4000-8000-{number:012d}",
        "document_number": "[DEMO]",
        "official_source_url": "https://example.invalid/demo",
        "effective_from": None,
        "effective_until": None,
        "legal_chunk_id": f"98000000-0000-4000-8000-{number:012d}",
        "article_number": "1",
        "clause_number": None,
        "chunk_text": "[DEMO] synthetic public-law fixture",
        "corpus_version": "demo",
        "embedding": json.dumps(vector),
        "embedding_id": f"99000000-0000-4000-8000-{number:012d}",
        "embedding_model": MODEL,
        "model_revision": "a" * 40,
        "preprocessing_version": "demo-v1",
        "segmenter_id": "demo-segmenter",
        "segmenter_version": "1",
    }


def test_exact_cosine_order_and_pinned_view_query():
    rows = [row(3, axis(0, -1)), row(2, axis(1)), row(1, axis(0))]

    def handle(request):
        assert request.method == "GET" and request.url.path == "/rest/v1/legal_retrieval_embeddings"
        for field in (
            "corpus_version",
            "model_revision",
            "preprocessing_version",
            "segmenter_id",
            "segmenter_version",
        ):
            assert request.url.params[field] == "eq." + getattr(PIPELINE, field)
        assert request.url.params["embedding_model"] == "eq." + MODEL
        return httpx.Response(200, json=rows, headers={"content-range": "*/3"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        client = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http, auto_refresh_token=False, persist_session=False
            ),
        )
        result = LegalCorpusRepository(client).exact_cosine(axis(0), PIPELINE, top_k=3)
    assert [r["cosine_similarity"] for r in result] == [1, 0, -1]
    assert [r["legal_chunk_id"] for r in result] == [
        row(n, [])["legal_chunk_id"] for n in (1, 2, 3)
    ]
    assert all("embedding" not in r and "reviewer_id" not in r for r in result)


@pytest.mark.parametrize(
    "count,change", [(4, None), (1, ("model_revision", "b" * 40)), (1, ("corpus_version", "wrong"))]
)
def test_truncation_and_mismatched_pipeline_fail_closed(count, change):
    item = row(1, axis(0))
    if change:
        item[change[0]] = change[1]
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=[item], headers={"content-range": f"*/{count}"})
        )
    ) as http:
        client = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http, auto_refresh_token=False, persist_session=False
            ),
        )
        with pytest.raises(ValueError):
            LegalCorpusRepository(client).exact_cosine(axis(0), PIPELINE, top_k=1)


@pytest.mark.parametrize(
    "value",
    [
        [],
        [0] * 768,
        [1] * 768,
        [float("nan")] + [0] * 767,
        [float("inf")] + [0] * 767,
        [True] + [0] * 767,
        [1] * 767,
    ],
)
def test_invalid_vector_rejected_without_database(value):
    with pytest.raises(ValueError):
        unit_vector(value)


def test_revision_and_pipeline_cannot_be_implicit():
    with pytest.raises(ValueError):
        EmbeddingPipeline("demo", "main", "v1", "segmenter", "1")
    with pytest.raises(ValueError):
        EmbeddingPipeline("demo", "a" * 40, "", "segmenter", "1")
