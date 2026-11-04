"""Mock-only tests for the one-shot, fixed-query live smoke harness."""

from types import SimpleNamespace

import pytest

from app.core.config import GeminiEmbeddingSettings
from scripts.gemini_embedding_live_smoke import SYNTHETIC_QUERY, run_smoke


class FakeModels:
    def __init__(self, *, count_response=None, count_error=None, embedding_response=None):
        self.count_response = count_response or SimpleNamespace(total_tokens=13)
        self.count_error = count_error
        self.embedding_response = embedding_response or SimpleNamespace(
            embeddings=[SimpleNamespace(values=[0.5] * 768)],
            usage_metadata=SimpleNamespace(prompt_token_count=13),
        )
        self.count_calls = []
        self.embed_calls = []

    def count_tokens(self, **kwargs):
        self.count_calls.append(kwargs)
        if self.count_error:
            raise self.count_error
        return self.count_response

    def embed_content(self, **kwargs):
        self.embed_calls.append(kwargs)
        return self.embedding_response


def test_synthetic_smoke_counts_and_embeds_once_without_returning_vector():
    models = FakeModels()
    result = run_smoke(
        GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True),
        SimpleNamespace(models=models),
    )

    assert result["status"] == "SUCCESS"
    assert result["request_attempts_this_invocation"] == {
        "count_tokens": 1,
        "embed_content": 1,
    }
    assert result["cumulative_smoke_request_attempts"] == {
        "count_tokens": 1,
        "embed_content": 1,
    }
    assert result["count_tokens"]["count"] == 13
    assert result["embedding"]["returned_embeddings"] == 1
    assert result["embedding"]["dimension"] == 768
    assert result["embedding"]["all_values_finite"] is True
    assert result["embedding"]["norm"] > 0
    assert result["token_usage_matches_count"] is True
    assert "vector" not in result
    assert models.count_calls == [
        {
            "model": "gemini-embedding-2",
            "contents": "task: search result | query: " + SYNTHETIC_QUERY,
        }
    ]
    assert len(models.embed_calls) == 1
    assert models.embed_calls[0]["model"] == "gemini-embedding-2"
    assert models.embed_calls[0]["contents"] == models.count_calls[0]["contents"]
    assert models.embed_calls[0]["config"].output_dimensionality == 768
    assert models.embed_calls[0]["config"].auto_truncate is None


def test_smoke_resume_reuses_prior_verified_count_without_second_count_request():
    models = FakeModels()

    result = run_smoke(
        GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True),
        SimpleNamespace(models=models),
        verified_token_count=24,
    )

    assert result["status"] == "SUCCESS"
    assert result["count_tokens"]["reused_from_prior_attempt"] is True
    assert result["request_attempts_this_invocation"] == {"count_tokens": 0, "embed_content": 1}
    assert result["cumulative_smoke_request_attempts"] == {"count_tokens": 1, "embed_content": 1}
    assert models.count_calls == []
    assert len(models.embed_calls) == 1


def test_unsupported_count_endpoint_stops_before_embedding():
    unsupported = RuntimeError("operation not supported")
    unsupported.code = 400
    models = FakeModels(count_error=unsupported)

    result = run_smoke(
        GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True),
        SimpleNamespace(models=models),
    )

    assert result["status"] == "BLOCKED_AFTER_COUNT_FAILURE"
    assert result["count_tokens"]["status"] == "UNSUPPORTED"
    assert result["count_tokens"]["error_category"] == "UNSUPPORTED_MODEL_OPERATION"
    assert len(models.count_calls) == 1
    assert models.embed_calls == []


def test_invalid_count_response_stops_before_embedding():
    models = FakeModels(count_response=SimpleNamespace(total_tokens=None))

    result = run_smoke(
        GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True),
        SimpleNamespace(models=models),
    )

    assert result["status"] == "BLOCKED_AFTER_INVALID_COUNT_RESPONSE"
    assert result["count_tokens"]["status"] == "INVALID_RESPONSE"
    assert len(models.count_calls) == 1
    assert models.embed_calls == []


def test_authorization_failure_stops_before_embedding():
    unauthorized = RuntimeError("authorization failed")
    unauthorized.code = 403
    models = FakeModels(count_error=unauthorized)

    result = run_smoke(
        GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True),
        SimpleNamespace(models=models),
    )

    assert result["status"] == "BLOCKED_AFTER_COUNT_FAILURE"
    assert result["count_tokens"]["error_category"] == "AUTHORIZATION_ERROR"
    assert models.embed_calls == []


def test_synthetic_smoke_requires_explicit_opt_in_before_any_request():
    models = FakeModels()

    with pytest.raises(RuntimeError, match="disabled"):
        run_smoke(GeminiEmbeddingSettings(api_key="test-only"), SimpleNamespace(models=models))

    assert models.count_calls == []
    assert models.embed_calls == []


def test_invalid_embedding_vector_is_not_reported_as_success():
    models = FakeModels(
        embedding_response=SimpleNamespace(
            embeddings=[SimpleNamespace(values=[float("nan")] + [0.1] * 767)]
        )
    )

    result = run_smoke(
        GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True),
        SimpleNamespace(models=models),
    )

    assert result["status"] == "EMBEDDING_INVALID"
    assert result["embedding"]["status"] == "INVALID_VECTOR"
    assert result["embedding"]["all_values_finite"] is False
