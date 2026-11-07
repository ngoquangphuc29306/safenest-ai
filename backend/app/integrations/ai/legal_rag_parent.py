"""Parent-process wiring for Legal RAG reads: bounded database timeouts, the approved corpus->namespace binding and
the opt-in broker factory handed to ``ContractWorker``. Nothing here runs in the isolated child and nothing is enabled
by default: with no ``LEGAL_RAG_RETRIEVAL_ENABLED=true`` no manifest is read, no client is built and no broker exists.

Timeout honesty: httpx phase timeouts bound each *phase* of a request, not its total wall time. A server that sends
a response in small pieces resets the read timeout with every piece and can keep a call alive for longer than
``phase_timeout_bound_seconds``, which is therefore a bound under *normal* phase behaviour and NOT a hard upper bound.
Nothing here cancels work already running inside PostgreSQL either; a server-side ``statement_timeout`` for the service
role is a database-owner decision and is NOT configured by this code. The parent's own wait is the only hard limit.
"""

from __future__ import annotations

import json
import math
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from supabase import ClientOptions, create_client

from app.core.config import GeminiEmbeddingSettings, get_supabase_settings
from app.integrations.ai.legal_rag_boundary import (
    RetrievalBroker,
    RetrievalPolicy,
    RetrievalRefused,
    retrieval_metadata,
)
from app.repositories.legal_vectors import SupabaseLegalVectorRepository
from app.schemas.legal_ingestion import VectorNamespace

_NAMESPACE_ID = re.compile(r"^[0-9a-f]{64}$")
MAX_SECONDS = 60.0
BACKOFF_JITTER = 1.5  # SupabaseLegalVectorRepository sleeps min(4, 0.5 * 2**attempt) * (0.5 + random()) <= 1.5x


def _seconds(name: str, value: object, *, maximum: float = MAX_SECONDS) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 < value <= maximum:
        raise ValueError(f"{name} must be a finite number of seconds in (0, {maximum:g}]")
    return float(value)


def _parse(environ: Mapping[str, str], name: str, convert, default):
    raw = environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return convert(raw)
    except ValueError:
        raise ValueError(f"{name} is not a valid value") from None


@dataclass(frozen=True)
class LegalRagDatabaseSettings:
    connect_timeout_seconds: float = 2.0
    write_timeout_seconds: float = 2.0
    read_timeout_seconds: float = 5.0
    pool_timeout_seconds: float = 1.0
    max_attempts: int = 2
    max_total_seconds: float = 30.0

    def __post_init__(self):
        for name in ("connect_timeout_seconds", "write_timeout_seconds", "read_timeout_seconds",
                     "pool_timeout_seconds"):
            _seconds(name, getattr(self, name))
        _seconds("max_total_seconds", self.max_total_seconds, maximum=300.0)
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 3:
            raise ValueError("max_attempts must be an integer between 1 and 3")
        if self.phase_timeout_bound_seconds > self.max_total_seconds:
            raise ValueError("database timeouts and retries exceed max_total_seconds")

    @property
    def per_attempt_seconds(self) -> float:
        """One repository attempt if every httpx phase runs to its own timeout."""
        return (self.connect_timeout_seconds + self.write_timeout_seconds
                + self.read_timeout_seconds + self.pool_timeout_seconds)

    @property
    def phase_timeout_bound_seconds(self) -> float:
        """One read under the phase timeouts plus the repository's capped backoff. NOT a hard bound (slow-drip)."""
        backoff = sum(min(4.0, 0.5 * 2 ** attempt) * BACKOFF_JITTER for attempt in range(self.max_attempts - 1))
        return self.max_attempts * self.per_attempt_seconds + backoff

    def httpx_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(connect=self.connect_timeout_seconds, read=self.read_timeout_seconds,
                             write=self.write_timeout_seconds, pool=self.pool_timeout_seconds)

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> LegalRagDatabaseSettings:
        defaults = cls()
        return cls(
            connect_timeout_seconds=_parse(environ, "LEGAL_RAG_DB_CONNECT_TIMEOUT_SECONDS", float, defaults.connect_timeout_seconds),
            write_timeout_seconds=_parse(environ, "LEGAL_RAG_DB_WRITE_TIMEOUT_SECONDS", float, defaults.write_timeout_seconds),
            read_timeout_seconds=_parse(environ, "LEGAL_RAG_DB_READ_TIMEOUT_SECONDS", float, defaults.read_timeout_seconds),
            pool_timeout_seconds=_parse(environ, "LEGAL_RAG_DB_POOL_TIMEOUT_SECONDS", float, defaults.pool_timeout_seconds),
            max_attempts=_parse(environ, "LEGAL_RAG_DB_MAX_ATTEMPTS", int, defaults.max_attempts),
            max_total_seconds=_parse(environ, "LEGAL_RAG_DB_MAX_TOTAL_SECONDS", float, defaults.max_total_seconds),
        )


@dataclass(frozen=True)
class LegalRagRetrievalSettings:
    enabled: bool = False
    corpus_version: str = ""
    namespace_id: str = ""  # the owner-approved namespace hash, pinned; never derived from corpus_version
    namespace_manifest: Path | None = None
    retrieval_timeout_seconds: float = 10.0
    database: LegalRagDatabaseSettings = field(default_factory=LegalRagDatabaseSettings)

    def __post_init__(self):
        if not self.enabled:
            return
        if not self.corpus_version.strip() or len(self.corpus_version) > 50:
            raise ValueError("LEGAL_RAG_CORPUS_VERSION must be 1-50 characters")
        if not _NAMESPACE_ID.fullmatch(self.namespace_id):
            raise ValueError("LEGAL_RAG_NAMESPACE_ID must be 64 lowercase hexadecimal characters")
        if self.namespace_manifest is None:
            raise ValueError("LEGAL_RAG_NAMESPACE_MANIFEST is required")
        timeout = _seconds("retrieval_timeout_seconds", self.retrieval_timeout_seconds)
        # The parent must wait long enough for one full attempt to finish, and never longer than the repository's own
        # phase bound: waiting more than that has no basis, waiting less abandons reads the database would complete.
        if not self.database.per_attempt_seconds <= timeout <= self.database.phase_timeout_bound_seconds:
            raise ValueError("LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS must lie between one database attempt "
                             "and the repository phase bound")

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> LegalRagRetrievalSettings:
        flag = environ.get("LEGAL_RAG_RETRIEVAL_ENABLED", "")
        if flag not in {"", "true", "false"}:
            raise ValueError("LEGAL_RAG_RETRIEVAL_ENABLED must be exactly true or false")
        if flag != "true":
            return cls()
        missing = [name for name in ("LEGAL_RAG_CORPUS_VERSION", "LEGAL_RAG_NAMESPACE_ID", "LEGAL_RAG_NAMESPACE_MANIFEST")
                   if not environ.get(name)]
        if missing:
            raise ValueError("Legal RAG retrieval is enabled but not configured: " + ", ".join(missing))
        return cls(
            enabled=True, corpus_version=environ["LEGAL_RAG_CORPUS_VERSION"], namespace_id=environ["LEGAL_RAG_NAMESPACE_ID"],
            namespace_manifest=Path(environ["LEGAL_RAG_NAMESPACE_MANIFEST"]),
            retrieval_timeout_seconds=_parse(environ, "LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS", float, 10.0),
            database=LegalRagDatabaseSettings.from_env(environ),
        )


def build_bounded_client(url: str, key: str, database: LegalRagDatabaseSettings):
    """A parent-only service-role client with explicit httpx phase timeouts. Constructing it performs no I/O."""
    return create_client(url, key, options=ClientOptions(
        auto_refresh_token=False, persist_session=False, postgrest_client_timeout=database.httpx_timeout()))


def default_repository(client, database: LegalRagDatabaseSettings) -> SupabaseLegalVectorRepository:
    return SupabaseLegalVectorRepository(client, max_attempts=database.max_attempts)


def load_approved_namespace(settings: LegalRagRetrievalSettings,
                            embedding: GeminiEmbeddingSettings | None = None) -> VectorNamespace:
    """The namespace payload comes from an owner-approved manifest and must hash to the pinned id and agree with the
    Gemini settings; any doubt fails closed. Error messages never include manifest content."""
    embedding = embedding or GeminiEmbeddingSettings()
    try:
        raw = json.loads(Path(settings.namespace_manifest).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        raise ValueError("approved namespace manifest is unreadable") from None
    try:
        namespace = VectorNamespace.model_validate(raw.get("namespace", raw) if isinstance(raw, dict) else None)
    except Exception:  # noqa: BLE001
        raise ValueError("approved namespace manifest is invalid") from None
    if namespace.namespace_id != settings.namespace_id:
        raise ValueError("approved namespace does not match the pinned namespace id")
    if (namespace.model_id, namespace.model_revision, namespace.output_dimensionality,
            namespace.input_policy_version, namespace.usable_input_tokens) != (
            embedding.model, embedding.model_revision, embedding.output_dimensionality,
            embedding.input_policy_version, embedding.usable_input_tokens):
        raise ValueError("approved namespace does not match the Gemini embedding settings")
    return namespace


def _service_role_client_factory(database: LegalRagDatabaseSettings) -> Callable[[], object]:
    def create():
        config = get_supabase_settings()
        if config.missing_fields:
            raise RuntimeError("Supabase is not configured")
        return build_bounded_client(config.url, config.service_role_key, database)

    return create


def build_retrieval_factory(
    settings: LegalRagRetrievalSettings, *, embedding: GeminiEmbeddingSettings | None = None,
    client_factory: Callable[[], object] | None = None,
    repository_factory: Callable[[object, LegalRagDatabaseSettings], object] | None = None,
    policy_factory: Callable[[VectorNamespace], RetrievalPolicy] | None = None,
) -> Callable[[object], RetrievalBroker] | None:
    """None when disabled. Otherwise verify the approved namespace now (startup) and return ``factory(context)``,
    which builds one parent-owned broker per review. The client is created lazily, once per process; the review's
    corpus label must equal the approved one or the factory refuses before touching any client."""
    if not settings.enabled:
        return None
    namespace = load_approved_namespace(settings, embedding)
    make_client = client_factory or _service_role_client_factory(settings.database)
    make_repository = repository_factory or default_repository
    make_policy = policy_factory or RetrievalPolicy.for_mvp_review
    lock = threading.Lock()
    holder: list = []

    def client():
        with lock:
            if not holder:
                holder.append(make_client())
            return holder[0]

    def factory(context) -> RetrievalBroker:
        if context.corpus_version != settings.corpus_version:
            raise RetrievalRefused("RETRIEVAL_CORPUS_MISMATCH")
        try:
            return RetrievalBroker(
                make_repository(client(), settings.database), make_policy(namespace),
                metadata=retrieval_metadata(namespace, context.corpus_version), require_fence=True)
        except RetrievalRefused:
            raise
        except Exception:  # noqa: BLE001 - never surface connection errors, URLs or keys
            raise RetrievalRefused("RETRIEVAL_UNAVAILABLE") from None

    factory.corpus_version = settings.corpus_version  # lets the worker refuse a mismatching review corpus at startup
    return factory


@dataclass(frozen=True)
class RetrievalWiring:
    """What ``ContractWorker`` needs: both None when the feature is off, both set (and consistent) when it is on."""

    factory: Callable[[object], RetrievalBroker] | None = None
    retrieval_timeout_seconds: float | None = None


def retrieval_wiring_from_env(environ: Mapping[str, str]) -> RetrievalWiring:
    """Worker entry point helper: OFF unless LEGAL_RAG_RETRIEVAL_ENABLED is exactly ``true`` (then fully validated)."""
    settings = LegalRagRetrievalSettings.from_env(environ)
    factory = build_retrieval_factory(settings)
    return RetrievalWiring(factory, settings.retrieval_timeout_seconds if factory is not None else None)
