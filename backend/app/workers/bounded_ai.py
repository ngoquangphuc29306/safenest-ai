"""Hard deadline and parent-owned temporary workspace for a child adapter.

Normal completion and timeout remove scratch; parent death stops the child.
OS-locked manifests support conservative local orphan recovery after restart.
"""

import contextlib
import json
import multiprocessing
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, replace
from pathlib import Path

from app.integrations.ai.adapter import AIAdapter, AnalysisContext, AnalysisEvidence, PipelineOutput
from app.integrations.ai.provenance import MetadataEvent, ProvenanceError, event_sink, tracing
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.workers.ai_child_entrypoint import isolate_process
from app.workers.review_deadlines import ReviewDeadline
from app.workers.workspaces import ManagedAIWorkspace, child_workspace

# Transport guard, not an extra Pydantic field limit. Prototype setting requires review.
MAX_PIPE_BYTES = 16 * 1024 * 1024


class TransientAIError(Exception):
    """Adapter signals a retryable dependency failure without embedding provider payloads."""


def _child(connection, adapter: AIAdapter, context: AnalysisContext, regeneration: bool):
    try:
        if context.work_dir is None:
            raise ValueError("Managed workspace required")
        parent = multiprocessing.parent_process()
        if parent is not None:

            def stop_when_orphaned():
                parent.join()
                os._exit(1)

            threading.Thread(target=stop_when_orphaned, daemon=True).start()
        tempfile.tempdir = context.work_dir
        for variable in ("TEMP", "TMP", "TMPDIR"):
            os.environ[variable] = context.work_dir
        # Provider libraries must not print private input, raw exceptions or credentials.
        with (
            child_workspace(context.work_dir),
            open(os.devnull, "w") as sink,
            contextlib.redirect_stdout(sink),
            contextlib.redirect_stderr(sink),
        ):
            def send_event(event):
                connection.send_bytes(json.dumps({"event": event.model_dump(mode="json")}).encode("utf-8"))
                if not connection.poll(context.timeout_seconds):
                    raise TimeoutError("Metadata acknowledgement deadline")
                ack = json.loads(connection.recv_bytes(1024))
                if ack != {"ack": str(event.call_id), "kind": event.kind}:
                    raise ProvenanceError("Metadata acknowledgement rejected")

            try:
                with tracing(send_event, int(regeneration)):
                    output = adapter.analyze(context, regeneration=regeneration)
                result = {"candidate": output.candidate, "evidence": asdict(output.evidence)}
            except TimeoutError:
                result = {"error": "LLM_TIMEOUT"}
            except TransientAIError:
                result = {"error": "TRANSIENT"}
            except Exception:
                result = {"error": "PIPELINE_ERROR"}
            try:
                data = json.dumps(result, ensure_ascii=False).encode("utf-8")
            except Exception:
                data = b'{"error":"PIPELINE_ERROR"}'
            if len(data) > MAX_PIPE_BYTES:
                data = b'{"error":"PIPELINE_ERROR"}'
            connection.send_bytes(data)
    finally:
        connection.close()


class BoundedAdapter:
    def __init__(self, adapter: AIAdapter, *, workspace_root: Path | None = None):
        self.adapter = adapter
        self.workspace_root = workspace_root

    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        # Keep the original one-call interface for existing adapters/callers.
        with self.session(context) as adapter:
            return adapter.analyze(context, regeneration=regeneration)

    @contextlib.contextmanager
    def session(self, context: AnalysisContext, *, deadline: ReviewDeadline | None = None):
        """One private workspace for initial candidate + regeneration, separate bounded children."""
        # Legacy callers have a shared analysis-session cap. A future worker must
        # explicitly inject the SAME job deadline created before claim; this is
        # not a claim that legacy Storage/finish operations are already bounded.
        if deadline is None:
            deadline = ReviewDeadline.start(
                2 * context.timeout_seconds + 10, finalization_reserve=0,
                cleanup_reserve=10, safety_margin=0,
            )
        deadline.remaining()
        if context.work_dir is not None:
            # The worker registered this locked journal before download and owns cleanup/ACK.
            yield _SessionAdapter(self, context, context.work_dir, deadline)
            return
        with ManagedAIWorkspace(
            self.workspace_root, contract_id=context.contract_id, review_id=context.review_id
        ) as workspace:
            yield _SessionAdapter(self, context, str(workspace), deadline)

    def _analyze(self, context: AnalysisContext, regeneration: bool,
                 job_deadline: ReviewDeadline) -> PipelineOutput:
        deadline = time.monotonic() + job_deadline.remaining(cap=context.timeout_seconds)
        mp = multiprocessing.get_context("spawn")
        parent, child = mp.Pipe(duplex=True)
        process = mp.Process(
            target=_child, args=(child, self.adapter, context, regeneration), daemon=True
        )
        isolate_process(process, context.work_dir, max(0, deadline - time.monotonic()))
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            process.start()
            child.close()
            job_deadline.remaining()
            sink = event_sink()
            child_calls = set()
            while True:
                receiver = executor.submit(parent.recv_bytes, MAX_PIPE_BYTES)
                try:
                    data = receiver.result(timeout=max(0, min(
                        deadline-time.monotonic(), job_deadline.remaining(),
                    )))
                except FutureTimeout:
                    raise TimeoutError("LLM_TIMEOUT") from None
                result = json.loads(data)
                if "event" not in result:
                    break
                try:
                    event = MetadataEvent.model_validate(result["event"])
                except Exception:
                    raise ProvenanceError("Invalid child metadata") from None
                # Validation and acceptance belong exclusively to the parent.
                if event.metadata and event.metadata.stage == "backend_validation":
                    raise ProvenanceError("Child cannot validate reports")
                if event.kind == "start":
                    if event.call_id in child_calls:
                        raise ProvenanceError("Child cannot restart an acknowledged operation")
                    child_calls.add(event.call_id)
                elif event.kind == "finish" and event.call_id not in child_calls:
                    raise ProvenanceError("Child cannot finish a parent-owned call")
                if sink:
                    sink(event)
                job_deadline.remaining()
                if time.monotonic() >= deadline:
                    raise TimeoutError("Metadata acknowledgement deadline")
                parent.send_bytes(json.dumps({"ack": str(event.call_id), "kind": event.kind}).encode("utf-8"))
            if result.get("error") == "LLM_TIMEOUT":
                raise TimeoutError("LLM_TIMEOUT")
            if result.get("error") == "TRANSIENT":
                raise TransientAIError("Dependency unavailable")
            if "error" in result:
                raise RuntimeError("PIPELINE_ERROR")
            evidence = result["evidence"]
            if type(evidence["evidence_sufficient"]) is not bool:
                raise ValueError("Invalid evidence")
            pages = {int(k): v for k, v in evidence["pages"].items()}
            if any(k < 1 or not isinstance(v, str) for k, v in pages.items()):
                raise ValueError("Invalid extracted pages")
            uncertain = evidence.get("uncertain_pages", [])
            if not isinstance(uncertain, list) or any(
                type(n) is not int or n not in pages for n in uncertain
            ):
                raise ValueError("Invalid uncertainty pages")
            return PipelineOutput(
                result["candidate"],
                AnalysisEvidence(
                    InputQualityEnum(evidence["input_quality"]),
                    pages,
                    evidence["evidence_sufficient"],
                    OverallRiskLevelEnum(evidence["assessed_risk"]),
                    tuple(uncertain),
                ),
            )
        finally:
            child.close()
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join(5)
                if process.is_alive():
                    process.kill()
                    process.join(5)
                if process.is_alive():
                    raise RuntimeError("AI child termination unconfirmed")
                process.close()
            parent.close()
            executor.shutdown(wait=True, cancel_futures=True)


class _SessionAdapter:
    def __init__(self, bounded: BoundedAdapter, context: AnalysisContext, directory: str,
                 deadline: ReviewDeadline):
        self.bounded = bounded
        self.context = context
        self.directory = directory
        self.deadline = deadline

    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        if context != self.context:
            raise ValueError("Review session identity mismatch")
        return self.bounded._analyze(
            replace(context, work_dir=self.directory), regeneration, self.deadline,
        )
