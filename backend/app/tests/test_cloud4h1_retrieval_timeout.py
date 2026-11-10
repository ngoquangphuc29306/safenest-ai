"""Cloud-4H.1 P2: LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=20 is allowed by the deadline model and an abandoned read stays bounded and honest.

The Cloud-4G.2 hung read: broker window 10 s == ONE repository attempt (connect 2 + write 2 + read 5 + pool 1), while the repository allows
two attempts (<= 20.75 s). A first attempt that used its read timeout left no room for the retry. Offline: fakes only, no database.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from app.integrations.ai.legal_rag_parent import LegalRagDatabaseSettings, LegalRagRetrievalSettings
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from app.workers import bounded_ai
from app.workers.bounded_ai import MAX_HUNG_RETRIEVALS, BoundedAdapter, _RetrievalSession

BASE_ENV = {"LEGAL_RAG_RETRIEVAL_ENABLED": "true", "LEGAL_RAG_CORPUS_VERSION": "dev-legal-rag-cloud",
            "LEGAL_RAG_NAMESPACE_ID": "a" * 64, "LEGAL_RAG_NAMESPACE_MANIFEST": "namespace.json"}


def settings_with(timeout):
    return LegalRagRetrievalSettings.from_env({**BASE_ENV, "LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS": str(timeout)})


def test_the_deadline_arithmetic_allows_twenty_seconds_and_nothing_above_the_phase_bound():
    database = LegalRagDatabaseSettings()
    assert database.per_attempt_seconds == 10.0 and database.max_attempts == 2
    assert round(database.phase_timeout_bound_seconds, 2) == 20.75                  # 2 attempts x 10 s + capped backoff (<= 0.75 s)
    assert settings_with(20).retrieval_timeout_seconds == 20.0
    assert settings_with(10).retrieval_timeout_seconds == 10.0                      # the current live value stays valid
    for refused in (9.9, 20.76, 21, 60):
        with pytest.raises(ValueError, match="RETRIEVAL_TIMEOUT"):
            settings_with(refused)


def test_the_worker_accepts_twenty_seconds_and_refuses_unbounded_values():
    assert BoundedAdapter(SimpleNamespace(), retrieval_timeout_seconds=20.0).retrieval_timeout_seconds == 20.0
    for refused in (0, -1, 61, float("inf"), True):
        with pytest.raises(ValueError):
            BoundedAdapter(SimpleNamespace(), retrieval_timeout_seconds=refused)


def test_two_repository_attempts_cannot_outlast_the_twenty_second_window():
    """Attempts x per-attempt + backoff is exactly the phase bound; the broker window sits inside it, so a call the broker abandons is
    also one the repository itself stops within ~0.75 s."""
    sleeps, attempts = [], []

    class Client:
        def rpc(self, name, params):
            attempts.append(name)
            raise ConnectionError("down")

    repository = SupabaseLegalVectorRepository(Client(), max_attempts=2, sleep=sleeps.append)
    with pytest.raises(LegalVectorStoreError):
        repository.lexical_search(SimpleNamespace(namespace_id="n", model_dump=lambda mode=None: {}), "đặt cọc", 40)
    assert len(attempts) == 2 and len(sleeps) == 1 and sleeps[0] <= 0.75
    database = LegalRagDatabaseSettings()
    assert 20.0 <= database.max_attempts * database.per_attempt_seconds + sleeps[0] <= database.phase_timeout_bound_seconds


class HangingBroker:
    def __init__(self, hang_seconds):
        self.hang, self.closed, self.release = hang_seconds, False, threading.Event()

    def handle(self, _request):
        self.release.wait(self.hang)
        return {"ok": []}

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _no_leftover_hung_calls():
    yield
    with bounded_ai._hung_lock:
        bounded_ai._hung_calls.clear()


def serve(session, *, attempt_left, job_remaining=100.0):
    message = {"retrieval_request": {"id": session.expected_id, "request": {"op": "lexical_search"}}}
    job = SimpleNamespace(remaining=lambda cap=None: job_remaining)
    return session.serve(message, job, time.monotonic() + attempt_left)


def test_a_twenty_second_call_window_is_clamped_by_the_attempt_deadline():
    broker = HangingBroker(hang_seconds=30)
    session = _RetrievalSession(lambda _ctx: broker, SimpleNamespace(review_id="r"), 20.0)
    started = time.monotonic()
    try:
        outcome = serve(session, attempt_left=0.3)[1]
    except TimeoutError as exc:                       # the attempt ran out first: the review times out ...
        outcome = {"timeout": str(exc)}
    # ... or, a hair earlier, the read is reported as a deadline. Either way the 20 s window never outlives the 0.3 s attempt.
    assert outcome in ({"timeout": "LLM_TIMEOUT"}, {"error": "RETRIEVAL_DEADLINE"})
    assert time.monotonic() - started < 2.0
    assert broker.closed and session.closed                                   # no further read can start in this review
    broker.release.set()


def test_an_abandoned_read_is_reported_as_a_deadline_closes_the_session_and_is_tracked():
    broker = HangingBroker(hang_seconds=30)
    session = _RetrievalSession(lambda _ctx: broker, SimpleNamespace(review_id="r"), 0.3)    # the per-call window is the limit here
    request_id, reply = serve(session, attempt_left=60)
    assert (request_id, reply) == (1, {"error": "RETRIEVAL_DEADLINE"})        # a fixed code, never exception text
    assert broker.closed and session.closed and bounded_ai._hung_count() == 1
    assert serve(session, attempt_left=60)[1] == {"error": "RETRIEVAL_UNAVAILABLE"}   # the late result can reach nobody
    broker.release.set()                                                      # the abandoned call returns: nothing is delivered
    time.sleep(0.2)
    assert serve(session, attempt_left=60)[1] == {"error": "RETRIEVAL_UNAVAILABLE"}


def test_too_many_abandoned_reads_stop_retrieval_for_every_session():
    brokers = []
    for _ in range(MAX_HUNG_RETRIEVALS):
        broker = HangingBroker(hang_seconds=30)
        brokers.append(broker)
        assert serve(_RetrievalSession(lambda _ctx, b=broker: b, SimpleNamespace(review_id="r"), 0.1), attempt_left=60)[1] == {
            "error": "RETRIEVAL_DEADLINE"}
    fresh = _RetrievalSession(lambda _ctx: HangingBroker(0), SimpleNamespace(review_id="r"), 20.0)
    assert serve(fresh, attempt_left=60)[1] == {"error": "RETRIEVAL_UNAVAILABLE"} and fresh.closed
    for broker in brokers:
        broker.release.set()
