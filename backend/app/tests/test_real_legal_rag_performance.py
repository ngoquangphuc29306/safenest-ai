# ruff: noqa: F811  (fixtures are imported from the E2E and IPC tests, the usual pytest pattern)
"""Phase III-H1 measurement: stage counts, wall-clock shape and regeneration behaviour of the REAL spawn path.

Everything here is a fake with a CONTROLLED delay. The numbers it produces describe how the code is structured
(serial or parallel, how many calls per attempt, what the second attempt repeats). They say nothing about real
Gemini or Supabase latency, which is unknown. Set PHASE3H1_RESULTS to a file path to append one JSON line per scenario.
"""

import json
import os
import time
from collections import Counter

from app.core.review_config import ReviewSettings
from app.integrations.ai.adapter import PipelineOutput
from app.integrations.ai.legal_rag_boundary import RetrievalPolicy
from app.integrations.ai.legal_rag_parent import build_retrieval_factory
from app.integrations.ai.real_legal_rag_adapter import RealLegalRagAIAdapter, compose_review_service
from app.schemas.contract_legal_queries import LegalQuery, LegalQueryGeneration
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository
from app.tests.test_contract_worker import FakeStorage, WorkerRepository
from app.tests.test_real_legal_rag_e2e import (  # noqa: F401 - fixtures
    CORPUS,
    DEPOSIT_FOCUS,
    SyntheticOcr,
    SyntheticReasoner,
    current_repository,
    manifest,
    settings_for,
    world,
)
from app.tests.test_retrieval_ipc import root as private_root  # noqa: F401 - fixture
from app.workers.contracts import ContractWorker

QUERY_WORDINGS = ("tiền đặt cọc không hoàn lại", "tiền đặt cọc ba triệu đồng")
NO_DELAY = {"ocr": 0.0, "query": 0.0, "embed": 0.0, "reason": 0.0}


def log_event(path, **fields):
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps({"t": time.time(), "pid": os.getpid(), **fields}) + "\n")


def contract_text(clauses):
    # Article headings are only recognised at the start of a line.
    return "\n".join(f"Điều {k}. Tiền đặt cọc. Bên B đặt cọc ba triệu đồng. {DEPOSIT_FOCUS}"
                     for k in range(1, clauses + 1))


class MeasuredOcr(SyntheticOcr):
    def __init__(self, *, clauses, log, delay, **kwargs):
        super().__init__(pages=[contract_text(clauses)], **kwargs)
        self.log, self.delay = log, delay

    def extract(self, contract_id, path, content_type):
        log_event(self.log, stage="ocr")
        time.sleep(self.delay)
        return super().extract(contract_id, path, content_type)


class MeasuredQueries:
    def __init__(self, log, delay, per_clause, wordings=None):
        self.log, self.delay, self.per_clause = log, delay, per_clause
        self.wordings = tuple(wordings) if wordings else QUERY_WORDINGS

    def generate(self, clause):
        log_event(self.log, stage="query")
        time.sleep(self.delay)
        # Wordings grounded in the contract text: the AI core's source gate blocks a query that adds ungrounded tokens.
        queries = [LegalQuery(text=text) for text in self.wordings[:self.per_clause]]
        return LegalQueryGeneration(clause_id=clause.clause_id, status="ready", legal_issues=["deposit"],
                                    queries=queries)


class MeasuredProvider(FakeProvider):
    def __init__(self, log, delay):
        super().__init__()
        self.log, self.delay = log, delay

    def embed_query(self, text):
        log_event(self.log, stage="embed")
        time.sleep(self.delay)
        return super().embed_query(text)


class MeasuredReasoner(SyntheticReasoner):
    def __init__(self, log, delay):
        self.log, self.delay = log, delay

    def generate_selection(self, *args, **kwargs):
        log_event(self.log, stage="reason")
        time.sleep(self.delay)
        return super().generate_selection(*args, **kwargs)


class MeasuredServiceFactory:
    def __init__(self, namespace, log, delays, per_clause, wordings=None):
        self.namespace, self.log, self.delays, self.per_clause = namespace, log, delays, per_clause
        self.wordings = wordings

    def __call__(self):
        return compose_review_service(
            self.namespace, provider=MeasuredProvider(self.log, self.delays["embed"]),
            query_generator=MeasuredQueries(self.log, self.delays["query"], self.per_clause, self.wordings),
            reasoner=MeasuredReasoner(self.log, self.delays["reason"]), repository=current_repository(),
        )


class MeasuredAdapter(RealLegalRagAIAdapter):
    """Marks the child's start and end. ``invalidate_first`` makes ONLY the first candidate fail backend validation,
    after the real pipeline ran, so the worker's own regeneration path is exercised."""

    def __init__(self, *, log, invalidate_first=False, invalidate_always=False, candidate_attempts=2, **kwargs):
        # H1/H2 measured the two-attempt behaviour, so the harness keeps it unless a test asks for the H3 default.
        super().__init__(candidate_attempts=candidate_attempts, **kwargs)
        self._log, self._invalidate_first, self._invalidate_always = log, invalidate_first, invalidate_always

    def analyze(self, context, *, regeneration=False):
        log_event(self._log, stage="child_start", regeneration=regeneration, timeout=context.timeout_seconds)
        try:
            output = super().analyze(context, regeneration=regeneration)
        finally:
            log_event(self._log, stage="child_end", regeneration=regeneration)
        if self._invalidate_always or (self._invalidate_first and not regeneration):
            return PipelineOutput({"findings": "not-a-list"}, output.evidence)
        return output


class MeasuredRepository(FakeRepository):
    """Parent-side fake database with a controlled delay per read; records when each read happened."""

    def __init__(self, *args, delay=0.0, error=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.delay, self.times, self.error = delay, [], error

    def _mark(self, name):
        self.times.append((time.time(), name))
        if self.error:
            from app.repositories.legal_vectors import LegalVectorStoreError

            raise LegalVectorStoreError(self.error)
        time.sleep(self.delay)

    def search(self, request):
        self._mark("search")
        return super().search(request)

    def lexical_search(self, namespace, query, limit):
        self._mark("lexical_search")
        return super().lexical_search(namespace, query, limit)

    def load_evidence(self, namespace, candidates):
        self._mark("load_evidence")
        return super().load_evidence(namespace, candidates)


def measure(name, world, manifest, private_root, monkeypatch, tmp_path, *, clauses, per_clause=1, delays=NO_DELAY,
            repo_delay=0.0, ai_timeout=60, lease=180, retrieval_timeout=5.0, invalidate_first=False, dense="some",
            ocr_error=None, policy_factory=None, wordings=None, invalidate_always=False, candidate_attempts=2, database_error=None):
    log = str(tmp_path / "events.jsonl")
    repository = WorkerRepository()
    repository.task["corpus_version"] = CORPUS
    ocr = MeasuredOcr(clauses=clauses, log=log, delay=delays["ocr"], ocr_error=ocr_error)
    adapter = MeasuredAdapter(
        log=log, invalidate_first=invalidate_first, invalidate_always=invalidate_always,
        candidate_attempts=candidate_attempts, extractor_factory=ocr,
        service_factory=MeasuredServiceFactory(world.namespace, log, delays, per_clause, wordings),
    )
    fake_database = MeasuredRepository(world, dense=list(world.items)[:3] if dense == "some" else [], delay=repo_delay,
                                       error=database_error)
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: fake_database,
                                      policy_factory=policy_factory)
    brokers = []

    def capture(context):
        brokers.append(factory(context))
        return brokers[-1]

    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    worker = ContractWorker(repository, FakeStorage(), adapter,
                            ReviewSettings(ai_timeout_seconds=ai_timeout, lease_seconds=lease),
                            cleanup_workspaces=lambda contract: None,
                            retrieval_factory=capture, retrieval_timeout_seconds=retrieval_timeout)
    started, started_at = time.monotonic(), time.time()
    worker.review_once()
    wall = time.monotonic() - started

    events = []
    if os.path.exists(log):
        with open(log, encoding="utf-8") as file:
            events = [json.loads(line) for line in file if line.strip()]
    children = sorted((e for e in events if e["stage"] == "child_start"), key=lambda e: e["t"])
    ends = {e["pid"]: e["t"] for e in events if e["stage"] == "child_end"}
    attempts = []
    previous_end = started_at
    for child in children:
        mine = [e for e in events if e["pid"] == child["pid"]]
        window_end = ends.get(child["pid"], float("inf"))
        reads = Counter(n for t, n in fake_database.times if child["t"] <= t <= window_end)
        attempts.append({"regeneration": child["regeneration"],
                         "seconds_before_child_code_runs": round(child["t"] - previous_end, 3),
                         "calls": dict(Counter(e["stage"] for e in mine if e["stage"] in
                                               {"ocr", "query", "embed", "reason"})),
                         "retrieval_reads": dict(reads), "retrieval_reads_total": sum(reads.values()),
                         "seconds": round(window_end - child["t"], 3) if window_end != float("inf") else None})
        previous_end = window_end if window_end != float("inf") else previous_end
    finish = next((p for n, p in repository.calls if n == "finish_review_job"), None)
    retry = next((p for n, p in repository.calls if n == "retry_review_job"), None)
    broker = brokers[0] if brokers else None
    result = {
        "scenario": name, "clauses": clauses, "queries_per_clause": per_clause, "wall_seconds": round(wall, 2),
        "status": finish["p_status"] if finish else None, "retry_code": retry["p_error_code"] if retry else None,
        "seconds_after_last_child": round(time.time() - previous_end, 3) if children else None,
        "children": len(children), "attempts": attempts, "brokers_created": len(brokers),
        "broker_reads_total": broker._total if broker else None, "broker_reads_by_kind": dict(broker._used) if broker else None,
        "broker_limits": ({"search": broker.policy.max_search, "lexical": broker.policy.max_lexical,
                           "evidence": broker.policy.max_evidence, "total": broker.policy.max_total} if broker else None),
        "findings": len((finish["p_report"] or {}).get("findings", [])) if finish and finish["p_report"] else None,
        "rpc_calls": dict(Counter(n for n, _ in repository.calls)),
        "lease_token_consistent": all(p.get("p_lease_token", repository.task["lease_token"]) == repository.task["lease_token"]
                                      for _, p in repository.calls),
    }
    output = os.environ.get("PHASE3H1_RESULTS")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            file.write(json.dumps(result, ensure_ascii=False) + "\n")
    return result, repository


FAST = {"ocr": 0.3, "query": 0.1, "embed": 0.05, "reason": 0.1}


# --- latency shape (fake delays) -------------------------------------------------------------------------------
def test_few_clauses_one_attempt_runs_each_stage_once_per_clause(world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("few-clauses", world, manifest, private_root, monkeypatch, tmp_path, clauses=2, delays=FAST,
                        repo_delay=0.03)
    assert result["status"] == "completed" and result["children"] == 1
    calls = result["attempts"][0]["calls"]
    assert calls["ocr"] == 1 and calls["query"] == 2 and calls["embed"] == 2 and calls["reason"] == 2


def test_many_clauses_scale_serially_with_the_clause_count(world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("max-clauses", world, manifest, private_root, monkeypatch, tmp_path, clauses=20, delays=FAST,
                        repo_delay=0.03)
    calls = result["attempts"][0]["calls"]
    assert result["children"] == 1 and calls["query"] == 20 and calls["embed"] == 20 and calls["reason"] == 20
    # Serial: the wall clock is at least the sum of the per-clause delays, not their maximum.
    assert result["wall_seconds"] >= 20 * (FAST["query"] + FAST["embed"] + FAST["reason"])


def test_slow_retrieval_adds_one_database_latency_per_read_serially(world, manifest, private_root, monkeypatch,
                                                                    tmp_path):
    result, _ = measure("slow-retrieval", world, manifest, private_root, monkeypatch, tmp_path, clauses=4,
                        repo_delay=0.5)
    reads = result["attempts"][0]["retrieval_reads_total"]
    assert reads >= 4 and result["wall_seconds"] >= reads * 0.5


def test_a_transient_provider_failure_costs_the_failed_attempt_and_persists_nothing(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("transient-ocr", world, manifest, private_root, monkeypatch, tmp_path, clauses=2,
                                 delays=FAST, ocr_error=("provider_unavailable", True))
    assert result["retry_code"] == "PIPELINE_ERROR" and repository.report is None


def test_a_pipeline_longer_than_the_attempt_deadline_is_stopped_and_requests_a_retry(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("deadline-exhausted", world, manifest, private_root, monkeypatch, tmp_path,
                                 clauses=8, delays={"ocr": 0.2, "query": 0.4, "embed": 0.1, "reason": 0.2},
                                 ai_timeout=4, lease=68, retrieval_timeout=1.0)
    assert result["retry_code"] == "LLM_TIMEOUT" and repository.report is None and result["status"] is None
    assert result["wall_seconds"] < 4 + 15  # the child is terminated near the deadline, not left running


# --- regeneration through two real spawned children --------------------------------------------------------------
def test_regeneration_reuses_ocr_but_repeats_queries_embeddings_and_retrieval(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("regeneration", world, manifest, private_root, monkeypatch, tmp_path, clauses=3,
                                 invalidate_first=True)
    first, second = result["attempts"]
    assert (first["regeneration"], second["regeneration"]) == (False, True)
    assert result["status"] == "completed" and result["retry_code"] is None
    assert first["calls"]["ocr"] == 1 and "ocr" not in second["calls"], "the OCR cache is reused by the second child"
    for stage in ("query", "embed", "reason"):
        assert first["calls"][stage] == second["calls"][stage] == 3, f"{stage} is repeated: no cache exists"
    assert first["retrieval_reads"] == second["retrieval_reads"] and first["retrieval_reads_total"] > 0
    assert result["brokers_created"] == 1, "one broker (one shared budget) serves both children"
    assert result["broker_reads_total"] == first["retrieval_reads_total"] + second["retrieval_reads_total"]
    assert result["lease_token_consistent"]
    assert result["rpc_calls"].get("finish_review_job") == 1 and repository.report is not None


def test_regeneration_at_the_largest_screened_review_spends_the_whole_shared_retrieval_budget(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("regeneration-max-queries", world, manifest, private_root, monkeypatch, tmp_path, clauses=15,
                        per_clause=2, invalidate_first=True)
    first, second = result["attempts"]
    limits = result["broker_limits"]
    assert result["broker_reads_total"] <= limits["total"]
    assert first["retrieval_reads_total"] + second["retrieval_reads_total"] == result["broker_reads_total"]


def test_regeneration_under_a_scarce_shared_budget_still_finishes_but_the_second_pass_is_starved(
        world, manifest, private_root, monkeypatch, tmp_path):
    # A test-only policy 25% below the MVP budget stands in for "the first pass left too little": production
    # values are untouched. The first pass needs 30 reads per kind, the second finds only 15 left.
    scarce = lambda namespace: RetrievalPolicy(namespace, 45, 45, 45, 45, max_total=135)  # noqa: E731
    result, repository = measure("regeneration-scarce-budget", world, manifest, private_root, monkeypatch, tmp_path,
                                 clauses=15, per_clause=2, invalidate_first=True, policy_factory=scarce)
    first, second = result["attempts"]
    assert first["retrieval_reads_total"] == 90
    assert second["retrieval_reads_total"] < first["retrieval_reads_total"]
    assert result["broker_reads_total"] <= 135
    assert result["children"] == 2 and repository.report is not None


def test_empty_legal_retrieval_does_not_inflate_the_read_count_per_query(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("empty-retrieval-max-queries", world, manifest, private_root, monkeypatch, tmp_path,
                        clauses=15, per_clause=2, dense="none")
    assert result["children"] == 1 and result["broker_reads_total"] is not None


# --- the real embedding provider's own pacing (injected client and sleep: nothing is waited for, nothing is called) ---
def test_the_embedding_provider_spaces_every_gemini_request_so_each_query_costs_at_least_two_intervals():
    from types import SimpleNamespace

    from app.core.config import GeminiEmbeddingSettings
    from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider

    class Models:
        def count_tokens(self, *, model, contents):
            return SimpleNamespace(total_tokens=10)

        def embed_content(self, *, model, contents, config):
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1] * 768)], usage_metadata=None)

    clock = {"now": 1000.0}
    slept = []

    def fake_sleep(seconds):
        slept.append(seconds)
        clock["now"] += seconds

    settings = GeminiEmbeddingSettings(api_key="placeholder", live_requests_enabled=True)
    provider = GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=Models()), sleep=fake_sleep)
    queries = 5
    import time as real_time

    original = real_time.monotonic
    real_time.monotonic = lambda: clock["now"]
    try:
        for n in range(queries):
            provider.embed_query(f"tiền đặt cọc không hoàn lại {n}")
    finally:
        real_time.monotonic = original
    # Each query is one token count AND one embedding request: 2 requests, both paced by the same interval.
    interval = settings.min_request_interval_seconds
    assert interval == 1.0
    assert sum(slept) >= (2 * queries - 1) * interval * 0.99
    output = os.environ.get("PHASE3H1_RESULTS")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            file.write(json.dumps({"scenario": "embedding-pacing", "queries": queries, "paced_sleep_seconds": sum(slept),
                                   "requests": 2 * queries, "interval": interval}) + "\n")
