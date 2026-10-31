"""Parent-owned ledger writer. Fenced RPCs derive run/ownership from the job lease."""

from app.integrations.ai.provenance import (
    MetadataEvent,
    ProvenanceError,
    _parent_validation_receipt,
    report_digest,
)
from app.schemas.citation_evidence import FrozenCitationContext


class ProvenanceRecorder:
    def __init__(self, repository, task, *, citation_context: FrozenCitationContext | None = None):
        self.repository = repository
        self.task = task
        self.candidates = {}
        self._starts = {}
        self._finishes = {}
        self._rejected_generations = set()
        # Freeze task identity. Later caller mutation cannot rebind a persisted call.
        self._identity = {name: getattr(task, name) for name in (
            "job_id", "lease_token", "review_id", "run_id", "contract_id", "corpus_version",
        )}
        if citation_context is not None:
            citation_context = FrozenCitationContext.model_validate(citation_context.model_dump())
            if citation_context.corpus_version != self._identity["corpus_version"]:
                raise ProvenanceError("Recorder citation corpus mismatch")
        self._citation_context_digest = (
            report_digest(citation_context.model_dump(mode="json")) if citation_context else None
        )

    def __call__(self, event: MetadataEvent):
        start = self._starts.get(event.call_id)
        if start is not None and (
            event.operation_id != start.operation_id
            or event.generation_index != start.generation_index
            or event.provider_attempt != start.provider_attempt
        ):
            raise ProvenanceError("Provenance call identity mismatch")
        if event.kind == "start" and event.metadata.stage == "backend_validation":
            event = event.model_copy(
                update={
                    "candidate_call_id": self.candidates.get(event.generation_index),
                }
            )
        accepted = self.repository.rpc(
            "record_review_component_event",
            p_job_id=str(self._identity["job_id"]),
            p_lease_token=str(self._identity["lease_token"]),
            p_event=event.model_dump(mode="json"),
        )
        if accepted is not True:
            raise ProvenanceError("Provenance acknowledgement rejected")
        if event.kind == "start":
            if start is not None and start != event:
                raise ProvenanceError("Provenance start changed")
            self._starts[event.call_id] = event
        if event.kind == "finish":
            previous = self._finishes.get(event.call_id)
            if previous is not None and previous != event:
                raise ProvenanceError("Provenance finish changed")
            self._finishes[event.call_id] = event
            if (start is not None and start.metadata.stage == "backend_validation"
                    and event.outcome != "succeeded"):
                self._rejected_generations.add(event.generation_index)
        if event.kind == "start" and event.metadata.stage in {"llm_generation", "mock"}:
            self.candidates[event.generation_index] = event.call_id
        if (event.kind != "finish" or start is None
                or start.metadata.stage != "backend_validation" or event.outcome != "succeeded"
                or event.artifact_digest is None):
            return None
        candidate = self._starts.get(start.candidate_call_id)
        finish = self._finishes.get(start.candidate_call_id)
        if (
            candidate is None or finish is None or finish.outcome != "succeeded"
            or event.generation_index in self._rejected_generations
            or event.generation_index not in (0, 1)
            or candidate.generation_index != event.generation_index
            or self.candidates.get(event.generation_index) != candidate.call_id
            or start.metadata.corpus_version != self._identity["corpus_version"]
        ):
            # Legacy v2 adapters may have no generation instrumentation. They can
            # keep their old behavior, but MUST NOT gain a B1 acceptance capability.
            return None
        return _parent_validation_receipt(
            call_id=event.call_id, candidate_call_id=candidate.call_id,
            generation_index=event.generation_index, report_digest=event.artifact_digest,
            citation_context_digest=self._citation_context_digest,
            mock=candidate.metadata.stage == "mock", **self._identity,
        )
