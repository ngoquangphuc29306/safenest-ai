"""Mocked provider tests; no live Gemini API access."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai import runtime as ai_runtime
from app.integrations.ai.gemini_embedding import (
    GeminiEmbeddingError,
    GeminiEmbeddingProvider,
    SQLiteEmbeddingCache,
    apply_token_count,
    embedding_cache_key,
    embedding_payload_size_bytes,
)
from app.schemas.gemini_embedding import EmbeddingTokenCount
from app.services.legal_corpus_activation import evaluate_corpus_activation
from app.services.legal_embedding_input import build_document_embedding_input
from app.tests.ai.legal_parser.activation_fixtures import approved_corpus


@pytest.fixture(autouse=True)
def isolate_process_runtime(monkeypatch):
    monkeypatch.setattr(
        ai_runtime,
        "_default_runtime",
        ai_runtime.GeminiRuntime(
            default_limit=ai_runtime.ModelRateLimit(10_000, 10_000_000),
            max_concurrency=20,
        ),
    )


def eligible_request(settings: GeminiEmbeddingSettings | None = None):
    settings = settings or GeminiEmbeddingSettings(
        api_key="test-only",
        live_requests_enabled=True,
    )
    with TemporaryDirectory() as directory:
        root = Path(directory)
        document, result, approval = approved_corpus(root)
        activation = evaluate_corpus_activation(document, result, approval=approval, corpus_root=root)
        chunk = result.retrieval_chunks[0]
        request = build_document_embedding_input(
            document, result, chunk.chunk_id, settings=settings, activation=activation
        )
    return request.model_copy(
        update={
            "token_count": 8,
            "token_count_status": "VERIFIED",
        }
    )


def eligible_requests(count: int, settings: GeminiEmbeddingSettings | None = None):
    settings = settings or GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True)
    body = "\n\n".join(
        f"### Điều {index}. Nghĩa vụ {index}\n\n1. Quy tắc riêng số {index}."
        for index in range(1, count + 1)
    )
    with TemporaryDirectory() as directory:
        root = Path(directory)
        document, result, approval = approved_corpus(root, body=body)
        activation = evaluate_corpus_activation(
            document, result, approval=approval, corpus_root=root
        )
        requests = [
            build_document_embedding_input(
                document, result, chunk.chunk_id, settings=settings, activation=activation
            )
            for chunk in result.retrieval_chunks
        ]
    return [
        request.model_copy(update={"token_count": 8, "token_count_status": "VERIFIED"})
        for request in requests
    ]


class FakeModels:
    def __init__(self, *, counts=None, vectors=None):
        self.counts = list(counts or [10])
        self.vectors = list(vectors or [[0.1] * 768])
        self.count_calls = []
        self.embed_calls = []

    def count_tokens(self, **kwargs):
        self.count_calls.append(kwargs)
        result = self.counts.pop(0)
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(total_tokens=result)

    def embed_content(self, **kwargs):
        self.embed_calls.append(kwargs)
        result = self.vectors.pop(0)
        if isinstance(result, Exception):
            raise result
        contents = kwargs.get("contents")
        input_count = len(contents) if isinstance(contents, list) else 1
        values = result if input_count > 1 or (result and isinstance(result[0], list)) else [result]
        return SimpleNamespace(embeddings=[SimpleNamespace(values=vector) for vector in values])


def provider(settings=None, *, models=None, **kwargs):
    settings = settings or GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True)
    return GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=models or FakeModels()), **kwargs)


def test_live_requests_fail_closed_without_explicit_opt_in_or_key():
    request = eligible_request()
    disabled = GeminiEmbeddingProvider(GeminiEmbeddingSettings(), client=object())
    with pytest.raises(GeminiEmbeddingError, match="live_embedding_request_not_configured"):
        disabled.count_tokens(request)

    missing_key_settings = GeminiEmbeddingSettings(live_requests_enabled=True)
    missing_key = GeminiEmbeddingProvider(missing_key_settings, client=object())
    with pytest.raises(GeminiEmbeddingError, match="live_embedding_request_not_configured"):
        missing_key.count_tokens(request.model_copy(update={"model_revision": None}))


def test_count_tokens_uses_selected_embedding_model_and_final_text():
    request = eligible_request()
    models = FakeModels(counts=[123])
    result = provider(models=models).count_tokens(request)

    assert result.token_count == 123
    assert result.input_text_sha256 == request.embedding_text_sha256
    assert models.count_calls == [{"model": "gemini-embedding-2", "contents": request.embedding_text}]


def test_count_text_tokens_includes_prefixed_query_verbatim():
    from app.services.legal_embedding_input import build_query_embedding_text

    final_query = build_query_embedding_text("Ai chịu chi phí sửa chữa?")
    models = FakeModels(counts=[11])
    result = provider(models=models).count_text_tokens(final_query)

    assert result.token_count == 11
    assert result.input_text_sha256
    assert models.count_calls == [{"model": "gemini-embedding-2", "contents": final_query}]


def test_count_token_model_rejection_is_not_replaced_by_another_tokenizer():
    request = eligible_request()
    bad_request = RuntimeError("unsupported model")
    bad_request.code = 400
    models = FakeModels(counts=[bad_request])

    with pytest.raises(GeminiEmbeddingError, match="provider_request_rejected"):
        provider(models=models).count_tokens(request)
    assert len(models.count_calls) == 1


def test_invalid_token_count_response_is_rejected():
    request = eligible_request()
    models = FakeModels(counts=[True])
    with pytest.raises(GeminiEmbeddingError, match="token_count_response_invalid"):
        provider(models=models).count_tokens(request)


def test_over_budget_count_blocks_without_truncating_source():
    request = eligible_request()
    count = EmbeddingTokenCount(
        model_id=request.model_id,
        input_text_sha256=request.embedding_text_sha256,
        token_count=8000,
    )

    counted = apply_token_count(request, count, usable_input_tokens=7936)

    assert counted.embedding_text == request.embedding_text
    assert counted.source_text == request.source_text
    assert counted.token_count_status == "OVER_BUDGET"
    assert counted.eligibility == "BLOCKED"
    # Token budget controls embedding, not the verified provision's retrieval decision.
    assert counted.retrieval_eligibility == "ELIGIBLE"


def test_embed_uses_supported_configuration_and_omits_enterprise_only_truncation_flag():
    request = eligible_request()
    models = FakeModels(vectors=[[0.2] * 768])
    result = provider(models=models).embed(request)

    assert result.processing_status == "EMBEDDED"
    assert len(result.vector) == 768
    config = models.embed_calls[0]["config"]
    assert config.output_dimensionality == 768
    assert config.auto_truncate is None
    assert "task_type" not in models.embed_calls[0]


@pytest.mark.parametrize("batch_size", [1, 2, 5, 10, 20])
def test_embed_many_uses_independent_contents_and_preserves_response_order(batch_size):
    requests = eligible_requests(batch_size)
    vectors = [[(index + 1) / 10] * 768 for index in range(batch_size)]
    models = FakeModels(vectors=[vectors])

    records = provider(models=models).embed_many(requests)

    assert [record.chunk_id for record in records] == [request.chunk_id for request in requests]
    assert [record.embedding_text_sha256 for record in records] == [
        request.embedding_text_sha256 for request in requests
    ]
    assert [record.vector for record in records] == vectors
    call = models.embed_calls[0]
    assert len(call["contents"]) == batch_size
    assert [content.parts[0].text for content in call["contents"]] == [
        request.embedding_text for request in requests
    ]
    assert all(len(content.parts) == 1 for content in call["contents"])
    assert call["config"].output_dimensionality == 768
    assert len(models.embed_calls) == 1


def test_embed_many_rejects_more_than_twenty_inputs_before_request():
    requests = eligible_requests(21)
    models = FakeModels()

    with pytest.raises(GeminiEmbeddingError, match="embedding_batch_size_exceeded"):
        provider(models=models).embed_many(requests)

    assert models.embed_calls == []


def test_embed_many_checks_conservative_serialized_payload_bytes():
    request = eligible_request()
    expected_body = {
        "requests": [{
            "content": {"parts": [{"text": request.embedding_text}]},
            "model": "models/gemini-embedding-2",
            "outputDimensionality": 768,
        }]
    }
    expected_bytes = len(
        json.dumps(expected_body, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    )
    assert embedding_payload_size_bytes([request]) == expected_bytes

    models = FakeModels()
    settings = GeminiEmbeddingSettings(
        api_key="test-only", live_requests_enabled=True, max_batch_payload_bytes=expected_bytes - 1
    )
    with pytest.raises(GeminiEmbeddingError, match="embedding_batch_payload_limit_exceeded"):
        provider(settings, models=models).embed_many([request])
    assert models.embed_calls == []


def test_embed_many_rejects_aggregate_tokens_over_configured_tpm():
    from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit

    requests = eligible_requests(2)
    runtime = GeminiRuntime(default_limit=ModelRateLimit(60, 15))
    models = FakeModels()

    with pytest.raises(GeminiEmbeddingError, match="embedding_batch_token_budget_exceeded"):
        provider(models=models, runtime=runtime).embed_many(requests)

    assert models.embed_calls == []


def test_embed_many_rejects_response_count_mismatch_and_does_not_cache(tmp_path):
    from app.integrations.ai.gemini_embedding import SQLiteEmbeddingCache

    requests = eligible_requests(2)
    cache = SQLiteEmbeddingCache(tmp_path / "batch-cache.sqlite3")
    models = FakeModels(vectors=[[[0.1] * 768]])
    client = provider(models=models, cache=cache, cache_namespace="test-namespace")

    with pytest.raises(GeminiEmbeddingError, match="embedding_response_invalid"):
        client.embed_many(requests)
    assert len(models.embed_calls) == 1
    assert all(cache.get(client_key) is None for client_key in (
        hashlib.sha256(
            f"test-namespace:{embedding_cache_key(request)}".encode()
        ).hexdigest() for request in requests
    ))


def test_embed_many_validates_every_vector_before_caching(tmp_path):
    from app.integrations.ai.gemini_embedding import SQLiteEmbeddingCache

    requests = eligible_requests(2)
    vectors = [[0.1] * 768, [0.2] * 767]
    cache = SQLiteEmbeddingCache(tmp_path / "batch-invalid-cache.sqlite3")
    client = provider(models=FakeModels(vectors=[vectors]), cache=cache,
                      cache_namespace="test-namespace")

    with pytest.raises(GeminiEmbeddingError, match="embedding_dimension_mismatch"):
        client.embed_many(requests)
    assert all(cache.get(
        hashlib.sha256(
            f"test-namespace:{embedding_cache_key(request)}".encode()
        ).hexdigest()
    ) is None for request in requests)


def test_embed_many_reuses_cached_inputs_and_sends_only_cache_misses(tmp_path):
    requests = eligible_requests(2)
    cache = SQLiteEmbeddingCache(tmp_path / "batch-mixed-cache.sqlite3")
    namespace = "test-namespace"
    key = hashlib.sha256(
        f"{namespace}:{embedding_cache_key(requests[0])}".encode()
    ).hexdigest()
    cached = [0.7] * 768
    cache.put(key, cached)
    models = FakeModels(vectors=[[[0.8] * 768]])

    records = provider(
        models=models, cache=cache, cache_namespace=namespace
    ).embed_many(requests)

    assert records[0].vector == cached
    assert records[1].vector == [0.8] * 768
    assert len(models.embed_calls) == 1
    assert len(models.embed_calls[0]["contents"]) == 1
    assert models.embed_calls[0]["contents"][0].parts[0].text == requests[1].embedding_text


def test_embed_many_rejects_duplicate_chunks_and_tampered_input_hash():
    request = eligible_request()
    models = FakeModels()
    client = provider(models=models)
    with pytest.raises(GeminiEmbeddingError, match="embedding_batch_duplicate_chunk"):
        client.embed_many([request, request])
    tampered = request.model_copy(update={"embedding_text": "different text"})
    with pytest.raises(GeminiEmbeddingError, match="embedding_input_blocked"):
        client.embed_many([tampered])
    assert models.embed_calls == []


def test_embed_many_rate_limiter_reserves_one_http_call_and_total_batch_tokens():
    from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit

    requests = eligible_requests(2)
    reservations = []
    events = []

    class RecordingLimiter:
        def acquire(self, tokens=0):
            reservations.append(tokens)

    runtime = GeminiRuntime(
        default_limit=ModelRateLimit(requests_per_minute=60, tokens_per_minute=25_000),
        limiter_factory=lambda _model, _limits: RecordingLimiter(),
        event_sink=events.append,
    )
    vectors = [[0.1] * 768, [0.2] * 768]
    client = provider(models=FakeModels(vectors=[vectors]), runtime=runtime)

    client.embed_many(requests)

    assert reservations == [16]
    assert len(events) == 1
    assert events[0].operation == "embedding"
    assert events[0].input_token_count == 16
    assert events[0].input_item_count == 2


def test_embed_many_retries_a_429_as_one_bounded_batch_request():
    requests = eligible_requests(2)
    rate_limit = RuntimeError("429")
    rate_limit.code = 429
    rate_limit.response = SimpleNamespace(headers={"Retry-After": "1"})
    models = FakeModels(vectors=[rate_limit, [[0.3] * 768, [0.4] * 768]])
    delays = []
    settings = GeminiEmbeddingSettings(
        api_key="test-only", live_requests_enabled=True, max_attempts=2,
        min_request_interval_seconds=0,
    )

    result = provider(settings, models=models, sleep=delays.append).embed_many(requests)

    assert len(result) == 2
    assert len(models.embed_calls) == 2
    assert delays == [1.0]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True])
def test_invalid_embedding_vector_values_are_rejected(value):
    request = eligible_request()
    vector = [0.1] * 768
    vector[17] = value
    client = provider(models=FakeModels(vectors=[vector]))
    with pytest.raises(GeminiEmbeddingError, match="embedding_response_invalid"):
        client.embed(request)


def test_embedding_settings_load_configurable_model_and_dimensions(monkeypatch):
    from app.core.config import GeminiEmbeddingSettings

    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2")
    monkeypatch.setenv("GEMINI_EMBEDDING_OUTPUT_DIMENSIONALITY", "1536")
    monkeypatch.setenv("GEMINI_EMBEDDING_MAX_BATCH_PAYLOAD_BYTES", "1048576")
    monkeypatch.setenv("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", "false")

    settings = GeminiEmbeddingSettings.from_env()

    assert settings.model == "gemini-embedding-2"
    assert settings.output_dimensionality == 1536
    assert settings.max_batch_payload_bytes == 1_048_576
    assert settings.live_requests_enabled is False
    assert settings.min_request_interval_seconds == 1.0


def test_embedding_settings_reject_non_finite_rate_values():
    with pytest.raises(ValueError, match="rate/backoff"):
        GeminiEmbeddingSettings(min_request_interval_seconds=float("inf"))


def test_embed_rejects_blocked_and_unverified_inputs():
    request = eligible_request()
    blocked = request.model_copy(update={"eligibility": "BLOCKED", "block_reasons": ["REVIEW"]})
    uncounted = request.model_copy(update={"token_count": None, "token_count_status": "TOKEN_COUNT_UNVERIFIED"})
    models = FakeModels()
    client = provider(models=models)

    with pytest.raises(GeminiEmbeddingError, match="embedding_input_blocked"):
        client.embed(blocked)
    with pytest.raises(GeminiEmbeddingError, match="verified_token_count_required"):
        client.embed(uncounted)
    assert models.embed_calls == []


@pytest.mark.parametrize("update", [
    {"activation_decision": None},
    {"source_text": "fabricated law"},
    {"scope_id": "another-scope"},
    {"generation_context": []},
    {"review_flags": ["UNKNOWN_CONTEXT_REVIEW"]},
])
def test_provider_rejects_missing_or_tampered_activation_evidence(update):
    request = eligible_request().model_copy(update=update)
    models = FakeModels()
    with pytest.raises(GeminiEmbeddingError, match="embedding_input_blocked"):
        provider(models=models).embed(request)
    assert models.embed_calls == []


@pytest.mark.parametrize(
    "update",
    [
        {"retrieval_eligibility": "EXCLUDED_FROM_RETRIEVAL"},
        {"legal_effect_verification": "UNVERIFIED"},
        {"scope_category": "amendment_quote"},
        {"chunk_type": "quoted_provision"},
        {"amendment_roles": ["amendment_instruction"]},
        {"review_flags": ["NEEDS_REVIEW"]},
    ],
)
def test_embed_independently_enforces_eligibility_and_amendment_safety(update):
    request = eligible_request().model_copy(update=update)
    models = FakeModels()

    with pytest.raises(GeminiEmbeddingError, match="embedding_input_blocked"):
        provider(models=models).embed(request)
    assert models.embed_calls == []


def test_retry_rate_limit_honors_retry_after_and_is_bounded():
    request = eligible_request()
    rate_limit = RuntimeError("429")
    rate_limit.code = 429
    rate_limit.response = SimpleNamespace(headers={"Retry-After": "2"})
    models = FakeModels(counts=[rate_limit, 12])
    delays = []
    settings = GeminiEmbeddingSettings(
        api_key="test-only",
        live_requests_enabled=True,
        max_attempts=2,
        min_request_interval_seconds=0,
    )
    client = provider(settings, models=models, sleep=delays.append)

    assert client.count_tokens(request).token_count == 12
    assert delays == [2.0]
    assert len(models.count_calls) == 2

    unavailable = RuntimeError("503")
    unavailable.code = 503
    models = FakeModels(counts=[unavailable, unavailable, unavailable, 13])
    settings = GeminiEmbeddingSettings(
        api_key="test-only", live_requests_enabled=True, max_attempts=3
    )
    client = provider(settings, models=models, sleep=lambda _: None, random_value=lambda: 0.0)
    with pytest.raises(GeminiEmbeddingError, match="provider_unavailable"):
        client.count_tokens(request)
    assert len(models.count_calls) == 3


def test_long_retry_after_pauses_without_sleeping_or_repeating_request():
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    request = eligible_request()
    settings = GeminiEmbeddingSettings(
        api_key="test-only", live_requests_enabled=True,
        max_attempts=3, min_request_interval_seconds=0,
    )
    for retry_after in ("3600", format_datetime(datetime.now(UTC) + timedelta(hours=1))):
        rate_limit = RuntimeError("sensitive provider response")
        rate_limit.code = 429
        rate_limit.response = SimpleNamespace(headers={"Retry-After": retry_after})
        models = FakeModels(counts=[rate_limit, 12])
        delays = []
        client = provider(settings, models=models, sleep=delays.append)

        with pytest.raises(GeminiEmbeddingError) as error:
            client.count_tokens(request)
        assert error.value.category == "provider_quota_pause"
        assert len(models.count_calls) == 1
        assert delays == []


def test_cache_identity_includes_model_dimension_and_input_policy():
    request = eligible_request()
    assert embedding_cache_key(request) == embedding_cache_key(request.model_copy())
    assert embedding_cache_key(request) != embedding_cache_key(
        request.model_copy(update={"output_dimensionality": 1536})
    )
    assert embedding_cache_key(request) != embedding_cache_key(
        request.model_copy(update={"input_policy_version": "policy-v2"})
    )


def test_sqlite_cache_prevents_repeated_embedding_calls(tmp_path):
    request = eligible_request()
    cache = SQLiteEmbeddingCache(tmp_path / "cache.sqlite3")
    models = FakeModels(vectors=[[0.25] * 768, [0.5] * 768])
    client = provider(models=models, cache=cache)

    first = client.embed(request)
    second = client.embed(request)

    assert first.vector == second.vector == [0.25] * 768
    assert len(models.embed_calls) == 1


def test_bad_provider_dimension_is_not_cached(tmp_path):
    request = eligible_request()
    cache = SQLiteEmbeddingCache(tmp_path / "cache.sqlite3")
    models = FakeModels(vectors=[[0.2] * 767])
    client = provider(models=models, cache=cache)

    with pytest.raises(GeminiEmbeddingError, match="embedding_dimension_mismatch"):
        client.embed(request)
    assert cache.get(embedding_cache_key(request)) is None


def test_corrupt_cached_vector_fails_closed(tmp_path):
    request = eligible_request()
    cache = SQLiteEmbeddingCache(tmp_path / "cache.sqlite3")
    key = embedding_cache_key(request)
    cache.put(key, [0.1] * 767 + [float("nan")])

    with pytest.raises(GeminiEmbeddingError, match="embedding_response_invalid"):
        provider(models=FakeModels(), cache=cache).embed(request)


@pytest.mark.parametrize("kind", ["heading", "quote", "instruction", "review"])
def test_indexing_permission_not_citation_permission_controls_provider(tmp_path, kind):
    from app.schemas.legal_chunker import MarkdownChunkingPolicy
    from app.services.legal_chunker import ChunkingError
    from app.services.legal_corpus_activation import validate_evidence_candidate
    from app.services.legal_markdown_chunker import chunk_markdown

    body = (
        '### Điều 1. Sửa đổi Điều 2 của Luật số 99/2020/QH14\n\n'
        '1. Sửa đổi khoản 1 Điều 2 như sau:\n\n“1. Không được thu tiền.\n\n'
        'a) Trừ trường hợp có thỏa thuận.”\n'
    ) if kind in {"quote", "instruction"} else (
        "### Điều 1. Quyền\n\n1. Được nhận nhà.\n\n2. Trừ trường hợp đặc biệt.\n"
    )
    doc, result, approval = approved_corpus(tmp_path, body=body)
    if kind == "heading":
        result = chunk_markdown(doc, corpus_revision="synthetic", policy=MarkdownChunkingPolicy(
            min_tokens=1, target_tokens=2, soft_max_tokens=3, hard_max_tokens=900,
        ))
        chunk = next(c for c in result.retrieval_chunks if c.context_only)
    elif kind == "quote":
        chunk = next(c for c in result.retrieval_chunks if c.scope_category == "amendment_quote")
    elif kind == "instruction":
        chunk = next(c for c in result.retrieval_chunks if "amendment_instruction" in c.amendment_roles)
    else:
        chunk = result.retrieval_chunks[0].model_copy(update={"validation_codes": ["UNKNOWN_CONTEXT_REVIEW"]})
        result.retrieval_chunks[0] = chunk
    original_resolutions = list(chunk.amendment_resolution_records)
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    d = activation.decisions[chunk.chunk_id]
    assert d.indexing_eligible and d.retrieval_candidate_eligible
    assert not d.independent_citation_eligible
    assert d.amendment_resolution_records == original_resolutions
    if kind in {"quote", "instruction"}:
        assert d.requires_amendment_context
    request = build_document_embedding_input(doc, result, chunk.chunk_id, activation=activation)
    fake = FakeModels()
    client = provider(models=fake)
    with pytest.raises(GeminiEmbeddingError, match="verified_token_count_required"):
        client.embed(request)
    assert not fake.embed_calls
    request = apply_token_count(request, client.count_tokens(request), usable_input_tokens=7936)
    assert client.embed(request).processing_status == "EMBEDDED"
    assert len(fake.embed_calls) == 1
    with pytest.raises(ChunkingError):
        validate_evidence_candidate(doc, result, activation, chunk.chunk_id)
