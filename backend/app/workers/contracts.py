"""Review and deletion execution with database lease fencing, never HTTP background tasks."""

import logging
import math
from contextlib import nullcontext
from typing import Literal
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, Field

from app.core.review_config import ReviewSettings
from app.integrations.ai.adapter import AIAdapter, AnalysisContext
from app.integrations.ai.provenance import tracing
from app.integrations.supabase.contract_storage import ContractStorage
from app.repositories.reviews import ReviewRepository
from app.schemas.reviews import LegalReference
from app.services.review_reports import InvalidCandidate, generate_validated_report
from app.workers.bounded_ai import (
    DEFAULT_RETRIEVAL_TIMEOUT_SECONDS,
    BoundedAdapter,
    TransientAIError,
)
from app.workers.failure_diagnostics import clean, describe, log_failure
from app.workers.journal_workspaces import JournalWorkspace, recover_journals
from app.workers.provenance import ProvenanceRecorder
from app.workers.workspaces import remove_contract_workspaces

logger = logging.getLogger(__name__)


class ReviewTask(BaseModel):
    job_id: UUID
    review_id: UUID
    contract_id: UUID
    owner_id: UUID
    lease_token: UUID
    corpus_version: str
    storage_path: str
    content_type: str
    size_bytes: int = Field(ge=1, le=20 * 1024 * 1024)
    attempt_count: int = Field(ge=1)
    run_id: UUID
    # Absent from tasks claimed before migration 0019; an unknown value is refused before any analysis.
    schema_version: Literal["1.0", "1.1"] = "1.0"


class ContractWorker:
    def __init__(
        self,
        repository: ReviewRepository,
        storage: ContractStorage,
        adapter: AIAdapter,
        settings: ReviewSettings,
        *,
        bounded: bool = True,
        resolve_references=None,
        cleanup_workspaces=remove_contract_workspaces,
        retrieval_factory=None,
        retrieval_timeout_seconds=None,
    ):
        if retrieval_factory is not None and not bounded:
            raise ValueError("Legal RAG retrieval requires the isolated bounded child process")
        if retrieval_timeout_seconds is not None and retrieval_factory is None:
            raise ValueError("A retrieval timeout was configured without a retrieval factory")
        if retrieval_factory is not None:
            # One read must fit strictly inside one AI attempt; the job and attempt deadlines still cap the sum.
            effective = DEFAULT_RETRIEVAL_TIMEOUT_SECONDS if retrieval_timeout_seconds is None else retrieval_timeout_seconds
            if (isinstance(effective, bool) or not isinstance(effective, (int, float)) or not math.isfinite(effective)
                    or not 0 < effective < settings.ai_timeout_seconds):
                raise ValueError("The retrieval timeout must be positive and shorter than one AI attempt")
        corpus = getattr(retrieval_factory, "corpus_version", None)
        if corpus is not None and settings.corpus_version.strip() and corpus != settings.corpus_version:
            # Otherwise every review would run and silently lose its legal retrieval (RETRIEVAL_CORPUS_MISMATCH).
            raise ValueError("The review corpus version differs from the Legal RAG retrieval corpus version")
        self.repository = repository
        self.storage = storage
        # The parent-owned broker factory is optional; None keeps the legacy adapter path byte-for-byte.
        timeout = {} if retrieval_timeout_seconds is None else {"retrieval_timeout_seconds": retrieval_timeout_seconds}
        self.adapter = BoundedAdapter(adapter, retrieval=retrieval_factory, **timeout) if bounded else adapter
        # An adapter may declare a single candidate attempt (no whole-pipeline regeneration); everyone else keeps two.
        self.candidate_attempts = getattr(adapter, "candidate_attempts", 2)
        self.settings = settings
        self.worker_id = uuid4()
        self.cleanup_workspaces = cleanup_workspaces
        # No fabricated citations while corpus pipeline is pending. A real resolver must be
        # backend-owned and query the pinned verified-active corpus, never trust LLM IDs.
        self.resolve_references = resolve_references or self._no_references

    @staticmethod
    def _no_references(keywords: list[str], corpus_version: str) -> list[LegalReference]:
        return []

    def _release(self, execution_id, token, host_id, job_id, contract_id):
        if (
            self.repository.rpc(
                "release_review_execution",
                p_execution_id=str(execution_id),
                p_lease_token=str(token),
                p_host_id=str(host_id),
                p_job_id=str(job_id),
                p_contract_id=str(contract_id),
            )
            is not True
        ):
            raise RuntimeError("Execution cleanup acknowledgement rejected")

    def recover_executions(self):
        def acknowledge(state):
            self._release(
                state["workspace_id"],
                state["identity"]["lease_token"],
                state["host_id"],
                state["identity"]["job_id"],
                state["identity"]["contract_id"],
            )

        return recover_journals("execution", apply=True, acknowledge=acknowledge)

    def _current(self, execution):
        if (
            self.repository.rpc(
                "review_execution_is_current",
                p_execution_id=str(execution.id),
                p_lease_token=execution.identity["lease_token"],
            )
            is not True
        ):
            raise StaleExecution()

    def review_once(self) -> bool:
        self.recover_executions()
        raw = self.repository.rpc(
            "claim_review_job_v2",
            p_worker_id=str(self.worker_id),
            p_lease_seconds=self.settings.lease_seconds,
        )
        if raw is None:
            return False
        task = ReviewTask.model_validate(raw)
        execution = JournalWorkspace(
            "execution",
            {
                "job_id": str(task.job_id),
                "contract_id": str(task.contract_id),
                "lease_token": str(task.lease_token),
            },
        )
        execution.acknowledge = lambda: self._release(
            execution.id, task.lease_token, execution.host_id, task.job_id, task.contract_id
        )
        with execution:
            if (
                self.repository.rpc(
                    "activate_review_execution",
                    p_execution_id=str(execution.id),
                    p_job_id=str(task.job_id),
                    p_lease_token=str(task.lease_token),
                    p_host_id=execution.host_id,
                )
                is not True
            ):
                return True
            try:
                extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[
                    task.content_type
                ]
                if task.storage_path != f"{task.owner_id}/{task.contract_id}/source.{extension}":
                    raise ValueError("Invalid private source path")
                self._current(execution)
                self.storage.ensure_private()
                source = self.storage.download(task.storage_path, task.size_bytes)
                self._current(execution)
                context = AnalysisContext(
                    task.review_id,
                    task.contract_id,
                    task.corpus_version,
                    source,
                    task.content_type,
                    self.settings.ai_timeout_seconds,
                    str(execution.path),
                    task.run_id,
                    schema_version=task.schema_version,
                )
                session = (
                    self.adapter.session(context)
                    if isinstance(self.adapter, BoundedAdapter)
                    else nullcontext(self.adapter)
                )
                with tracing(ProvenanceRecorder(self.repository, task)), session as adapter:
                    report, status = generate_validated_report(
                        FencedAdapter(adapter, lambda: self._current(execution)),
                        context,
                        self.resolve_references,
                        candidate_attempts=self.candidate_attempts,
                    )
                self._current(execution)
                self._finish(
                    task,
                    status,
                    "DOCUMENT_UNREADABLE" if report is None else None,
                    report.model_dump(mode="json") if report is not None else None,
                )
            except StaleExecution:
                pass
            except InvalidCandidate as exc:
                log_failure(logger, task.review_id, "candidate_validation", describe(exc))
                self._finish(task, "failed", "SCHEMA_VALIDATION_FAILED", None)
            except (TimeoutError, TransientAIError, httpx.TransportError) as exc:
                # Retry classification uses exception type only, never a raw provider message.
                code = "LLM_TIMEOUT" if isinstance(exc, TimeoutError) else "PIPELINE_ERROR"
                log_failure(logger, task.review_id, "retry", [*describe(exc), *clean(getattr(exc, "child_diagnostic", None))])
                self.repository.rpc(
                    "retry_review_job",
                    p_job_id=str(task.job_id),
                    p_lease_token=str(task.lease_token),
                    p_error_code=code,
                    p_delay_seconds=min(60, 2 ** min(task.attempt_count, 5)),
                )
            except Exception as exc:
                # Class names, codes and code locations only (never messages or payloads); see failure_diagnostics.
                log_failure(logger, task.review_id, "pipeline", [*describe(exc), *clean(getattr(exc, "child_diagnostic", None))])
                self._finish(task, "failed", "PIPELINE_ERROR", None)
        return True

    def _finish(self, task: ReviewTask, status: str, error: str | None, report: dict | None):
        accepted = self.repository.rpc(
            "finish_review_job",
            p_job_id=str(task.job_id),
            p_lease_token=str(task.lease_token),
            p_status=status,
            p_error_code=error,
            p_report=report,
        )
        if accepted is not True:
            # Lease expired or deletion accepted: never force a write or resurrect the report.
            logger.info("review_result_obsolete job_id=%s", task.job_id)

    def deletion_once(self) -> bool:
        self.recover_executions()
        raw = self.repository.rpc(
            "claim_contract_deletion", p_lease_seconds=self.settings.lease_seconds
        )
        if raw is None:
            return False
        deletion_id = UUID(raw["deletion_request_id"])
        token = UUID(raw["lease_token"])
        prefix = f"{UUID(raw['owner_id'])}/{UUID(raw['contract_id'])}/"
        success = False
        try:
            paths = raw["storage_paths"]
            if not isinstance(paths, list) or not paths:
                raise ValueError("Invalid deletion manifest")
            # Validate the entire manifest BEFORE deleting any object, never a prefix/bucket.
            for path in paths:
                if (
                    not isinstance(path, str)
                    or not path.startswith(prefix)
                    or any(part in {"", ".", ".."} for part in path.split("/"))
                    or "\\" in path
                ):
                    raise ValueError("Invalid deletion path")
            self.cleanup_workspaces(UUID(raw["contract_id"]))
            self.storage.ensure_private()
            for path in dict.fromkeys(paths):
                self.storage.remove(path)
            success = True
        except Exception:
            logger.warning("contract_deletion_retry_required deletion_request_id=%s", deletion_id)
        # Database completion purges rows atomically only after every private object succeeds.
        self.repository.rpc(
            "finish_contract_deletion",
            p_deletion_id=str(deletion_id),
            p_lease_token=str(token),
            p_success=success,
        )
        return True


class StaleExecution(Exception):
    """Revoked/expired/tombstoned: do not start another provider operation."""


class FencedAdapter:
    def __init__(self, adapter, check):
        self.adapter, self.check = adapter, check

    def analyze(self, context, *, regeneration=False):
        self.check()
        return self.adapter.analyze(context, regeneration=regeneration)
