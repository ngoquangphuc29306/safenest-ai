"""Private, content-free instrumentation. Only the parent worker owns persistence.

The sink is process-local and deliberately absent from the public AI/HTTP schemas.
Adapters instrument trusted transport calls, never candidate-authored metadata.
"""

import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[
    str, Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/+-]*$")
]
Stage = Literal[
    "pdf_extraction",
    "ocr",
    "embedding",
    "retrieval",
    "llm_generation",
    "backend_validation",
    "mock",
]


class ComponentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stage: Stage
    provider: Identifier
    pipeline_version: Identifier
    software_version: Identifier | None = None
    requested_model: Identifier | None = None
    requested_revision: Identifier | None = None
    prompt_version: Identifier | None = None
    corpus_version: Identifier | None = None
    preprocessing_version: Identifier | None = None
    segmenter_id: Identifier | None = None
    segmenter_version: Identifier | None = None
    dimension: Literal[768] | None = None
    embedding_model: Identifier | None = None
    embedding_revision: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")] | None = None
    # Gemini identity: Gemini reports no revision, so none is ever recorded for it.
    input_policy_version: Identifier | None = None
    embedding_namespace_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def identifiers_only(self):
        for value in self.model_dump().values():
            if isinstance(value, str) and value.startswith(
                ("eyJ", "sk-", "sb_secret_", "sb_publishable_")
            ):
                raise ValueError("Credential-shaped metadata is forbidden")
        if (
            self.input_policy_version is not None or self.embedding_namespace_id is not None
        ) and (self.provider != "gemini" or self.stage not in ("embedding", "retrieval")):
            raise ValueError("Gemini embedding identity belongs to gemini embedding/retrieval only")
        if self.embedding_model is not None and self.stage != "retrieval" and (
            self.provider == "gemini"
        ):
            raise ValueError("An index model identity is only valid on the retrieval stage")
        if self.provider == "gemini" and (
            self.stage == "embedding" or self.embedding_model is not None
        ):
            # Not the legacy BKAI shape: no revision, segmenter or preprocessing may be invented.
            required = ["dimension", "corpus_version", "input_policy_version", "embedding_namespace_id"]
            required.append("requested_model" if self.stage == "embedding" else "embedding_model")
            if self.stage == "embedding" and self.embedding_model is not None:
                raise ValueError("Gemini embedding identity must be complete and revision-free")
            forbidden = (
                "requested_revision", "embedding_revision", "preprocessing_version",
                "segmenter_id", "segmenter_version",
            )
            if any(getattr(self, name) is None for name in required) or any(
                getattr(self, name) is not None for name in forbidden
            ):
                raise ValueError("Gemini embedding identity must be complete and revision-free")
        elif self.stage == "embedding" and any(
            getattr(self, name) is None
            for name in (
                "requested_model",
                "requested_revision",
                "corpus_version",
                "preprocessing_version",
                "segmenter_id",
                "segmenter_version",
                "dimension",
            )
        ):
            raise ValueError("Embedding pipeline identity must be complete")
        return self


class MetadataEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    call_id: UUID
    kind: Literal["start", "finish", "reuse"]
    generation_index: int | None = Field(default=None, ge=0, le=1, strict=True)
    operation_id: UUID
    provider_attempt: int = Field(default=1, ge=1, strict=True)
    metadata: ComponentMetadata | None = None
    outcome: Literal["succeeded", "failed", "unknown", "rejected", "not_configured"] | None = None
    reported_model: Identifier | None = None
    reported_revision: Identifier | None = None
    revision_status: Literal["reported", "not_reported", "not_applicable"] = "not_reported"
    candidate_call_id: UUID | None = None
    reused_from_call_id: UUID | None = None
    artifact_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.kind == "start":
            valid = (
                self.metadata is not None
                and self.outcome is None
                and self.reused_from_call_id is None
            )
        elif self.kind == "finish":
            valid = (
                self.metadata is None
                and self.outcome is not None
                and self.reused_from_call_id is None
            )
        else:
            valid = (
                self.metadata is None
                and self.reused_from_call_id is not None
                and self.outcome is None
            )
        if not valid or (self.revision_status == "reported") != (
            self.reported_revision is not None
        ):
            raise ValueError("Invalid metadata event")
        for value in (self.reported_model, self.reported_revision):
            if value and value.startswith(("eyJ", "sk-", "sb_secret_", "sb_publishable_")):
                raise ValueError("Credential-shaped metadata is forbidden")
        return self


class ProvenanceError(RuntimeError):
    """Safe pipeline fault; no metadata, candidate or transport body in the message."""


@dataclass(frozen=True, init=False)
class ParentValidationReceipt:
    """In-process capability issued ONLY by the parent ledger writer after ACK.

    Not a transport schema or a sandbox against malicious trusted Python code.
    Callers cannot construct one from a UUID or from candidate/child JSON.
    """

    call_id: UUID
    candidate_call_id: UUID
    generation_index: int
    job_id: UUID
    lease_token: UUID
    review_id: UUID
    run_id: UUID
    contract_id: UUID
    corpus_version: str
    citation_context_digest: str | None
    report_digest: str
    mock: bool

    def __init__(self):
        raise ProvenanceError("Only the parent recorder can issue a validation receipt")


def _parent_validation_receipt(**values) -> ParentValidationReceipt:
    # Private issuance seam. The recorder calls this only AFTER both persisted ACKs.
    receipt = object.__new__(ParentValidationReceipt)
    for name in ParentValidationReceipt.__dataclass_fields__:
        object.__setattr__(receipt, name, values[name])
    return receipt


@dataclass
class Trace:
    sink: Callable[[MetadataEvent], ParentValidationReceipt | None]
    generation: int = 0
    completed: list[UUID] = field(default_factory=list)


_trace: ContextVar[Trace | None] = ContextVar("review_provenance", default=None)


@contextmanager
def tracing(
    sink: Callable[[MetadataEvent], ParentValidationReceipt | None], generation: int = 0,
) -> Iterator[Trace]:
    state = Trace(sink, generation)
    token = _trace.set(state)
    try:
        yield state
    finally:
        _trace.reset(token)


@contextmanager
def generation(index: int):
    state = _trace.get()
    previous = state.generation if state else 0
    if state:
        state.generation = index
    try:
        yield
    finally:
        if state:
            state.generation = previous


@dataclass
class Receipt:
    reported_model: str | None = None
    reported_revision: str | None = None
    outcome: str = "succeeded"
    artifact_digest: str | None = None
    _validation: ParentValidationReceipt | None = field(default=None, init=False, repr=False)

    def accepted_validation(self) -> ParentValidationReceipt:
        if (self._validation is None or self.outcome != "succeeded"
                or self.artifact_digest != self._validation.report_digest):
            raise ProvenanceError("Acknowledged parent validation receipt unavailable")
        return self._validation


@contextmanager
def operation(
    metadata: ComponentMetadata,
    *,
    operation_id: UUID | None = None,
    provider_attempt: int = 1,
    shared: bool = False,
):
    state = _trace.get()
    receipt = Receipt()
    if state is None:
        yield receipt
        return
    call_id = uuid4()
    identity = dict(
        call_id=call_id,
        operation_id=operation_id or call_id,
        provider_attempt=provider_attempt,
        generation_index=None if shared else state.generation,
    )
    # A missing/lost ACK raises BEFORE the body (and hence before any provider I/O).
    state.sink(MetadataEvent(kind="start", metadata=metadata, **identity))
    try:
        yield receipt
    except BaseException:
        # A transport failure cannot prove whether the provider completed its request.
        state.sink(MetadataEvent(kind="finish", outcome="unknown", **identity))
        raise
    else:
        acknowledged = state.sink(
            MetadataEvent(
                kind="finish",
                outcome=receipt.outcome,
                reported_model=receipt.reported_model,
                reported_revision=receipt.reported_revision,
                artifact_digest=receipt.artifact_digest,
                revision_status=(
                    "reported"
                    if receipt.reported_revision
                    else "not_reported"
                    if metadata.requested_model
                    else "not_applicable"
                ),
                **identity,
            )
        )
        if isinstance(acknowledged, ParentValidationReceipt):
            if (
                metadata.stage != "backend_validation" or receipt.outcome != "succeeded"
                or acknowledged.call_id != call_id
                or acknowledged.generation_index != identity["generation_index"]
                or acknowledged.corpus_version != metadata.corpus_version
                or acknowledged.report_digest != receipt.artifact_digest
            ):
                raise ProvenanceError("Parent validation acknowledgement identity mismatch")
            receipt._validation = acknowledged
        if metadata.stage in {"pdf_extraction", "ocr"} and receipt.outcome == "succeeded":
            state.completed.append(call_id)


def extraction_calls() -> list[str]:
    state = _trace.get()
    return [str(value) for value in state.completed] if state else []


def reuse_extraction(call_ids: list[str]) -> None:
    state = _trace.get()
    if state:
        for source in call_ids:
            identity = uuid4()
            state.sink(
                MetadataEvent(
                    kind="reuse",
                    call_id=identity,
                    operation_id=identity,
                    generation_index=state.generation,
                    reused_from_call_id=UUID(source),
                )
            )


def event_sink() -> Callable[[MetadataEvent], ParentValidationReceipt | None] | None:
    state = _trace.get()
    return state.sink if state else None


def report_digest(report: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            report,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
