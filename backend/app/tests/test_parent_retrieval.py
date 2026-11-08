# ruff: noqa: F811  (the private-workspace fixture is imported from the IPC tests, the usual pytest pattern)
"""Parent-owned retrieval wiring: bounded database timeouts, corpus->namespace binding, opt-in ContractWorker factory.

No Supabase, no Gemini, no network: sockets are blocked for the whole module and every client is a fake.
"""

import json
import socket
import time
from pathlib import Path

import httpx
import pytest

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai import legal_rag_parent as parent
from app.integrations.ai.legal_rag_boundary import RetrievalBroker, RetrievalRefused
from app.integrations.ai.legal_rag_parent import (
    LegalRagDatabaseSettings,
    LegalRagRetrievalSettings,
    build_bounded_client,
    build_retrieval_factory,
    load_approved_namespace,
)
from app.repositories.legal_vectors import SupabaseLegalVectorRepository
from app.tests.ai.legal_rag_world import FakeRepository, World
from app.tests.test_contract_worker import worker as make_worker
from app.tests.test_retrieval_ipc import (  # noqa: F401 - fixtures re-used from the IPC tests
    ProbeAdapter,
)
from app.tests.test_retrieval_ipc import root as private_root  # noqa: F401
from app.workers.bounded_ai import BoundedAdapter
from app.workers.contracts import ContractWorker

CORPUS = "synthetic-corpus-v1"
SECRET = "sb_secret_SYNTHETIC_SERVICE_ROLE_KEY_VALUE"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("real network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def manifest(world, tmp_path):
    path = tmp_path / "approved-namespace.json"
    path.write_text(json.dumps({"namespace": world.namespace.model_dump(mode="json")}), encoding="utf-8")
    return path


def settings_for(world, manifest, **overrides):
    values = dict(enabled=True, corpus_version=CORPUS, namespace_id=world.namespace.namespace_id,
                  namespace_manifest=manifest)
    values.update(overrides)
    return LegalRagRetrievalSettings(**values)


class Context:
    def __init__(self, corpus=CORPUS):
        self.corpus_version = corpus


# --- Task 1: finite, configurable, validated database timeouts ------------------------------------------
def test_database_timeouts_default_to_finite_validated_values():
    db = LegalRagDatabaseSettings()
    timeout = db.httpx_timeout()
    assert (timeout.connect, timeout.read, timeout.write, timeout.pool) == (2.0, 5.0, 2.0, 1.0)
    # attempts x (connect+write+read+pool) plus the repository's capped, jittered backoff between attempts
    assert db.per_attempt_seconds == 10.0
    assert db.phase_timeout_bound_seconds == pytest.approx(2 * (2 + 2 + 5 + 1) + 0.75)
    assert db.phase_timeout_bound_seconds <= db.max_total_seconds
    assert not hasattr(db, "worst_case_seconds")  # the old name implied a hard bound that httpx cannot give


@pytest.mark.parametrize("field,value", [
    ("connect_timeout_seconds", 0), ("read_timeout_seconds", -1), ("write_timeout_seconds", float("inf")),
    ("pool_timeout_seconds", float("nan")), ("read_timeout_seconds", 61), ("max_attempts", 0), ("max_attempts", 4),
    ("max_attempts", True), ("max_total_seconds", 0), ("read_timeout_seconds", None),
])
def test_invalid_database_timeouts_are_rejected(field, value):
    with pytest.raises(ValueError):
        LegalRagDatabaseSettings(**{field: value})


def test_the_phase_bound_must_fit_inside_the_declared_total():
    with pytest.raises(ValueError):
        LegalRagDatabaseSettings(read_timeout_seconds=30, max_attempts=3, max_total_seconds=30)
    assert LegalRagDatabaseSettings(read_timeout_seconds=30, max_attempts=1, max_total_seconds=60)


def test_database_timeouts_are_configurable_from_the_environment():
    db = LegalRagDatabaseSettings.from_env({
        "LEGAL_RAG_DB_CONNECT_TIMEOUT_SECONDS": "1.5", "LEGAL_RAG_DB_READ_TIMEOUT_SECONDS": "4",
        "LEGAL_RAG_DB_WRITE_TIMEOUT_SECONDS": "1", "LEGAL_RAG_DB_POOL_TIMEOUT_SECONDS": "0.5",
        "LEGAL_RAG_DB_MAX_ATTEMPTS": "1", "LEGAL_RAG_DB_MAX_TOTAL_SECONDS": "10"})
    assert (db.connect_timeout_seconds, db.read_timeout_seconds, db.max_attempts) == (1.5, 4.0, 1)
    for bad in ({"LEGAL_RAG_DB_READ_TIMEOUT_SECONDS": "abc"}, {"LEGAL_RAG_DB_MAX_ATTEMPTS": "1.5"},
                {"LEGAL_RAG_DB_READ_TIMEOUT_SECONDS": "0"}):
        with pytest.raises(ValueError) as caught:
            LegalRagDatabaseSettings.from_env(bad)
        assert "abc" not in str(caught.value)


def test_the_bounded_client_uses_explicit_httpx_phase_timeouts_and_no_session_state(monkeypatch):
    captured = {}
    monkeypatch.setattr(parent, "create_client", lambda url, key, options=None: captured.update(
        url=url, key=key, options=options) or "client")
    db = LegalRagDatabaseSettings(connect_timeout_seconds=1.5, read_timeout_seconds=3, write_timeout_seconds=1,
                                  pool_timeout_seconds=0.5, max_attempts=1)
    assert build_bounded_client("https://example.invalid", "fake-key", db) == "client"
    timeout = captured["options"].postgrest_client_timeout
    assert isinstance(timeout, httpx.Timeout)
    assert (timeout.connect, timeout.read, timeout.write, timeout.pool) == (1.5, 3.0, 1.0, 0.5)
    assert captured["options"].auto_refresh_token is False and captured["options"].persist_session is False


def test_a_real_client_object_is_constructed_without_any_network_io():
    client = build_bounded_client("https://example.invalid", "fake-key", LegalRagDatabaseSettings())
    assert client is not None  # the autouse fixture proves no socket was opened


def test_repository_retry_count_comes_from_the_same_settings(world, manifest):
    seen = []
    factory = build_retrieval_factory(
        settings_for(world, manifest, database=LegalRagDatabaseSettings(max_attempts=1)),
        client_factory=lambda: object(), repository_factory=lambda client, db: seen.append(db.max_attempts) or FakeRepository(world, dense=[]))
    factory(Context())
    assert seen == [1]
    default_repo = parent.default_repository(object(), LegalRagDatabaseSettings(max_attempts=2))
    assert isinstance(default_repo, SupabaseLegalVectorRepository) and default_repo.max_attempts == 2


# --- opt-in settings: default OFF, fail closed when half-configured -------------------------------------
def test_everything_is_off_by_default_and_nothing_is_constructed():
    settings = LegalRagRetrievalSettings.from_env({})
    assert settings.enabled is False
    assert build_retrieval_factory(settings, client_factory=lambda: pytest.fail("client created")) is None


@pytest.mark.parametrize("value", ["", "false"])
def test_unset_or_false_keeps_retrieval_off(value):
    assert LegalRagRetrievalSettings.from_env({"LEGAL_RAG_RETRIEVAL_ENABLED": value}).enabled is False


@pytest.mark.parametrize("value", ["yes", "1", "True ", "True", "enabled", "tru", "no", "0", "FALSE"])
def test_only_an_exact_true_or_false_is_accepted_everything_else_fails_closed(value):
    with pytest.raises(ValueError) as caught:
        LegalRagRetrievalSettings.from_env({"LEGAL_RAG_RETRIEVAL_ENABLED": value})
    assert repr(value) not in str(caught.value)


def test_enabled_without_the_full_binding_fails_closed(tmp_path):
    base = {"LEGAL_RAG_RETRIEVAL_ENABLED": "true", "LEGAL_RAG_CORPUS_VERSION": CORPUS,
            "LEGAL_RAG_NAMESPACE_ID": "a" * 64, "LEGAL_RAG_NAMESPACE_MANIFEST": str(tmp_path / "m.json")}
    assert LegalRagRetrievalSettings.from_env(base).enabled is True
    for missing in ("LEGAL_RAG_CORPUS_VERSION", "LEGAL_RAG_NAMESPACE_ID", "LEGAL_RAG_NAMESPACE_MANIFEST"):
        with pytest.raises(ValueError) as caught:
            LegalRagRetrievalSettings.from_env({k: v for k, v in base.items() if k != missing})
        assert missing in str(caught.value)
    for bad_id in ("A" * 64, "a" * 63, "ns-" + "a" * 61, ""):
        with pytest.raises(ValueError):
            LegalRagRetrievalSettings.from_env({**base, "LEGAL_RAG_NAMESPACE_ID": bad_id})
    with pytest.raises(ValueError):
        LegalRagRetrievalSettings.from_env({**base, "LEGAL_RAG_CORPUS_VERSION": "x" * 51})


# --- Task 2: corpus_version -> approved Gemini namespace ----------------------------------------------
def test_the_approved_namespace_is_loaded_only_when_it_hashes_to_the_pinned_id(world, manifest):
    namespace = load_approved_namespace(settings_for(world, manifest))
    assert namespace == world.namespace and namespace.namespace_id == world.namespace.namespace_id
    plain = manifest.parent / "plain.json"
    plain.write_text(json.dumps(world.namespace.model_dump(mode="json")), encoding="utf-8")
    assert load_approved_namespace(settings_for(world, plain)) == world.namespace


def test_a_namespace_that_does_not_match_the_pinned_id_is_refused(world, manifest):
    with pytest.raises(ValueError):
        load_approved_namespace(settings_for(world, manifest, namespace_id="f" * 64))
    tampered = json.loads(manifest.read_text(encoding="utf-8"))
    tampered["namespace"]["embedding_generation"] = "another-generation"
    manifest.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError):
        load_approved_namespace(settings_for(world, manifest))


@pytest.mark.parametrize("field,value", [
    ("model_id", "gemini-embedding-1"), ("input_policy_version", "other-policy-v9"), ("usable_input_tokens", 100)])
def test_a_namespace_that_disagrees_with_the_gemini_settings_is_refused(world, tmp_path, field, value):
    data = world.namespace.model_dump(mode="json")
    data[field] = value
    from app.schemas.legal_ingestion import VectorNamespace

    changed = VectorNamespace.model_validate(data)
    path = tmp_path / "other.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_approved_namespace(settings_for(world, path, namespace_id=changed.namespace_id), GeminiEmbeddingSettings())


@pytest.mark.parametrize("content", [None, "", "not json", "[]", "{}", '{"namespace": 5}'])
def test_missing_or_malformed_manifests_fail_closed_without_echoing_content(world, tmp_path, content):
    path = tmp_path / "bad.json"
    if content is not None:
        path.write_text(content + SECRET, encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        load_approved_namespace(settings_for(world, path))
    assert SECRET not in str(caught.value) and SECRET not in repr(caught.value)


def test_the_factory_loads_and_verifies_the_namespace_at_startup(world, manifest):
    with pytest.raises(ValueError):
        build_retrieval_factory(settings_for(world, manifest, namespace_id="f" * 64), client_factory=lambda: object())


def test_a_review_with_another_corpus_version_is_refused_before_any_client_is_created(world, manifest):
    calls = []
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: calls.append("client"))
    with pytest.raises(RetrievalRefused) as caught:
        factory(Context("other-corpus-v2"))
    assert caught.value.code == "RETRIEVAL_CORPUS_MISMATCH" and calls == []


def test_the_broker_is_bound_to_the_pinned_namespace_not_to_the_corpus_label(world, manifest):
    repo = FakeRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: repo)
    broker = factory(Context())
    assert isinstance(broker, RetrievalBroker) and broker.policy.namespace == world.namespace
    assert broker.metadata.embedding_namespace_id == world.namespace.namespace_id
    assert broker.metadata.corpus_version == CORPUS != broker.metadata.embedding_namespace_id
    assert broker.policy.max_total == 300  # the MVP-review policy (H3: 100 per kind), not a custom one


def test_each_review_gets_its_own_broker_and_budget_but_one_client_per_process(world, manifest):
    clients = []
    factory = build_retrieval_factory(
        settings_for(world, manifest), client_factory=lambda: clients.append(1) or "client",
        repository_factory=lambda client, db: FakeRepository(world, dense=[]))
    first, second = factory(Context()), factory(Context())
    assert first is not second and first.policy == second.policy and len(clients) == 1


def test_factory_failures_never_leak_secrets(world, manifest):
    def boom():
        raise RuntimeError(f"connect failed {SECRET}")

    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=boom)
    with pytest.raises(RetrievalRefused) as caught:
        factory(Context())
    assert caught.value.code == "RETRIEVAL_UNAVAILABLE"
    assert SECRET not in str(caught.value) and caught.value.__cause__ is None


# --- Task 3: ContractWorker wiring (default OFF) -------------------------------------------------------
def test_worker_default_has_no_retrieval_and_legacy_construction_is_unchanged():
    runner, _, _ = make_worker()
    assert not isinstance(runner.adapter, BoundedAdapter)  # bounded=False legacy helper
    bounded = ContractWorker(runner.repository, runner.storage, runner.adapter, runner.settings)
    assert isinstance(bounded.adapter, BoundedAdapter) and bounded.adapter.retrieval is None


def test_worker_passes_the_parent_factory_to_the_bounded_adapter_only_when_given():
    runner, _, _ = make_worker()

    def factory(context):
        raise AssertionError("must not be called at construction")

    wired = ContractWorker(runner.repository, runner.storage, runner.adapter, runner.settings, retrieval_factory=factory)
    assert wired.adapter.retrieval is factory


def test_retrieval_requires_the_isolated_child_process():
    runner, _, _ = make_worker()
    with pytest.raises(ValueError):
        ContractWorker(runner.repository, runner.storage, runner.adapter, runner.settings, bounded=False,
                       retrieval_factory=lambda context: None)


def run_worker(world, private_root, monkeypatch, adapter, factory):
    runner, repo, _ = make_worker()
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    runner.adapter = BoundedAdapter(adapter, retrieval=factory, retrieval_timeout_seconds=5.0)
    repo.task["corpus_version"] = CORPUS
    runner.review_once()
    return runner, repo


def test_worker_review_reads_through_the_parent_broker_and_records_provenance(world, manifest, private_root, monkeypatch):
    legal = FakeRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: legal)
    adapter = ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=2, quiet=True)
    _, repo = run_worker(world, private_root, monkeypatch, adapter, factory)
    assert legal.count("lexical_search") == 2
    events = [p["p_event"] for name, p in repo.calls if name == "record_review_component_event"]
    retrievals = [e for e in events if e["kind"] == "start" and e["metadata"]["stage"] == "retrieval"
                  and e["metadata"].get("embedding_namespace_id")]
    assert len(retrievals) == 2 and all(
        e["metadata"]["embedding_namespace_id"] == world.namespace.namespace_id
        and e["metadata"]["corpus_version"] == CORPUS and e["metadata"]["provider"] == "gemini" for e in retrievals)
    assert not any(SECRET in json.dumps(e) for e in events) and repo.report is not None


def test_worker_review_with_another_corpus_never_reaches_the_database(world, manifest, private_root, monkeypatch):
    legal = FakeRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest, corpus_version="approved-corpus-v9"),
                                      client_factory=lambda: "client", repository_factory=lambda client, db: legal)
    adapter = ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=1, quiet=True)
    run_worker(world, private_root, monkeypatch, adapter, factory)  # task corpus is CORPUS, approval is for another label
    assert legal.calls == []


def test_regeneration_shares_one_review_budget(world, manifest, private_root, monkeypatch):
    legal = FakeRepository(world, dense=[])
    from app.integrations.ai.legal_rag_boundary import RetrievalPolicy

    factory = build_retrieval_factory(
        settings_for(world, manifest), client_factory=lambda: "client", repository_factory=lambda client, db: legal,
        policy_factory=lambda namespace: RetrievalPolicy(namespace, max_search=5, max_lexical=3, max_exact=5, max_evidence=5))
    adapter = ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=2, quiet=True, invalid_first=True)
    _, repo = run_worker(world, private_root, monkeypatch, adapter, factory)
    # initial attempt: 2 reads; the forced regeneration asks for 2 more but only 1 remains in the 3-read review budget
    assert legal.count("lexical_search") == 3


def test_disabled_feature_worker_runs_the_legacy_pipeline_without_a_broker(world, private_root, monkeypatch):
    runner, repo, _ = make_worker()
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    runner.adapter = BoundedAdapter(ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=1, quiet=True))
    runner.review_once()
    assert repo.report is not None
    events = [p["p_event"] for name, p in repo.calls if name == "record_review_component_event"]
    assert not any(e.get("metadata") and e["metadata"].get("embedding_namespace_id") for e in events)


def test_lost_lease_at_the_acknowledgement_blocks_the_database_read(world, manifest, private_root, monkeypatch):
    legal = FakeRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: legal)
    runner, repo, _ = make_worker()
    original = repo.rpc

    def rpc(name, **parameters):
        if name == "record_review_component_event" and parameters["p_event"].get("metadata", {}).get("embedding_namespace_id"):
            return False  # the database refuses the receipt: lease/execution no longer current
        return original(name, **parameters)

    repo.rpc = rpc
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    runner.adapter = BoundedAdapter(
        ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=1, quiet=True), retrieval=factory)
    repo.task["corpus_version"] = CORPUS
    runner.review_once()
    assert legal.calls == [] and repo.report is None


def test_a_hung_database_read_does_not_hold_the_worker_past_its_call_deadline(world, manifest, private_root, monkeypatch):
    from app.tests.test_retrieval_ipc import SlowRepository

    legal = SlowRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: legal)
    adapter = ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=2, quiet=True)
    runner, repo, _ = make_worker()
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    runner.adapter = BoundedAdapter(adapter, retrieval=factory, retrieval_timeout_seconds=1.0)
    repo.task["corpus_version"] = CORPUS
    started = time.monotonic()
    runner.review_once()
    legal.release.set()
    assert time.monotonic() - started < 30 and legal.count("lexical_search") == 1


def test_worker_entry_point_is_off_by_default_and_passes_the_factory_to_the_worker():
    off = parent.retrieval_wiring_from_env({})
    assert (off.factory, off.retrieval_timeout_seconds) == (None, None)
    source = (Path(__file__).resolve().parents[2] / "scripts/run_contract_worker.py").read_text(encoding="utf-8")
    assert "retrieval_wiring_from_env(os.environ)" in source
    assert "retrieval_factory=retrieval.factory" in source
    assert "retrieval_timeout_seconds=retrieval.retrieval_timeout_seconds" in source
    example = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    assert "LEGAL_RAG_RETRIEVAL_ENABLED=false" in example and "LEGAL_RAG_RETRIEVAL_ENABLED=true" not in example
    assert not any(line.startswith("LEGAL_RAG_NAMESPACE_ID=") for line in example.splitlines())  # no pinned id in the repo


# --- Phase III-E finalization: the validated timeout reaches the BoundedAdapter -----------------------------
class ParentProbe:
    def analyze(self, context, *, regeneration=False):  # never run in these construction tests
        raise AssertionError("not called")


def noop_factory(context):
    raise AssertionError("must not be called at construction")


def worker_with(factory, settings=None, **kw):
    from app.core.review_config import ReviewSettings
    from app.tests.test_contract_worker import FakeStorage, WorkerRepository

    return ContractWorker(WorkerRepository(), FakeStorage(), ParentProbe(), settings or ReviewSettings(),
                          cleanup_workspaces=lambda contract: None, retrieval_factory=factory, **kw)


def test_configured_retrieval_timeout_reaches_the_bounded_adapter():
    assert worker_with(noop_factory, retrieval_timeout_seconds=7.5).adapter.retrieval_timeout_seconds == 7.5


def test_default_timeout_is_unchanged_and_legacy_workers_have_none():
    assert worker_with(noop_factory).adapter.retrieval_timeout_seconds == 10.0  # BoundedAdapter default, not invented
    legacy = worker_with(None)
    assert legacy.adapter.retrieval is None and legacy.adapter.retrieval_timeout_seconds == 10.0


@pytest.mark.parametrize("value", [0, -1, 60, 61, float("inf"), float("nan"), True, "10", object()])
def test_invalid_or_attempt_exceeding_timeouts_fail_closed(value):
    # ReviewSettings().ai_timeout_seconds == 60: a single read must fit strictly inside one attempt
    with pytest.raises(ValueError):
        worker_with(noop_factory, retrieval_timeout_seconds=value)


def test_a_timeout_without_a_factory_is_a_configuration_error_not_silently_ignored():
    with pytest.raises(ValueError):
        worker_with(None, retrieval_timeout_seconds=5.0)


def test_timeout_must_fit_inside_the_attempt_of_the_worker_settings():
    from app.core.review_config import ReviewSettings

    short = ReviewSettings(ai_timeout_seconds=20, lease_seconds=200)
    assert worker_with(noop_factory, short, retrieval_timeout_seconds=19.9).adapter.retrieval_timeout_seconds == 19.9
    with pytest.raises(ValueError):
        worker_with(noop_factory, short, retrieval_timeout_seconds=20)


def env_for(world, manifest, **extra):
    return {"LEGAL_RAG_RETRIEVAL_ENABLED": "true", "LEGAL_RAG_CORPUS_VERSION": CORPUS,
            "LEGAL_RAG_NAMESPACE_ID": world.namespace.namespace_id, "LEGAL_RAG_NAMESPACE_MANIFEST": str(manifest),
            **extra}


def test_per_call_timeout_must_sit_between_one_attempt_and_the_repository_phase_bound(world, manifest):
    default = LegalRagDatabaseSettings()  # per attempt 10 s, phase bound 20.75 s
    assert (default.per_attempt_seconds, default.phase_timeout_bound_seconds) == (10.0, 20.75)
    for value in ("10", "15", "20.75"):
        wiring = parent.retrieval_wiring_from_env(env_for(world, manifest, LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=value))
        assert wiring.retrieval_timeout_seconds == float(value) and callable(wiring.factory)
    for value in ("3", "9.99", "20.76", "60"):
        with pytest.raises(ValueError):
            parent.retrieval_wiring_from_env(env_for(world, manifest, LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS=value))
    one_attempt = {"LEGAL_RAG_DB_MAX_ATTEMPTS": "1", "LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS": "10"}
    assert parent.retrieval_wiring_from_env(env_for(world, manifest, **one_attempt)).retrieval_timeout_seconds == 10.0


def test_wiring_defaults_to_the_documented_timeout_and_is_off_without_the_flag(world, manifest):
    assert parent.retrieval_wiring_from_env(env_for(world, manifest)).retrieval_timeout_seconds == 10.0
    off = parent.retrieval_wiring_from_env({"LEGAL_RAG_RETRIEVAL_TIMEOUT_SECONDS": "3"})
    assert (off.factory, off.retrieval_timeout_seconds) == (None, None)


def test_a_worker_with_a_configured_timeout_abandons_a_hung_read_at_that_timeout(
        world, manifest, private_root, monkeypatch):
    from app.core.review_config import ReviewSettings
    from app.tests.test_contract_worker import FakeStorage, WorkerRepository
    from app.tests.test_retrieval_ipc import SlowRepository

    legal = SlowRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "c",
                                      repository_factory=lambda client, db: legal)
    repo = WorkerRepository()
    repo.task["corpus_version"] = CORPUS
    adapter = ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=2, quiet=True)
    runner = ContractWorker(repo, FakeStorage(), adapter, ReviewSettings(), cleanup_workspaces=lambda c: None,
                            retrieval_factory=factory, retrieval_timeout_seconds=1.0)
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    started = time.monotonic()
    runner.review_once()
    legal.release.set()
    assert runner.adapter.retrieval_timeout_seconds == 1.0
    assert time.monotonic() - started < 30 and legal.count("lexical_search") == 1


# --- fencing evidence ---------------------------------------------------------------------------------
def refuse_receipts(repo, *, on):
    """Make the fake database refuse retrieval receipts of one kind, as the SQL function does once the lease is lost."""
    original, starts = repo.rpc, set()

    def rpc(name, **parameters):
        if name == "record_review_component_event":
            event = parameters["p_event"]
            metadata = event.get("metadata") or {}
            if event["kind"] == "start" and metadata.get("embedding_namespace_id"):
                starts.add(event["call_id"])
                if on == "start":
                    return False
            if event["kind"] == "finish" and event["call_id"] in starts and on == "finish":
                return False
        return original(name, **parameters)

    repo.rpc = rpc


def lease_run(world, manifest, private_root, monkeypatch, on, marker):
    legal = FakeRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: legal)
    runner, repo, _ = make_worker()
    refuse_receipts(repo, on=on)
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    runner.adapter = BoundedAdapter(
        ProbeAdapter(world.namespace.model_dump(mode="json"), "budget", calls=1, quiet=True, marker=str(marker)),
        retrieval=factory)
    repo.task["corpus_version"] = CORPUS
    runner.review_once()
    return legal, repo


def test_lease_lost_before_the_read_means_no_database_call(world, manifest, private_root, monkeypatch, tmp_path):
    marker = tmp_path / "child-got-a-result"
    legal, repo = lease_run(world, manifest, private_root, monkeypatch, "start", marker)
    assert legal.calls == [] and repo.report is None and not marker.exists()


def test_lease_lost_during_the_read_means_the_result_is_never_delivered(
        world, manifest, private_root, monkeypatch, tmp_path):
    marker = tmp_path / "child-got-a-result"
    legal, repo = lease_run(world, manifest, private_root, monkeypatch, "finish", marker)
    assert legal.count("lexical_search") == 1  # the read ran before the loss was visible ...
    assert repo.report is None and not marker.exists()  # ... but its finish receipt was refused: nothing reached the child


def test_with_both_receipts_accepted_the_child_does_receive_the_result(
        world, manifest, private_root, monkeypatch, tmp_path):
    marker = tmp_path / "child-got-a-result"
    legal, repo = lease_run(world, manifest, private_root, monkeypatch, "never", marker)
    assert legal.count("lexical_search") == 1 and marker.exists() and repo.report is not None


def test_the_factory_broker_refuses_to_read_without_an_active_acknowledging_recorder(world, manifest):
    from app.integrations.ai.provenance import tracing

    legal = FakeRepository(world, dense=[])
    factory = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                      repository_factory=lambda client, db: legal)
    broker = factory(Context())
    assert broker.require_fence is True
    body = {"op": "lexical_search", "namespace": world.namespace.model_dump(mode="json"), "query": "q", "limit": 5}
    assert broker.handle(body) == {"error": "RETRIEVAL_FENCED"} and legal.calls == []  # no recorder = no fence = no read
    with tracing(lambda event: None):
        assert "ok" in broker.handle(body)
