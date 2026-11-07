"""Regression for the live Case A failure: the real adapter recorded no ``llm_generation`` candidate, so finish_review_job (0014) refused
the report (23514) and the worker hid the cause behind PIPELINE_ERROR. Offline: fakes only, no database, no Gemini."""

import json
import logging
import pickle
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError

from app.integrations.ai import real_legal_rag_adapter as adapter_module
from app.integrations.ai.adapter import AnalysisContext
from app.integrations.ai.provenance import ComponentMetadata, tracing
from app.integrations.ai.real_legal_rag_adapter import (
    ServiceCandidateGenerator,
    candidate_provenance,
)
from app.workers.failure_diagnostics import clean, describe


class Strict(BaseModel):
    title: str
    count: int


def _validation_error():
    with pytest.raises(ValidationError) as caught:
        Strict.model_validate({"title": "SECRET CONTRACT TEXT", "count": "sk-secret"})
    return caught.value


def test_describe_keeps_types_and_fields_but_never_messages_or_inputs():
    text = json.dumps(describe(_validation_error()))
    assert "Strict" in text and "int_parsing" in text and '"count"' in text
    assert "SECRET" not in text and "sk-secret" not in text


def test_describe_follows_the_chain_and_reports_a_database_error_code_without_its_message():
    class DatabaseError(Exception):
        code = "23514"

    try:
        try:
            raise DatabaseError("Accepted report requires trusted candidate provenance (private detail)")
        except DatabaseError:
            raise ValueError("Invalid trusted pipeline metadata") from None
    except ValueError as exc:
        chain = describe(exc)
    assert [item["class"].rsplit(".", 1)[-1] for item in chain] == ["ValueError", "DatabaseError"]
    assert chain[1]["code"] == "23514" and "where" in chain[0]
    assert "private detail" not in json.dumps(chain) and "Invalid trusted" not in json.dumps(chain)


def test_clean_rejects_anything_that_is_not_a_plain_identifier_or_location():
    hostile = [{"class": "builtins.ValueError", "where": "x.py:10:run", "code": "23514", "model": "Strict",
                "errors": [{"type": "int_parsing", "loc": ["count"]}]},
               {"class": "boom\nsk-secret-text", "where": "C:\\Users\\me\\x.py:1:f", "code": "free text with spaces", "model": "a b",
                "errors": [{"type": "bad type", "loc": ["has space"]}]},
               "not a dict", {"extra": "value"}]
    cleaned = clean(hostile)
    assert cleaned == [hostile[0]]
    assert "sk-secret" not in json.dumps(cleaned) and "Users" not in json.dumps(cleaned) and "free text" not in json.dumps(cleaned)
    assert clean("nope") == [] and clean(None) == []


def test_worker_logs_a_safe_diagnostic_line_for_an_unexpected_pipeline_failure(caplog):
    from app.tests.test_contract_worker import worker

    class DatabaseError(Exception):
        code = "23514"

    class FailAdapter:
        def analyze(self, context, *, regeneration=False):
            raise DatabaseError("Accepted report requires trusted candidate provenance; token sk-LEAK")

    runner, repo, _ = worker(FailAdapter())
    with caplog.at_level(logging.WARNING, logger="app.workers.contracts"):
        runner.review_once()
    finish = next(p for n, p in repo.calls if n == "finish_review_job")
    assert finish["p_error_code"] == "PIPELINE_ERROR"
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("PIPELINE_DIAGNOSTIC "))
    data = json.loads(line.removeprefix("PIPELINE_DIAGNOSTIC "))
    assert data["phase"] == "pipeline" and data["chain"][0]["code"] == "23514"
    assert "sk-LEAK" not in line and "trusted candidate" not in line


# --- the candidate provenance the real adapter now records --------------------------------------------------------------------------
class RecordingSink:
    def __init__(self):
        self.events = []

    def __call__(self, event):
        self.events.append(event)


def _generator(provenance, boom=False):
    class Service:
        def review_clauses_traced(self, clauses, *, contract_id, ocr_run_id):
            if boom:
                raise RuntimeError("provider text that must not matter")
            return "report", None

    return ServiceCandidateGenerator(lambda: Service(), provenance)


@pytest.fixture
def patched(monkeypatch):
    extraction = SimpleNamespace(contract_id=uuid4(), ocr_run_id=uuid4(), input_quality=SimpleNamespace(value="degraded"))
    monkeypatch.setattr(adapter_module, "extract_contract_clauses", lambda extraction: [])
    monkeypatch.setattr(adapter_module, "evidence_from_extraction", lambda *a, **k: SimpleNamespace(pages={1: "t"}, uncertain_pages=[]))
    monkeypatch.setattr(adapter_module, "bridge_risk_report", lambda *a, **k: SimpleNamespace(
        candidate={"x": 1}, evidence=SimpleNamespace(input_quality="degraded")))
    context = AnalysisContext(uuid4(), extraction.contract_id, "dev-legal-rag-local", b"", "image/png", 60, "work", uuid4())
    return extraction, context


def test_the_candidate_is_one_llm_generation_operation_with_the_model_prompt_and_review_corpus(patched):
    extraction, context = patched
    sink = RecordingSink()
    with tracing(sink, 0):
        _generator(candidate_provenance("gemini-3.5-flash-lite"))(extraction, context, regeneration=False)
    start, finish = sink.events
    assert (start.kind, finish.kind) == ("start", "finish") and finish.outcome == "succeeded"
    assert start.call_id == finish.call_id and start.generation_index == 0
    meta = start.metadata
    assert (meta.stage, meta.provider, meta.requested_model) == ("llm_generation", "gemini", "gemini-3.5-flash-lite")
    assert meta.prompt_version and meta.pipeline_version and meta.corpus_version == "dev-legal-rag-local"


def test_a_failing_candidate_generation_is_not_recorded_as_succeeded(patched):
    extraction, context = patched
    sink = RecordingSink()
    with tracing(sink, 0), pytest.raises(RuntimeError):
        _generator(candidate_provenance("m"), boom=True)(extraction, context, regeneration=False)
    assert [e.kind for e in sink.events] == ["start", "finish"] and sink.events[1].outcome == "unknown"


def test_without_provenance_nothing_is_recorded_and_the_generator_pickles(patched):
    extraction, context = patched
    sink = RecordingSink()
    with tracing(sink, 0):
        _generator(None)(extraction, context, regeneration=False)
    assert sink.events == []
    # Round-trip of an object this test just built (the adapter crosses to the isolated child by pickle); no untrusted input.
    restored = pickle.loads(pickle.dumps(ServiceCandidateGenerator(_top_level_factory, candidate_provenance("m"))))
    assert isinstance(restored._provenance, ComponentMetadata) and restored._provenance.requested_model == "m"


def _top_level_factory():
    return object()


def test_the_provenance_satisfies_the_database_requirements_for_an_llm_generation_start():
    meta = candidate_provenance("gemini-3.5-flash-lite")
    # record_review_component_event (0014): llm_generation needs requested_model and prompt_version; extra keys are not allowed.
    assert meta.requested_model and meta.prompt_version
    assert meta.input_policy_version is None and meta.embedding_namespace_id is None
