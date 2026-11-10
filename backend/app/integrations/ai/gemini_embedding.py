"""Safe, mockable Gemini Embedding 2 API adapter (no requests at import time)."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import ValidationError

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.runtime import (
    GeminiRuntime,
    RequestFailure,
    RequestReservationError,
    get_gemini_runtime,
)
from app.schemas.gemini_embedding import (
    EmbeddingTokenCount,
    GeminiEmbeddingRecord,
    LegalEmbeddingInput,
)
from app.schemas.legal_ingestion import validate_vector
from app.services.legal_embedding_input import build_query_embedding_text

logger = logging.getLogger(__name__)
MAX_RETRY_AFTER_SECONDS = 60.0
MAX_SYNCHRONOUS_EMBEDDING_BATCH_SIZE = 20


class GeminiEmbeddingError(RuntimeError):
    """Safe error with a stable category; never includes prompt or credential data."""

    def __init__(
        self,
        category: str,
        *,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.category = category
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        super().__init__(category)


class EmbeddingProvider(Protocol):
    def count_tokens(self, request: LegalEmbeddingInput) -> EmbeddingTokenCount: ...

    def count_text_tokens(self, text: str, *, model_id: str | None = None) -> EmbeddingTokenCount: ...

    def embed(self, request: LegalEmbeddingInput) -> GeminiEmbeddingRecord: ...

    def embed_many(self, requests: list[LegalEmbeddingInput]) -> list[GeminiEmbeddingRecord]: ...


class EmbeddingCache(Protocol):
    def get(self, cache_key: str) -> list[float] | None: ...

    def put(self, cache_key: str, vector: list[float]) -> None: ...


class SQLiteEmbeddingCache:
    """Optional local cache keyed by model, dimension, policy and input hash."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS gemini_embedding_cache "
                "(cache_key TEXT PRIMARY KEY, vector_json TEXT NOT NULL)"
            )

    def get(self, cache_key: str) -> list[float] | None:
        with sqlite3.connect(self.path) as connection:
            row = connection.execute(
                "SELECT vector_json FROM gemini_embedding_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, cache_key: str, vector: list[float]) -> None:
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "INSERT INTO gemini_embedding_cache(cache_key, vector_json) VALUES (?, ?) "
                "ON CONFLICT(cache_key) DO UPDATE SET vector_json=excluded.vector_json",
                (cache_key, json.dumps(vector, separators=(",", ":"))),
            )


def embedding_cache_key(request: LegalEmbeddingInput) -> str:
    payload = {
        "model_id": request.model_id,
        "model_revision": request.model_revision,
        "output_dimensionality": request.output_dimensionality,
        "input_policy_version": request.input_policy_version,
        "embedding_text_sha256": request.embedding_text_sha256,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def embedding_payload_size_bytes(requests: list[LegalEmbeddingInput]) -> int:
    """Conservative UTF-8 byte size of the google-genai batchEmbedContents JSON body."""
    if not requests:
        return 0
    payload = {
        "requests": [
            {
                "content": {"parts": [{"text": request.embedding_text}]},
                "model": f"models/{request.model_id}",
                "outputDimensionality": request.output_dimensionality,
            }
            for request in requests
        ]
    }
    # ASCII escaping is deliberately conservative for Vietnamese and other Unicode text.
    return len(json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))


def apply_token_count(
    request: LegalEmbeddingInput,
    token_count: EmbeddingTokenCount,
    *,
    usable_input_tokens: int,
) -> LegalEmbeddingInput:
    """Return a verified copy; over-budget inputs stay intact and blocked."""
    if token_count.model_id != request.model_id or token_count.input_text_sha256 != request.embedding_text_sha256:
        raise GeminiEmbeddingError("token_count_input_mismatch")
    if token_count.token_count > usable_input_tokens:
        return request.model_copy(
            update={
                "token_count": token_count.token_count,
                "token_count_status": "OVER_BUDGET",
                "eligibility": "BLOCKED",
                "block_reasons": sorted(
                    set([*request.block_reasons, "INPUT_TOKEN_BUDGET_EXCEEDED"])
                ),
            }
        )
    return request.model_copy(
        update={"token_count": token_count.token_count, "token_count_status": "VERIFIED"}
    )


class GeminiEmbeddingProvider:
    """Synchronous provider for background jobs; live calls require an explicit setting."""

    def __init__(
        self,
        settings: GeminiEmbeddingSettings,
        *,
        client: object | None = None,
        cache: EmbeddingCache | None = None,
        sleep: Callable[[float], None] = time.sleep,
        random_value: Callable[[], float] = random.random,
        on_request: Callable[[str], None] | None = None,
        cache_namespace: str = "",
        runtime: GeminiRuntime | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self._cache = cache
        self._sleep = sleep
        self._random_value = random_value
        self.on_request = on_request
        self.cache_namespace = cache_namespace
        self.runtime = runtime or (
            GeminiRuntime(sleep=sleep, random_value=random_value)
            if sleep is not time.sleep or random_value is not random.random
            else get_gemini_runtime()
        )
        self._rate_lock = threading.Lock()
        self._last_request_at = 0.0
        self._key_locks: dict[str, threading.Lock] = {}
        self._key_locks_lock = threading.Lock()

    @property
    def cache_enabled(self) -> bool:
        return self._cache is not None

    def count_tokens(self, request: LegalEmbeddingInput) -> EmbeddingTokenCount:
        self._require_compatible_request(request)
        return self.count_text_tokens(request.embedding_text, model_id=request.model_id)

    def count_text_tokens(self, text: str, *, model_id: str | None = None) -> EmbeddingTokenCount:
        """Count final document or prefixed query text with the configured Gemini model."""
        if not text.strip():
            raise GeminiEmbeddingError("token_count_input_empty")
        selected_model = model_id or self.settings.model
        if selected_model != self.settings.model:
            raise GeminiEmbeddingError("embedding_configuration_mismatch")
        self._require_live_configuration()
        response = self._request(
            lambda: self._get_client().models.count_tokens(
                model=selected_model,
                contents=text,
            ), operation="count_tokens", endpoint="count_tokens",
            token_reservation=max(1, (len(text.encode("utf-8")) + 3) // 4),
            token_status="BYTE_DIV_4_ESTIMATE",
            response_tokens=_read_total_tokens,
        )
        token_count = getattr(response, "total_tokens", None)
        if token_count is None:
            token_count = getattr(response, "totalTokens", None)
        if isinstance(token_count, bool) or not isinstance(token_count, int) or token_count < 0:
            raise GeminiEmbeddingError("token_count_response_invalid")
        return EmbeddingTokenCount(
            model_id=selected_model,
            input_text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            token_count=token_count,
        )

    def embed_query(self, query: str) -> list[float]:
        """Embed a search query after exact token preflight; never persist it."""
        text = build_query_embedding_text(query)
        count = self.count_text_tokens(text)
        if count.input_text_sha256 != hashlib.sha256(text.encode("utf-8")).hexdigest():
            raise GeminiEmbeddingError("token_count_input_mismatch")
        if count.token_count > self.settings.usable_input_tokens:
            raise GeminiEmbeddingError("embedding_input_over_budget")
        response = self._request(
            lambda: self._embed_query_call(text),
            operation="embedding",
            token_reservation=count.token_count,
            token_status="PREFLIGHT_VERIFIED",
            response_tokens=_read_usage_tokens,
        )
        vector = self._extract_vector(response)
        try:
            validate_vector(vector)
        except ValueError:
            raise GeminiEmbeddingError("embedding_response_invalid") from None
        return vector

    def _embed_query_call(self, text: str) -> object:
        from google.genai import types

        return self._get_client().models.embed_content(
            model=self.settings.model,
            contents=types.Content(parts=[types.Part.from_text(text=text)]),
            config=types.EmbedContentConfig(output_dimensionality=self.settings.output_dimensionality),
        )

    def embed(self, request: LegalEmbeddingInput) -> GeminiEmbeddingRecord:
        return self.embed_many([request])[0]

    def embed_many(self, requests: list[LegalEmbeddingInput]) -> list[GeminiEmbeddingRecord]:
        """Embed independent inputs in one HTTP request, preserving input order."""
        if not requests:
            return []
        if len(requests) > MAX_SYNCHRONOUS_EMBEDDING_BATCH_SIZE:
            raise GeminiEmbeddingError("embedding_batch_size_exceeded")
        self._require_live_configuration()
        chunk_ids = [request.chunk_id for request in requests]
        if len(chunk_ids) != len(set(chunk_ids)):
            raise GeminiEmbeddingError("embedding_batch_duplicate_chunk")
        for request in requests:
            self._validate_embedding_request(request)

        keys = [embedding_cache_key(request) for request in requests]
        if self.cache_namespace:
            keys = [hashlib.sha256(f"{self.cache_namespace}:{key}".encode()).hexdigest() for key in keys]
        vectors: list[list[float] | None] = [None] * len(requests)
        cache_misses: list[int] = []
        # Lock keys in stable order so concurrent overlapping batches cannot deadlock.
        with ExitStack() as stack:
            for key in sorted(set(keys)):
                stack.enter_context(self._key_lock(key))
            for index, (request, key) in enumerate(zip(requests, keys, strict=True)):
                cached = self._cache.get(key) if self._cache else None
                if cached is None:
                    cache_misses.append(index)
                else:
                    vector = self._validate_vector(cached)
                    if len(vector) != request.output_dimensionality:
                        raise GeminiEmbeddingError("embedding_dimension_mismatch")
                    vectors[index] = vector

            if cache_misses:
                missing_requests = [requests[index] for index in cache_misses]
                if embedding_payload_size_bytes(missing_requests) > self.settings.max_batch_payload_bytes:
                    raise GeminiEmbeddingError("embedding_batch_payload_limit_exceeded")
                batch_tokens = sum(request.token_count or 0 for request in missing_requests)
                if batch_tokens > self.runtime.limits_for(self.settings.model).tokens_per_minute:
                    raise GeminiEmbeddingError("embedding_batch_token_budget_exceeded")
                response = self._request(
                    lambda: self._embed_call_many(missing_requests),
                    operation="embedding",
                    token_reservation=batch_tokens,
                    token_status="PREFLIGHT_VERIFIED",
                    response_tokens=_read_usage_tokens,
                input_item_count=len(missing_requests),
                )
                embedded_vectors = self._extract_vectors(response, len(missing_requests))
                for index, vector in zip(cache_misses, embedded_vectors, strict=True):
                    if len(vector) != requests[index].output_dimensionality:
                        raise GeminiEmbeddingError("embedding_dimension_mismatch")
                    vectors[index] = vector
                # Cache every validated vector before any downstream database write.
                if self._cache:
                    for index in cache_misses:
                        self._cache.put(keys[index], vectors[index])

        if any(vector is None for vector in vectors):
            raise GeminiEmbeddingError("embedding_response_invalid")
        return [self._record(request, vector) for request, vector in zip(requests, vectors, strict=True)]

    def _validate_embedding_request(self, request: LegalEmbeddingInput) -> None:
        if (
            request.eligibility != "ELIGIBLE"
            or request.structural_eligibility != "ELIGIBLE"
            or request.legal_effect_verification != "VERIFIED"
            or request.activation_decision is None
            or not request.activation_decision.indexing_eligible
            or request.activation_decision.blocked_reason_codes
        ):
            raise GeminiEmbeddingError("embedding_input_blocked")
        self._require_compatible_request(request)
        try:
            # Revalidate copies too: model_copy(update=...) deliberately skips Pydantic validation.
            LegalEmbeddingInput.model_validate(request.model_dump())
        except ValidationError:
            raise GeminiEmbeddingError("embedding_input_blocked") from None
        if request.token_count_status != "VERIFIED" or request.token_count is None:
            raise GeminiEmbeddingError("verified_token_count_required")
        if request.token_count > self.settings.usable_input_tokens:
            raise GeminiEmbeddingError("embedding_input_over_budget")

    @staticmethod
    def _record(request: LegalEmbeddingInput, vector: list[float]) -> GeminiEmbeddingRecord:
        return GeminiEmbeddingRecord(
            chunk_id=request.chunk_id,
            document_id=request.document_id,
            source_sha256=request.source_sha256,
            source_spans=request.source_spans,
            scope_id=request.scope_id,
            scope_category=request.scope_category,
            chunk_type=request.chunk_type,
            amendment_roles=request.amendment_roles,
            model_id=request.model_id,
            model_revision=request.model_revision,
            output_dimensionality=request.output_dimensionality,
            input_policy_version=request.input_policy_version,
            embedding_text_sha256=request.embedding_text_sha256,
            token_count=request.token_count,
            token_count_status=request.token_count_status,
            structural_eligibility=request.structural_eligibility,
            legal_effect_verification=request.legal_effect_verification,
            retrieval_eligibility=request.retrieval_eligibility,
            review_flags=request.review_flags,
            processing_status="EMBEDDED",
            activation_decision=request.activation_decision,
            vector=vector,
        )

    def _embed_call_many(self, requests: list[LegalEmbeddingInput]) -> object:
        from google.genai import types

        return self._get_client().models.embed_content(
            model=requests[0].model_id,
            contents=[
                types.Content(parts=[types.Part.from_text(text=request.embedding_text)])
                for request in requests
            ],
            # Gemini Developer API does not support auto_truncate. embed() requires a
            # verified count for this exact text and rejects inputs over the local budget.
            config=types.EmbedContentConfig(
                output_dimensionality=requests[0].output_dimensionality
            ),
        )

    def _request(
        self,
        call: Callable[[], object],
        *,
        operation: str,
        token_reservation: int = 0,
        token_status: str = "UNAVAILABLE",
        response_tokens: Callable[[object], int | None] | None = None,
        input_item_count: int = 1,
        endpoint: str = "embed_content",
    ) -> object:
        def rate_limited_call() -> object:
            interval = self.settings.min_request_interval_seconds
            with self._rate_lock:
                now = time.monotonic()
                delay = max(0.0, interval - (now - self._last_request_at))
                if delay:
                    self._sleep(delay)
                self._last_request_at = time.monotonic()
            return call()

        try:
            return self.runtime.request(
                rate_limited_call,
                model=self.settings.model,
                operation=operation,
                max_attempts=self.settings.max_attempts,
                initial_backoff_seconds=self.settings.initial_backoff_seconds,
                max_backoff_seconds=self.settings.max_backoff_seconds,
                classify_error=_runtime_failure,
                token_reservation=token_reservation,
                token_status=token_status,
                before_attempt=self.on_request,
                response_tokens=response_tokens,
                input_item_count=input_item_count,
                endpoint=endpoint,
            )
        except RequestReservationError as exc:
            raise exc.original_error from None
        except GeminiEmbeddingError:
            raise
        except Exception as exc:
            raise _classify_provider_error(exc) from None

    def _get_client(self) -> object:
        if self._client is None:
            try:
                from google import genai
                from google.genai import types
            except ImportError as exc:  # pragma: no cover - dependency check covers deployments
                raise GeminiEmbeddingError("google_genai_sdk_unavailable") from exc
            self._client = genai.Client(
                vertexai=False, api_key=self.settings.api_key,
                http_options=types.HttpOptions(
                    api_version="v1beta", timeout=self.settings.timeout_ms,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        return self._client

    def _require_live_configuration(self) -> None:
        try:
            self.settings.require_live_configuration()
        except RuntimeError as exc:
            raise GeminiEmbeddingError("live_embedding_request_not_configured") from exc

    def _require_compatible_request(self, request: LegalEmbeddingInput) -> None:
        if (
            request.model_id != self.settings.model
            or request.model_revision != self.settings.model_revision
            or request.output_dimensionality != self.settings.output_dimensionality
            or request.input_policy_version != self.settings.input_policy_version
        ):
            raise GeminiEmbeddingError("embedding_configuration_mismatch")

    def _extract_vector(self, response: object) -> list[float]:
        return self._extract_vectors(response, 1)[0]

    def _extract_vectors(self, response: object, expected_count: int) -> list[list[float]]:
        embeddings = getattr(response, "embeddings", None)
        if not embeddings or len(embeddings) != expected_count:
            raise GeminiEmbeddingError("embedding_response_invalid")
        return [self._validate_vector(getattr(item, "values", None)) for item in embeddings]

    @staticmethod
    def _validate_vector(values: object) -> list[float]:
        if not isinstance(values, (list, tuple)) or not all(
            not isinstance(value, bool)
            and isinstance(value, int | float)
            and math.isfinite(value)
            for value in values
        ):
            raise GeminiEmbeddingError("embedding_response_invalid")
        return [float(value) for value in values]

    def _key_lock(self, key: str) -> threading.Lock:
        with self._key_locks_lock:
            return self._key_locks.setdefault(key, threading.Lock())


def _classify_provider_error(exc: Exception) -> GeminiEmbeddingError:
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return GeminiEmbeddingError("provider_timeout", retryable=True)
    if isinstance(exc, (httpx.TransportError, ConnectionError)):
        return GeminiEmbeddingError("provider_unavailable", retryable=True)
    response = getattr(exc, "response", None)
    status = (
        getattr(exc, "status_code", None)
        or getattr(exc, "code", None)
        or getattr(response, "status_code", None)
    )
    headers = getattr(response, "headers", None)
    retry_after = _retry_after_seconds(headers)
    if status == 429:
        if retry_after is not None and retry_after > MAX_RETRY_AFTER_SECONDS:
            # A long quota wait would outlive the ingestion lease. Let the worker
            # finish partial and resume from its durable checkpoint after reset.
            return GeminiEmbeddingError("provider_quota_pause")
        return GeminiEmbeddingError(
            "provider_rate_limited", retryable=True, retry_after_seconds=retry_after
        )
    if status in {408, 500, 502, 503, 504}:
        return GeminiEmbeddingError("provider_unavailable", retryable=True)
    if isinstance(status, int) and status >= 500:
        return GeminiEmbeddingError("provider_unavailable", retryable=True)
    return GeminiEmbeddingError("provider_request_rejected")


def _retry_after_seconds(headers: object) -> float | None:
    if headers is None:
        return None
    raw = headers.get("Retry-After", "")
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        try:
            deadline = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        seconds = (deadline - datetime.now(UTC)).total_seconds()
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _runtime_failure(exc: Exception) -> RequestFailure:
    error = _classify_provider_error(exc)
    return RequestFailure(
        category=error.category,
        retryable=error.retryable,
        retry_after_seconds=error.retry_after_seconds,
    )


def _read_total_tokens(response: object) -> int | None:
    value = getattr(response, "total_tokens", None)
    if value is None:
        value = getattr(response, "totalTokens", None)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _read_usage_tokens(response: object) -> int | None:
    usage = getattr(response, "usage_metadata", None)
    value = getattr(usage, "prompt_token_count", None) if usage is not None else None
    if value is None and usage is not None:
        value = getattr(usage, "total_token_count", None)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
