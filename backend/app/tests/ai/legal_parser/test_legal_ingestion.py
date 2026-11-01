"""Offline ingestion contracts. Every external service is injected/faked."""

import hashlib
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.gemini_embedding import (
    GeminiEmbeddingProvider,
    SQLiteEmbeddingCache,
    embedding_cache_key,
    embedding_payload_size_bytes,
)
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from app.schemas.legal_ingestion import IngestionPlan, VectorSearchRequest
from app.services.legal_ingestion import (
    LegalEmbeddingIngestionWorker,
    LegalIngestionError,
    dry_run_report,
    prepare_ingestion_plan,
    validate_destination,
)
from app.tests.ai.legal_parser.activation_fixtures import approved_corpus
from app.tests.ai.legal_parser.test_gemini_embedding_provider import FakeModels

HOST = "fntbymywgrjrdghqmixp.supabase.co"


@pytest.fixture
def plan(tmp_path):
    _, _, approval = approved_corpus(tmp_path)
    (tmp_path / "verification-approval-v1.json").write_text(approval.model_dump_json(), encoding="utf-8")
    return prepare_ingestion_plan(tmp_path, settings=GeminiEmbeddingSettings(), expected_host=HOST)


class MemoryRepository:
    """Durable-state fake shared across separate workers, not a database/RLS substitute."""

    def __init__(self):
        self.items = {}
        self.embeddings = {}
        self.events = {}
        self.calls = []
        self.stage_sizes = []
        self.staged_chunk_ids = []
        self.state_read_calls = 0
        self.lease = None
        self.fail_complete = False

    def preflight(self):
        self.calls.append("preflight")
        return {"storage_version": "legal-rag-storage-v1"}

    def begin(self, plan, worker_id, lease_seconds):
        if self.lease is not None:
            raise LegalVectorStoreError("INGESTION_LEASE_UNAVAILABLE")
        self.lease = worker_id
        self.plan = plan
        self.calls.append("begin")

    def run_item_states(self, run_id):
        self.state_read_calls += 1
        return deepcopy(self.items)

    def stage(self, plan, items, worker_id):
        assert worker_id == self.lease
        self.stage_sizes.append(len(items))
        for item in items:
            key = item.chunk.chunk_id
            self.staged_chunk_ids.append(key)
            self.items.setdefault(key, {"status": "pending", "token_count": None})
            if key in self.embeddings:
                self.items[key]["status"] = "skipped"
        self.calls.append("stage")
        return deepcopy(self.items)

    def progress(self, run_id, worker_id, chunk_id, update):
        assert worker_id == self.lease
        if "event_id" in update:
            if len(self.events) >= self.plan.max_api_requests:
                raise LegalVectorStoreError("INGESTION_BUDGET_EXHAUSTED")
            self.events[update["event_id"]] = update
        else:
            self.items[chunk_id].update(update)
        self.calls.append("progress")

    def complete(self, run_id, worker_id, item, record):
        assert worker_id == self.lease
        if self.fail_complete:
            raise LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")
        self.embeddings.setdefault(item.chunk.chunk_id, record)
        self.items[item.chunk.chunk_id]["status"] = "embedded"

    def finish(self, run_id, worker_id, *, cancelled=False):
        assert worker_id == self.lease
        self.lease = None
        done = sum(i["status"] in {"embedded", "skipped"} for i in self.items.values())
        return {"status": "cancelled" if cancelled else "completed" if done == len(self.plan.items) else "partial",
                "completed": done, "request_attempt_reservations": len(self.events)}


def make_worker(
    repo, models=None, *, cancelled=lambda: False, max_attempts=3,
    tpm=10_000_000, max_batch_payload_bytes=8 * 1024 * 1024,
):
    from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit

    settings = GeminiEmbeddingSettings(api_key="synthetic-test-only", live_requests_enabled=True,
                                       min_request_interval_seconds=0, max_attempts=max_attempts,
                                       max_batch_payload_bytes=max_batch_payload_bytes)
    clock = [0.0]

    def advance_clock(seconds):
        clock[0] += max(seconds, 60.0)

    runtime = GeminiRuntime(
        default_limit=ModelRateLimit(10_000, tpm),
        max_concurrency=20,
        sleep=advance_clock,
        clock=lambda: clock[0],
    )
    provider = GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=models or FakeModels()),
                                       runtime=runtime, sleep=lambda _: None)
    return LegalEmbeddingIngestionWorker(repo, provider, cancelled=cancelled)


def batch_plan(tmp_path, count=5):
    body = "\n\n".join(
        f"### Điều {index}. Nghĩa vụ {index}\n\n1. Quy tắc riêng số {index}."
        for index in range(1, count + 1)
    )
    _, _, approval = approved_corpus(tmp_path, body=body)
    (tmp_path / "verification-approval-v1.json").write_text(
        approval.model_dump_json(), encoding="utf-8"
    )
    return prepare_ingestion_plan(
        tmp_path, settings=GeminiEmbeddingSettings(), expected_host=HOST,
        sample_size=None, batch_size=5,
    )


def execute(worker, plan, **overrides):
    options = dict(execute=True, allow_live_api=True, allow_database_writes=True,
                   approved_manifest_sha256=plan.manifest_sha256, database_url="https://" + HOST)
    options.update(overrides)
    return worker.run(plan, **options)


def test_dry_run_never_touches_any_client(plan):
    worker = LegalEmbeddingIngestionWorker(object(), object())
    report = worker.run(plan)
    assert report["api_requests_performed"] == report["database_operations_performed"] == 0
    assert report["token_count_status"] == "TOKEN_COUNT_UNVERIFIED"
    assert report["manifest_sha256"] == plan.manifest_sha256
    assert report == dry_run_report(plan)


@pytest.mark.parametrize("override", [
    {"allow_live_api": False}, {"allow_database_writes": False},
    {"approved_manifest_sha256": "0" * 64}, {"database_url": "https://old-project.supabase.co"},
])
def test_execution_requires_exact_scope_and_opt_ins(plan, override):
    repo = MemoryRepository()
    with pytest.raises(LegalIngestionError):
        execute(make_worker(repo), plan, **override)
    assert repo.calls == []


def test_idempotent_second_run_skips_api_and_keeps_context_flags(plan):
    repo = MemoryRepository()
    models = FakeModels()
    assert execute(make_worker(repo, models), plan)["status"] == "completed"
    assert repo.state_read_calls == 1
    assert len(repo.staged_chunk_ids) == len(plan.items)
    assert len(models.count_calls) == len(models.embed_calls) == 1
    assert execute(make_worker(repo, models), plan)["status"] == "completed"
    assert repo.state_read_calls == 2
    assert len(repo.staged_chunk_ids) == len(plan.items)
    assert len(models.count_calls) == len(models.embed_calls) == 1
    record = next(iter(repo.embeddings.values()))
    assert record.activation_decision == plan.items[0].request.activation_decision
    assert record.activation_decision.requires_parent_expansion
    assert not record.activation_decision.independent_citation_eligible


def test_resume_skips_previously_completed_checkpoint_items(tmp_path):
    plan = batch_plan(tmp_path, count=20)
    repo = MemoryRepository()
    completed = plan.items[:10]
    for item in completed:
        repo.items[item.chunk.chunk_id] = {"status": "embedded", "token_count": 10}
        repo.embeddings[item.chunk.chunk_id] = object()

    models = FakeModels(counts=[10] * 10, vectors=[[[0.4] * 768 for _ in range(10)]])
    result = execute(make_worker(repo, models), plan, execution_batch_size=10)

    assert result["status"] == "completed"
    assert repo.staged_chunk_ids == [item.chunk.chunk_id for item in plan.items[10:]]
    assert repo.stage_sizes == [5, 5]
    assert len(models.count_calls) == 10
    assert len(models.embed_calls) == 1


def test_worker_counts_each_input_then_embeds_one_ordered_batch(tmp_path):
    plan = batch_plan(tmp_path)
    repo = MemoryRepository()
    vectors = [[(index + 1) / 10] * 768 for index in range(5)]
    models = FakeModels(counts=[11, 12, 13, 14, 15], vectors=[vectors])

    result = execute(make_worker(repo, models), plan)

    assert result["status"] == "completed"
    assert len(models.count_calls) == 5
    assert len(models.embed_calls) == 1
    assert len(models.embed_calls[0]["contents"]) == 5
    assert len(repo.embeddings) == 5
    for index, item in enumerate(plan.items):
        record = repo.embeddings[item.chunk.chunk_id]
        assert record.vector == vectors[index]
        assert record.embedding_text_sha256 == item.request.embedding_text_sha256
        assert record.token_count == 11 + index
    batch_events = [event for event in repo.events.values() if event["operation"] == "embedding"]
    assert len(batch_events) == 5  # durable per-item reservations for one HTTP batch attempt
    assert len({event["batch_request_id"] for event in batch_events}) == 1
    assert all(event["batch_input_count"] == 5 for event in batch_events)
    assert all(event["accounting_unit"] == "per_item_budget_reservation" for event in batch_events)
    assert execute(make_worker(repo, models), plan)["status"] == "completed"
    assert len(models.count_calls) == 5 and len(models.embed_calls) == 1


@pytest.mark.parametrize("execution_size", [10, 20])
def test_execution_batch_override_preserves_plan_manifest_and_stage_batching(tmp_path, execution_size):
    plan = batch_plan(tmp_path, count=20)
    manifest_sha256 = plan.manifest_sha256
    repo = MemoryRepository()
    models = FakeModels(
        counts=[9] * 20,
        vectors=[[[0.2] * 768 for _ in range(execution_size)] for _ in range(20 // execution_size)],
    )

    result = execute(make_worker(repo, models), plan, execution_batch_size=execution_size)

    assert result["status"] == "completed"
    assert plan.batch_size == 5
    assert plan.manifest_sha256 == manifest_sha256
    assert repo.plan.manifest_sha256 == manifest_sha256
    assert repo.stage_sizes == [5, 5, 5, 5]
    assert len(models.embed_calls) == 20 // execution_size
    assert [len(call["contents"]) for call in models.embed_calls] == [execution_size] * (
        20 // execution_size
    )
    assert len(repo.embeddings) == 20
    assert all(
        repo.embeddings[item.chunk.chunk_id].embedding_text_sha256
        == item.request.embedding_text_sha256
        for item in plan.items
    )
    embedding_events = [event for event in repo.events.values() if event["operation"] == "embedding"]
    assert all(event["batch_input_count"] == execution_size for event in embedding_events)
    assert all(event["batch_token_total"] == execution_size * 9 for event in embedding_events)
    assert all(event["batch_payload_bytes"] > 0 for event in embedding_events)


def test_execution_batch_splits_to_fit_model_tpm(tmp_path):
    plan = batch_plan(tmp_path, count=10)
    repo = MemoryRepository()
    models = FakeModels(
        counts=[9] * 10,
        vectors=[[[0.2] * 768 for _ in range(5)], [[0.3] * 768 for _ in range(5)]],
    )

    result = execute(make_worker(repo, models, tpm=45), plan, execution_batch_size=10)

    assert result["status"] == "completed"
    assert [len(call["contents"]) for call in models.embed_calls] == [5, 5]
    events = [event for event in repo.events.values() if event["operation"] == "embedding"]
    assert {event["batch_input_count"] for event in events} == {5}
    assert {event["batch_token_total"] for event in events} == {45}


def test_execution_batch_splits_to_fit_payload_cap(tmp_path):
    plan = batch_plan(tmp_path, count=10)
    largest_single = max(embedding_payload_size_bytes([item.request]) for item in plan.items)
    payload_cap = largest_single + 1
    repo = MemoryRepository()
    models = FakeModels(counts=[9] * 10, vectors=[[0.2] * 768 for _ in range(10)])

    result = execute(
        make_worker(repo, models, max_batch_payload_bytes=payload_cap),
        plan,
        execution_batch_size=10,
    )

    assert result["status"] == "completed"
    assert all(
        len(call["contents"]) == 1
        for call in models.embed_calls
    )
    assert len(repo.embeddings) == 10
    events = [event for event in repo.events.values() if event["operation"] == "embedding"]
    assert all(event["batch_payload_bytes"] <= payload_cap for event in events)


def test_failed_five_chunk_batch_resumes_in_ten_without_recount_or_duplicate(tmp_path):
    plan = batch_plan(tmp_path, count=20)
    repo = MemoryRepository()
    rate_limit = RuntimeError("429")
    rate_limit.code = 429
    rate_limit.response = SimpleNamespace(headers={"Retry-After": "3600"})
    first = FakeModels(counts=[9] * 5, vectors=[rate_limit])

    partial = execute(make_worker(repo, first, max_attempts=1), plan)
    failed_ids = {item.chunk.chunk_id for item in plan.items[:5]}
    assert partial["status"] == "partial"
    assert len(first.count_calls) == 5 and len(first.embed_calls) == 1

    resume = FakeModels(
        counts=[10] * 15,
        vectors=[[[0.4] * 768 for _ in range(10)], [[0.5] * 768 for _ in range(10)]],
    )
    resumed = execute(make_worker(repo, resume), plan, execution_batch_size=10)

    assert resumed["status"] == "completed"
    assert len(resume.count_calls) == 15  # verified token checkpoints for the failed five were reused
    assert [len(call["contents"]) for call in resume.embed_calls] == [10, 10]
    assert repo.plan.manifest_sha256 == plan.manifest_sha256
    assert len(repo.embeddings) == len({item.chunk.chunk_id for item in plan.items}) == 20
    assert failed_ids <= set(repo.embeddings)
    assert all(repo.items[item_id]["status"] == "embedded" for item_id in failed_ids)


def test_worker_batch_resume_uses_cached_vectors_after_database_failure(tmp_path):
    plan = batch_plan(tmp_path)
    repo = MemoryRepository()
    repo.fail_complete = True
    cache = SQLiteEmbeddingCache(tmp_path / "batch-resume.sqlite3")
    settings = GeminiEmbeddingSettings(
        api_key="synthetic-test-only", live_requests_enabled=True,
        min_request_interval_seconds=0,
    )

    def worker(models):
        from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit

        runtime = GeminiRuntime(
            default_limit=ModelRateLimit(10_000, 10_000_000), sleep=lambda _: None
        )
        provider = GeminiEmbeddingProvider(
            settings, client=SimpleNamespace(models=models), cache=cache,
            cache_namespace=plan.namespace.namespace_id, runtime=runtime,
            sleep=lambda _: None,
        )
        return LegalEmbeddingIngestionWorker(repo, provider)

    first_models = FakeModels(counts=[9] * 5, vectors=[[[0.3] * 768 for _ in range(5)]])
    with pytest.raises(LegalVectorStoreError, match="DATABASE_RETRY_EXHAUSTED"):
        execute(worker(first_models), plan)
    assert len(first_models.embed_calls) == 1
    keys = [
        hashlib.sha256(
            f"{plan.namespace.namespace_id}:{embedding_cache_key(item.request)}".encode()
        ).hexdigest()
        for item in plan.items
    ]
    assert all(cache.get(key) for key in keys)

    repo.lease = None
    repo.fail_complete = False
    resumed_models = FakeModels(counts=[10] * 5)
    assert execute(worker(resumed_models), plan)["status"] == "completed"
    assert resumed_models.count_calls == resumed_models.embed_calls == []
    assert len(repo.embeddings) == 5


def test_batch_provider_failure_keeps_all_chunk_token_checkpoints_for_resume(tmp_path):
    plan = batch_plan(tmp_path)
    repo = MemoryRepository()
    failure = RuntimeError("temporary batch service failure")
    failure.code = 503
    models = FakeModels(counts=[9] * 5, vectors=[failure])

    partial = execute(make_worker(repo, models, max_attempts=1), plan)

    assert partial["status"] == "partial"
    assert len(models.count_calls) == 5 and len(models.embed_calls) == 1
    assert all(repo.items[item.chunk.chunk_id]["token_count"] == 9 for item in plan.items)
    assert all(repo.items[item.chunk.chunk_id]["status"] == "failed" for item in plan.items)
    assert repo.lease is None

    resumed_models = FakeModels(counts=[10] * 5, vectors=[[[0.4] * 768 for _ in range(5)]])
    assert execute(make_worker(repo, resumed_models), plan)["status"] == "completed"
    assert resumed_models.count_calls == []
    assert len(resumed_models.embed_calls) == 1
    assert len(repo.embeddings) == 5


def test_retry_accounting_and_resume_reuses_verified_count(plan):
    repo = MemoryRepository()
    failure = RuntimeError("do not expose server token")
    failure.code = 503
    failed = FakeModels(vectors=[failure, failure, failure])
    assert execute(make_worker(repo, failed), plan)["status"] == "partial"
    assert len(failed.count_calls) == 1 and len(failed.embed_calls) == 3
    assert len(repo.events) == 4
    resumed = FakeModels()
    assert execute(make_worker(repo, resumed), plan)["status"] == "completed"
    assert resumed.count_calls == []
    assert len(resumed.embed_calls) == 1
    assert len(repo.events) == 5


def test_long_quota_retry_after_stops_partial_and_resumes_from_token_checkpoint(plan):
    repo = MemoryRepository()
    quota_error = RuntimeError("sensitive provider response")
    quota_error.code = 429
    quota_error.response = SimpleNamespace(headers={"Retry-After": "3600"})
    failed = FakeModels(vectors=[quota_error, [0.1] * 768])

    assert execute(make_worker(repo, failed), plan)["status"] == "partial"
    item = repo.items[plan.items[0].chunk.chunk_id]
    assert item["status"] == "failed"
    assert item["error_code"] == "GEMINI_PROVIDER_QUOTA_PAUSE"
    assert item["token_count"] == 10
    assert len(failed.count_calls) == len(failed.embed_calls) == 1
    assert repo.lease is None and not repo.embeddings

    resumed = FakeModels()
    assert execute(make_worker(repo, resumed), plan)["status"] == "completed"
    assert resumed.count_calls == []
    assert len(resumed.embed_calls) == 1
    assert len(repo.embeddings) == 1


def test_expired_lease_blocks_paid_request_and_checkpoint_recovers(plan):
    class ExpiringRepository(MemoryRepository):
        expire_once = True

        def progress(self, run_id, worker_id, chunk_id, update):
            if self.expire_once and update.get("operation") == "embedding":
                self.expire_once = False
                self.lease = None
                raise LegalVectorStoreError("INGESTION_LEASE_UNAVAILABLE")
            return super().progress(run_id, worker_id, chunk_id, update)

        def finish(self, run_id, worker_id, *, cancelled=False):
            if self.lease is None:
                raise LegalVectorStoreError("INGESTION_LEASE_UNAVAILABLE")
            return super().finish(run_id, worker_id, cancelled=cancelled)

    repo, models = ExpiringRepository(), FakeModels()
    with pytest.raises(LegalVectorStoreError, match="INGESTION_LEASE_UNAVAILABLE"):
        execute(make_worker(repo, models), plan)
    assert len(models.count_calls) == 1 and models.embed_calls == []
    assert repo.items[plan.items[0].chunk.chunk_id]["token_count"] == 10
    assert not repo.embeddings

    resumed = FakeModels()
    assert execute(make_worker(repo, resumed), plan)["status"] == "completed"
    assert resumed.count_calls == []
    assert len(resumed.embed_calls) == len(repo.embeddings) == 1


def test_expired_lease_after_api_success_reuses_cached_vector(plan, tmp_path):
    from app.integrations.ai.gemini_embedding import SQLiteEmbeddingCache

    class ExpiringCompleteRepository(MemoryRepository):
        expire_once = True

        def complete(self, run_id, worker_id, item, record):
            if self.expire_once:
                self.expire_once = False
                self.lease = None
                raise LegalVectorStoreError("INGESTION_LEASE_UNAVAILABLE")
            return super().complete(run_id, worker_id, item, record)

        def finish(self, run_id, worker_id, *, cancelled=False):
            if self.lease is None:
                raise LegalVectorStoreError("INGESTION_LEASE_UNAVAILABLE")
            return super().finish(run_id, worker_id, cancelled=cancelled)

    repo = ExpiringCompleteRepository()
    cache = SQLiteEmbeddingCache(tmp_path / "resume-cache.sqlite3")
    settings = GeminiEmbeddingSettings(
        api_key="synthetic-test-only", live_requests_enabled=True,
        min_request_interval_seconds=0,
    )

    def worker(models):
        provider = GeminiEmbeddingProvider(
            settings, client=SimpleNamespace(models=models), cache=cache,
            cache_namespace=plan.namespace.namespace_id, sleep=lambda _: None,
        )
        return LegalEmbeddingIngestionWorker(repo, provider)

    initial = FakeModels()
    with pytest.raises(LegalVectorStoreError, match="INGESTION_LEASE_UNAVAILABLE"):
        execute(worker(initial), plan)
    assert len(initial.count_calls) == len(initial.embed_calls) == 1
    assert repo.items[plan.items[0].chunk.chunk_id]["token_count"] == 10
    assert not repo.embeddings

    resumed = FakeModels()
    assert execute(worker(resumed), plan)["status"] == "completed"
    assert resumed.count_calls == resumed.embed_calls == []
    assert len(repo.embeddings) == 1


def test_retry_wait_budget_cannot_outlive_ingestion_lease(plan):
    repo = MemoryRepository()
    with pytest.raises(LegalIngestionError, match="PROVIDER_TIMEOUT_EXCEEDS_LEASE"):
        execute(make_worker(repo, max_attempts=5), plan)
    assert repo.calls == []


def test_failed_database_completion_recovers_without_losing_token_checkpoint(plan):
    repo = MemoryRepository()
    repo.fail_complete = True
    with pytest.raises(LegalVectorStoreError):
        execute(make_worker(repo), plan)
    assert repo.items[plan.items[0].chunk.chunk_id]["token_count"] == 10
    # DB checkpoint remains reusable whether release succeeded or the crashed lease expired.
    repo.lease = None
    repo.fail_complete = False
    models = FakeModels()
    assert execute(make_worker(repo, models), plan)["status"] == "completed"
    assert not models.count_calls


def test_token_budget_blocks_vector_without_truncation(plan):
    repo, models = MemoryRepository(), FakeModels(counts=[8193])
    original = plan.items[0].request.embedding_text
    assert execute(make_worker(repo, models), plan)["status"] == "partial"
    assert not models.embed_calls
    assert repo.items[plan.items[0].chunk.chunk_id]["status"] == "blocked"
    assert plan.items[0].request.embedding_text == original


def test_cancellation_after_count_leaves_resumable_checkpoint(plan):
    repo, models = MemoryRepository(), FakeModels()
    worker = make_worker(repo, models, cancelled=lambda: bool(models.count_calls))
    assert execute(worker, plan)["status"] == "cancelled"
    assert not models.embed_calls
    resumed = FakeModels()
    assert execute(make_worker(repo, resumed), plan)["status"] == "completed"
    assert not resumed.count_calls


def test_request_budget_fails_before_next_paid_request(plan):
    plan = plan.model_copy(update={"max_api_requests": 1})
    repo, models = MemoryRepository(), FakeModels()
    with pytest.raises(LegalVectorStoreError, match="INGESTION_BUDGET_EXHAUSTED"):
        execute(make_worker(repo, models), plan)
    assert len(models.count_calls) == 1 and not models.embed_calls


@pytest.mark.parametrize("change", [
    {"model_id": "another-model"}, {"model_revision": "new-revision"},
    {"input_policy_version": "new-policy"}, {"eligibility_policy_version": "new-eligibility"},
    {"corpus_snapshot_sha256": "b" * 64}, {"input_set_sha256": "c" * 64},
    {"embedding_generation": "phase3c-v2"},
])
def test_every_vector_identity_change_creates_a_new_namespace(plan, change):
    assert plan.namespace.model_copy(update=change).namespace_id != plan.namespace.namespace_id


def test_duplicate_and_missing_source_or_parent_cannot_enter_worker(plan):
    with pytest.raises(ValueError, match="unique"):
        IngestionPlan.model_validate(plan.model_copy(update={"items": plan.items * 2}).model_dump())
    for change in [{"documents": {}}, {"contexts": {}}]:
        with pytest.raises(ValueError):
            IngestionPlan.model_validate(plan.model_copy(update=change).model_dump())
    altered = plan.model_dump()
    context = next(iter(altered["contexts"].values()))
    context["source_text"] = "invented context"
    with pytest.raises(ValueError, match="validated source"):
        IngestionPlan.model_validate(altered)


@pytest.mark.parametrize("vector", [[0.0]*768, [0.1]*767, [float("nan")]*768, [float("inf")]*768, [True]*768])
def test_query_vectors_validate_dimensions_finite_and_nonzero(plan, vector):
    with pytest.raises(ValueError):
        VectorSearchRequest(namespace=plan.namespace, vector=vector)


def test_search_is_namespace_scoped_and_preserves_filters(plan):
    calls = []

    def rpc(name, args):
        calls.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=[]))

    repo = SupabaseLegalVectorRepository(SimpleNamespace(rpc=rpc))
    request = VectorSearchRequest(namespace=plan.namespace, vector=[0.1]*768,
                                  document_id="TEST", scope_category="amendment_quote")
    assert repo.search(request) == []
    args = calls[0][1]
    assert args["p_namespace_id"] == plan.namespace.namespace_id
    assert args["p_namespace"] == plan.namespace.model_dump(mode="json")
    assert args["p_document_id"] == "TEST" and args["p_scope_category"] == "amendment_quote"
    assert args["p_approximate"] is False


def test_db_retries_are_bounded_and_errors_do_not_leak_secrets():
    calls = []

    def rpc(*_):
        calls.append(1)
        raise httpx.ReadTimeout("sensitive token and source content")

    repo = SupabaseLegalVectorRepository(SimpleNamespace(rpc=rpc), sleep=lambda _: None)
    with pytest.raises(LegalVectorStoreError) as err:
        repo.preflight()
    assert str(err.value) == "DATABASE_RETRY_EXHAUSTED" and len(calls) == 3


def test_rpc_retries_remote_protocol_error_as_connection_failure(caplog):
    calls = []

    def rpc(name, params):
        calls.append((name, params))
        if len(calls) == 1:
            raise httpx.RemoteProtocolError("sensitive response detail")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data={"ok": True}))

    repo = SupabaseLegalVectorRepository(SimpleNamespace(rpc=rpc), sleep=lambda _: None)
    params = {"p_run_id": "safe-run", "p_chunk_id": "safe-chunk"}
    assert repo._rpc("legal_rag_complete_item", params) == {"ok": True}
    assert calls == [("legal_rag_complete_item", params)] * 2
    assert '"category":"connection"' in caplog.text
    assert '"retryable":true' in caplog.text
    assert '"exception_type":"RemoteProtocolError"' in caplog.text
    assert "sensitive response detail" not in caplog.text


def test_rpc_retries_nested_http_429_without_replaying_different_payload(caplog):
    calls = []
    params = {"p_run_id": "safe-run", "p_update": {"event_id": "same-event"}}

    class RateLimitError(Exception):
        response = SimpleNamespace(status_code=429)
        code = "PGRST003"

    def rpc(name, given):
        calls.append((name, given.copy()))
        if len(calls) == 1:
            raise RateLimitError("secret key and contract text")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data={"ok": True}))

    repo = SupabaseLegalVectorRepository(SimpleNamespace(rpc=rpc), sleep=lambda _: None)
    assert repo._rpc("legal_rag_record_progress", params) == {"ok": True}
    assert calls == [("legal_rag_record_progress", params)] * 2
    assert '"http_status":429' in caplog.text
    assert '"retryable":true' in caplog.text
    assert '"rpc":"legal_rag_record_progress"' in caplog.text
    assert "secret key" not in caplog.text
    assert "contract text" not in caplog.text


def test_rpc_retries_sql_timeout_but_stops_on_integrity_error(caplog):
    calls = []

    class DatabaseError(Exception):
        def __init__(self, code):
            self.code = code
            super().__init__("secret document content")

    def rpc(name, params):
        calls.append(name)
        if len(calls) == 1:
            raise DatabaseError("57014")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data={"storage_version": "legal-rag-storage-v1"}))

    repo = SupabaseLegalVectorRepository(SimpleNamespace(rpc=rpc), sleep=lambda _: None)
    assert repo.preflight()["storage_version"] == "legal-rag-storage-v1"
    assert calls == ["legal_rag_storage_info"] * 2
    assert '"sqlstate":"57014"' in caplog.text
    assert '"category":"timeout"' in caplog.text
    assert "secret document content" not in caplog.text

    def reject(*_):
        raise DatabaseError("23503")

    repo = SupabaseLegalVectorRepository(SimpleNamespace(rpc=reject), sleep=lambda _: None)
    with pytest.raises(LegalVectorStoreError, match="DATABASE_REFERENCE_INVALID"):
        repo.preflight()
    assert '"retryable":false' in caplog.text


def test_run_item_states_reads_only_checkpoint_fields_in_pages():
    rows = [
        {"chunk_id": f"{index:064x}", "status": "embedded", "token_count": 12}
        for index in range(1001)
    ]
    ranges = []

    class Query:
        def select(self, columns):
            assert columns == "chunk_id,status,token_count"
            return self

        def eq(self, field, value):
            assert (field, value) == ("run_id", "a" * 64)
            return self

        def range(self, start, end):
            ranges.append((start, end))
            self.start, self.end = start, end
            return self

        def execute(self):
            return SimpleNamespace(data=rows[self.start:self.end + 1])

    repo = SupabaseLegalVectorRepository(SimpleNamespace(table=lambda name: Query()))

    states = repo.run_item_states("a" * 64)

    assert len(states) == 1001
    assert states[f"{1000:064x}"] == {"status": "embedded", "token_count": 12}
    assert ranges == [(0, 999), (1000, 1999)]


def test_run_item_state_read_failure_is_safe_and_fails_closed(caplog):
    class Query:
        def select(self, _):
            return self

        def eq(self, *_):
            return self

        def range(self, *_):
            return self

        def execute(self):
            raise RuntimeError("secret key and legal source text")

    repo = SupabaseLegalVectorRepository(SimpleNamespace(table=lambda _: Query()))

    with pytest.raises(LegalVectorStoreError, match="DATABASE_CHECKPOINT_READ_FAILED"):
        repo.run_item_states("a" * 64)

    assert "secret key" not in caplog.text
    assert "legal source text" not in caplog.text


def test_wrong_project_url_is_rejected_without_credentials_output():
    with pytest.raises(LegalIngestionError, match="DATABASE_DESTINATION_MISMATCH"):
        validate_destination("https://tyfjsqncqgkbqsqqhsyt.supabase.co", HOST)


def test_cache_namespace_requires_reembedding_for_new_generation(plan, tmp_path):
    from app.integrations.ai.gemini_embedding import SQLiteEmbeddingCache, apply_token_count
    from app.schemas.gemini_embedding import EmbeddingTokenCount

    request = plan.items[0].request
    request = apply_token_count(request, EmbeddingTokenCount(
        model_id=request.model_id, input_text_sha256=request.embedding_text_sha256, token_count=10,
    ), usable_input_tokens=7936)
    models = FakeModels(vectors=[[0.1]*768, [0.2]*768])
    cache = SQLiteEmbeddingCache(tmp_path / "synthetic.sqlite3")
    settings = GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True, min_request_interval_seconds=0)
    first = GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=models), cache=cache,
                                     cache_namespace="generation-one")
    second = GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=models), cache=cache,
                                      cache_namespace="generation-two")
    first.embed(request)
    first.embed(request)
    second.embed(request)
    assert len(models.embed_calls) == 2


def test_cli_default_does_not_construct_clients(plan, tmp_path, monkeypatch):
    from scripts import ingest_legal_embeddings as command

    monkeypatch.setattr(command, "prepare_ingestion_plan", lambda *a, **kw: plan)

    def forbidden(*_, **__):
        pytest.fail("offline CLI constructed external client")

    monkeypatch.setattr(command, "get_supabase_client", forbidden)
    monkeypatch.setattr(command, "GeminiEmbeddingProvider", forbidden)
    assert command.main(["--expected-host", HOST, "--output", str(tmp_path / "manifest.json")]) == 0


def test_cli_rejects_stale_saved_manifest_before_external_clients(plan, tmp_path, monkeypatch):
    from scripts import ingest_legal_embeddings as command

    monkeypatch.setattr(command, "prepare_ingestion_plan", lambda *a, **kw: plan)
    monkeypatch.setattr(command, "get_supabase_client", lambda: pytest.fail("unexpected database client"))
    saved = tmp_path / "stale.json"
    saved.write_text('{"manifest_sha256":"stale","manifest":{}}', encoding="utf-8")
    assert command.main([
        "--expected-host", HOST, "--manifest-path", str(saved),
        "--output", str(tmp_path / "report.json"),
    ]) == 2
    assert not (tmp_path / "report.json").exists()


def test_schema_declares_closed_browser_access_and_referential_constraints():
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[4] / "migrations/0004_legal_rag_storage.sql").read_text()
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FROM PUBLIC,anon,authenticated" in sql
    assert "SECURITY DEFINER" not in sql
    assert "vector(768)" in sql and "vector_cosine_ops" in sql
    assert "FOREIGN KEY (namespace_id, parent_context_id, document_id, source_sha256, scope_id)" in sql
    assert "AND c.retrieval_candidate_eligible" in sql
    assert "AS MATERIALIZED" in sql
    # Static contract assertion only; live role probes are in 0004_legal_rag_smoke.sql.


def test_approval_and_sampling_are_deterministic(tmp_path):
    _, _, approval = approved_corpus(tmp_path, body=(
        '### Điều 1. Sửa đổi Điều 2\n\n1. Sửa đổi như sau:\n\n“1. Không thu tiền.”\n'
    ))
    (tmp_path / "verification-approval-v1.json").write_text(approval.model_dump_json(), encoding="utf-8")
    first = prepare_ingestion_plan(tmp_path, settings=GeminiEmbeddingSettings(), expected_host=HOST)
    second = prepare_ingestion_plan(tmp_path, settings=GeminiEmbeddingSettings(), expected_host=HOST)
    assert first.manifest() == second.manifest()
    assert first.namespace.namespace_id == second.namespace.namespace_id
    assert any(i.chunk.amendment_roles for i in first.items)
    assert all(i.request.activation_decision.requires_amendment_context for i in first.items)
    (tmp_path / "source/test.md").write_text("changed source", encoding="utf-8")
    with pytest.raises(LegalIngestionError):
        prepare_ingestion_plan(tmp_path, settings=GeminiEmbeddingSettings(), expected_host=HOST)


def test_planner_accepts_100_chunk_canary_sample(tmp_path):
    _, _, approval = approved_corpus(tmp_path)
    (tmp_path / "verification-approval-v1.json").write_text(approval.model_dump_json(), encoding="utf-8")

    plan = prepare_ingestion_plan(
        tmp_path, settings=GeminiEmbeddingSettings(), expected_host=HOST, sample_size=100,
    )

    assert len(plan.items) == plan.corpus_counts["indexing_eligible"] == 1
