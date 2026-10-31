"""Parent-owned ledger writer. Fenced RPCs derive run/ownership from the job lease."""

from app.integrations.ai.provenance import MetadataEvent, ProvenanceError


class ProvenanceRecorder:
    def __init__(self, repository, task):
        self.repository = repository
        self.task = task
        self.candidates = {}

    def __call__(self, event: MetadataEvent):
        if event.kind == "start" and event.metadata.stage == "backend_validation":
            event = event.model_copy(
                update={
                    "candidate_call_id": self.candidates.get(event.generation_index),
                }
            )
        accepted = self.repository.rpc(
            "record_review_component_event",
            p_job_id=str(self.task.job_id),
            p_lease_token=str(self.task.lease_token),
            p_event=event.model_dump(mode="json"),
        )
        if accepted is not True:
            raise ProvenanceError("Provenance acknowledgement rejected")
        if event.kind == "start" and event.metadata.stage in {"llm_generation", "mock"}:
            self.candidates[event.generation_index] = event.call_id
