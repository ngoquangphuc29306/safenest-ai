"""Hard deadline and parent-owned temporary workspace for a child adapter.

Normal completion and timeout remove scratch; parent death stops the child.
OS-locked manifests support conservative local orphan recovery after restart.
"""

import contextlib
import contextvars
import json
import math
import multiprocessing
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, replace
from pathlib import Path

from pydantic import ValidationError

from app.integrations.ai import telemetry
from app.integrations.ai.adapter import AIAdapter, AnalysisContext, AnalysisEvidence, PipelineOutput
from app.integrations.ai.provenance import MetadataEvent, ProvenanceError, event_sink, tracing
from app.integrations.ai.retrieval_channel import install_transport
from app.schemas.coverage import CoverageDraft
from app.schemas.reference_passages import ReferenceDraft
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.workers.ai_child_entrypoint import isolate_process
from app.workers.failure_diagnostics import clean as clean_diagnostic
from app.workers.failure_diagnostics import describe as describe_failure
from app.workers.review_deadlines import ReviewDeadline
from app.workers.workspaces import ManagedAIWorkspace, child_workspace

# Transport guard, not an extra Pydantic field limit. Prototype setting requires review.
MAX_PIPE_BYTES = 16 * 1024 * 1024
# Retrieval requests are small JSON reads; responses carry public legal text. Both are checked per message.
MAX_RETRIEVAL_REQUEST_BYTES = 1024 * 1024
MAX_RETRIEVAL_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_HUNG_RETRIEVALS = 4
DEFAULT_RETRIEVAL_TIMEOUT_SECONDS = 10.0  # per database read, before attempt/job deadlines
_SAFE_RETRIEVAL_CODE = re.compile(r"^[A-Z0-9_]{1,64}$")
_hung_calls: list[threading.Thread] = []
_hung_lock = threading.Lock()


def classify_child_message(message) -> str:
    """Closed child->parent message types: event, retrieval_request, final. Anything else is a protocol breach."""
    if isinstance(message, dict):
        keys = frozenset(message)
        if keys == {"event"}:
            return "event"
        if keys == {"retrieval_request"}:
            return "retrieval_request"
        # "diagnostic" is only ever re-sanitized by the parent (failure_diagnostics.clean); no other key is accepted.
        if keys in (frozenset({"candidate", "evidence"}), frozenset({"candidate", "evidence", "coverage"}),
                    frozenset({"candidate", "evidence", "references"}),
                    frozenset({"candidate", "evidence", "coverage", "references"}),
                    frozenset({"error"}), frozenset({"error", "diagnostic"})):
            return "final"
    raise ProvenanceError("Invalid child message")


def parse_coverage_draft(raw) -> CoverageDraft:
    """Parent side: the child's coverage JSON must be exactly a ``CoverageDraft`` (closed model, bounded sizes)."""
    if not isinstance(raw, dict):
        raise ValueError("Invalid coverage")
    try:
        return CoverageDraft.model_validate(raw)
    except ValidationError:
        raise ValueError("Invalid coverage") from None

def parse_reference_draft(raw) -> ReferenceDraft | None:
    """Parent side: the child's reference ids must be exactly a ``ReferenceDraft``. Anything else is dropped (the passages are an
    optional extra, so a malformed draft never fails the review); nothing here is shown without the parent re-checking it."""
    try:
        return ReferenceDraft.model_validate(raw) if isinstance(raw, dict) else None
    except ValidationError:
        return None


def resolve_references(draft: ReferenceDraft | None, retrieval, context: AnalysisContext):
    """Resolve the child's chunk ids against evidence rows the parent broker itself served. Never raises."""
    broker = getattr(retrieval, "broker", None)
    namespace = getattr(getattr(broker, "policy", None), "namespace", None)
    served = getattr(broker, "served_evidence", None)
    if draft is None or namespace is None or not callable(served):
        return ()
    try:
        from collections import Counter

        from app.services.reference_passages import resolve_reference_passages

        reasons: Counter = Counter()
        passages = resolve_reference_passages(draft, served(), namespace, context.corpus_version, reasons=reasons)
        with telemetry.review_scope(str(context.review_id)):
            telemetry.record("reference_passages", candidates=len(draft.entries), expanded=len(passages),
                             reasons=[f"{code}:{count}" for code, count in sorted(reasons.items())])
        return passages
    except Exception:  # noqa: BLE001 - reference passages are optional; the review must not fail because of them
        return ()


def validate_retrieval_reply(reply, request_id: int) -> dict:
    """Child side: accept exactly one correlated retrieval_response; anything else fails the attempt closed."""
    body = reply.get("retrieval_response") if isinstance(reply, dict) and len(reply) == 1 else None
    if (not isinstance(body, dict) or set(body) != {"id", "response"} or type(body["id"]) is not int
            or body["id"] != request_id or not isinstance(body["response"], dict)):
        raise ProvenanceError("Invalid retrieval response")
    return body["response"]


def _safe_retrieval_response(value) -> dict:
    """Only ``{"ok": data}`` or ``{"error": FIXED_CODE}`` may cross back to the child; never exception text."""
    if isinstance(value, dict) and set(value) == {"ok"}:
        return value
    if isinstance(value, dict) and set(value) == {"error"} and isinstance(value["error"], str) \
            and _SAFE_RETRIEVAL_CODE.fullmatch(value["error"]):
        return value
    return {"error": "RETRIEVAL_FAILED"}


def _run_bounded(function, timeout: float):
    """Run ``function`` in a daemon thread and wait at most ``timeout``. A blocked call cannot be cancelled: it is
    abandoned (its result is never used) and, being a daemon, cannot keep the worker process alive."""
    box: dict = {}

    def target():
        try:
            box["value"] = function()
        except BaseException:  # noqa: BLE001 - never forward exception text
            box["failed"] = True

    thread = threading.Thread(target=contextvars.copy_context().run, args=(target,), daemon=True)
    thread.start()
    thread.join(timeout)
    return thread, box


def _hung_count() -> int:
    with _hung_lock:
        _hung_calls[:] = [t for t in _hung_calls if t.is_alive()]
        return len(_hung_calls)


class _RetrievalSession:
    """Parent side of the retrieval channel for ONE review session; owns request-id ordering and the broker."""

    def __init__(self, factory, context, call_timeout: float):
        self.factory, self.context, self.call_timeout = factory, context, call_timeout
        self.broker = None
        self.expected_id = 1
        self.closed = False

    def _handle(self, request):
        # Runs on the bounded worker thread: tag the broker's telemetry with this review (context variables do not cross threads).
        with telemetry.review_tag(str(self.context.review_id)):
            return self.broker.handle(request)

    def begin_child(self) -> None:
        """Request ids are per pipe (per spawned child); the broker and its budget stay shared by the review."""
        self.expected_id = 1

    def close(self) -> None:
        self.closed = True
        if self.broker is not None:
            with contextlib.suppress(Exception):
                self.broker.close()

    def serve(self, message: dict, job_deadline: ReviewDeadline, attempt_deadline: float) -> tuple[int, dict]:
        body = message["retrieval_request"]
        if (not isinstance(body, dict) or set(body) != {"id", "request"}
                or type(body["id"]) is not int or body["id"] != self.expected_id):
            raise ProvenanceError("Invalid retrieval request")
        request_id = body["id"]
        self.expected_id += 1
        if self.factory is None or self.closed:
            return request_id, {"error": "RETRIEVAL_UNAVAILABLE"}
        left = attempt_deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("LLM_TIMEOUT")
        window = min(self.call_timeout, left, job_deadline.remaining())
        if self.broker is None:
            try:
                self.broker = self.factory(self.context)
            except Exception:  # noqa: BLE001
                self.broker = None
            if self.broker is None or not callable(getattr(self.broker, "handle", None)):
                self.broker = None
                self.closed = True
                return request_id, {"error": "RETRIEVAL_UNAVAILABLE"}
        if _hung_count() >= MAX_HUNG_RETRIEVALS:
            self.close()
            return request_id, {"error": "RETRIEVAL_UNAVAILABLE"}
        thread, box = _run_bounded(lambda: self._handle(body["request"]), window)
        if thread.is_alive():
            with _hung_lock:
                _hung_calls.append(thread)
            self.close()  # the late result can no longer reach this job or any later call
            job_deadline.remaining()
            if time.monotonic() >= attempt_deadline:
                raise TimeoutError("LLM_TIMEOUT")
            return request_id, {"error": "RETRIEVAL_DEADLINE"}
        job_deadline.remaining()  # a result produced after the deadline is dropped by raising
        if time.monotonic() >= attempt_deadline:
            raise TimeoutError("LLM_TIMEOUT")
        response = _safe_retrieval_response(box.get("value") if not box.get("failed") else None)
        if response == {"error": "RETRIEVAL_PROVENANCE_REJECTED"}:
            raise ProvenanceError("Retrieval acknowledgement rejected")
        return request_id, response


def _safe_diagnostic(exc: BaseException) -> list[dict]:
    """Class names / codes / locations only (see failure_diagnostics); diagnostics must never change the outcome."""
    try:
        return describe_failure(exc)
    except Exception:  # noqa: BLE001
        return []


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
            # One outstanding request/response at a time: events and retrieval reads may come from different
            # threads of the trusted adapter, and the parent answers strictly in order.
            exchange = threading.Lock()
            child_deadline = time.monotonic() + context.timeout_seconds
            request_ids = [0]

            def send_event(event):
                with exchange:
                    connection.send_bytes(json.dumps({"event": event.model_dump(mode="json")}).encode("utf-8"))
                    if not connection.poll(context.timeout_seconds):
                        raise TimeoutError("Metadata acknowledgement deadline")
                    ack = json.loads(connection.recv_bytes(1024))
                if ack != {"ack": str(event.call_id), "kind": event.kind}:
                    raise ProvenanceError("Metadata acknowledgement rejected")

            def retrieve(request):
                with exchange:
                    request_ids[0] += 1
                    request_id = request_ids[0]
                    connection.send_bytes(json.dumps(
                        {"retrieval_request": {"id": request_id, "request": request}}, ensure_ascii=False, allow_nan=False,
                    ).encode("utf-8"))
                    remaining = child_deadline - time.monotonic()
                    if remaining <= 0 or not connection.poll(remaining):
                        raise TimeoutError("Retrieval response deadline")
                    reply = json.loads(connection.recv_bytes(MAX_RETRIEVAL_RESPONSE_BYTES))
                return validate_retrieval_reply(reply, request_id)

            install_transport(retrieve)

            try:
                with tracing(send_event, int(regeneration)):
                    output = adapter.analyze(context, regeneration=regeneration)
                result = {"candidate": output.candidate, "evidence": asdict(output.evidence)}
                if getattr(output, "coverage_draft", None) is not None:
                    result["coverage"] = output.coverage_draft.model_dump(mode="json")
                if getattr(output, "reference_draft", None) is not None:
                    result["references"] = output.reference_draft.model_dump(mode="json")
            except TimeoutError as exc:
                result = {"error": "LLM_TIMEOUT", "diagnostic": _safe_diagnostic(exc)}
            except TransientAIError as exc:
                result = {"error": "TRANSIENT", "diagnostic": _safe_diagnostic(exc)}
            except Exception as exc:
                # Class names / codes / locations only; the parent re-sanitizes before using or logging any of it.
                result = {"error": "PIPELINE_ERROR", "diagnostic": _safe_diagnostic(exc)}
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
    def __init__(self, adapter: AIAdapter, *, workspace_root: Path | None = None, retrieval=None,
                 retrieval_timeout_seconds: float = DEFAULT_RETRIEVAL_TIMEOUT_SECONDS):
        """``retrieval(context) -> RetrievalBroker`` is parent-owned and optional; it is invoked only when the child
        actually asks to read. Without it a child read fails closed (RETRIEVAL_UNAVAILABLE)."""
        if isinstance(retrieval_timeout_seconds, bool) or not math.isfinite(retrieval_timeout_seconds) \
                or not 0 < retrieval_timeout_seconds <= 60:
            raise ValueError("retrieval timeout must be between 0 and 60 seconds")
        self.adapter = adapter
        self.workspace_root = workspace_root
        self.retrieval = retrieval
        self.retrieval_timeout_seconds = retrieval_timeout_seconds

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
        retrieval = _RetrievalSession(self.retrieval, context, self.retrieval_timeout_seconds)
        try:
            if context.work_dir is not None:
                # The worker registered this locked journal before download and owns cleanup/ACK.
                yield _SessionAdapter(self, context, context.work_dir, deadline, retrieval)
                return
            with ManagedAIWorkspace(
                self.workspace_root, contract_id=context.contract_id, review_id=context.review_id
            ) as workspace:
                yield _SessionAdapter(self, context, str(workspace), deadline, retrieval)
        finally:
            retrieval.close()

    def _analyze(self, context: AnalysisContext, regeneration: bool,
                 job_deadline: ReviewDeadline, retrieval: _RetrievalSession | None = None) -> PipelineOutput:
        retrieval = retrieval or _RetrievalSession(None, context, self.retrieval_timeout_seconds)
        retrieval.begin_child()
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
                kind = classify_child_message(result)
                if kind == "final":
                    break
                if kind == "retrieval_request":
                    if len(data) > MAX_RETRIEVAL_REQUEST_BYTES:
                        raise ProvenanceError("Retrieval request too large")
                    request_id, response = retrieval.serve(result, job_deadline, deadline)
                    parent.send_bytes(json.dumps(
                        {"retrieval_response": {"id": request_id, "response": response}},
                        ensure_ascii=False, allow_nan=False,
                    ).encode("utf-8"))
                    continue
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
                timeout = TimeoutError("LLM_TIMEOUT")
                timeout.child_diagnostic = clean_diagnostic(result.get("diagnostic"))
                raise timeout
            if result.get("error") == "TRANSIENT":
                transient = TransientAIError("Dependency unavailable")
                transient.child_diagnostic = clean_diagnostic(result.get("diagnostic"))
                raise transient
            if "error" in result:
                failure = RuntimeError("PIPELINE_ERROR")
                failure.child_diagnostic = clean_diagnostic(result.get("diagnostic"))  # never the child's own text
                raise failure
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
                coverage_draft=parse_coverage_draft(result["coverage"]) if "coverage" in result else None,
                reference_passages=resolve_references(
                    parse_reference_draft(result["references"]) if "references" in result else None, retrieval, context),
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
                 deadline: ReviewDeadline, retrieval: _RetrievalSession | None = None):
        self.bounded = bounded
        self.context = context
        self.directory = directory
        self.deadline = deadline
        self.retrieval = retrieval

    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        if context != self.context:
            raise ValueError("Review session identity mismatch")
        return self.bounded._analyze(
            replace(context, work_dir=self.directory), regeneration, self.deadline, self.retrieval,
        )
