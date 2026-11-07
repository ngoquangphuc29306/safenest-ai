"""Parent-owned Legal RAG retrieval boundary; fake repository only, no database, no credentials, no network."""

import json
import logging
import pickle
from uuid import uuid4

import pytest

from app.integrations.ai.legal_rag_boundary import (
    BrokeredLegalRetrievalRepository,
    RetrievalBroker,
    RetrievalPolicy,
    RetrievalRefused,
    retrieval_metadata,
)
from app.integrations.ai.provenance import ProvenanceError, tracing
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.legal_ingestion import VectorNamespace, VectorSearchRequest
from app.services.legal_retrieval import POOL_SIZE, HybridRetrievalService
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, World

SECRET = "sb_secret_SYNTHETIC_SERVICE_ROLE_KEY_VALUE"
CONTRACT_TEXT = "SYNTHETIC-CONTRACT-TEXT-dat-coc-khong-hoan-lai"


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def repo(world):
    return FakeRepository(world, dense=list(world.items)[:3])


def broker_for(world, repo, *, queries=3, **kw):
    return RetrievalBroker(repo, RetrievalPolicy.for_queries(world.namespace, queries), **kw)


def client_for(broker):
    return BrokeredLegalRetrievalRepository(broker.handle)


def other_namespace(world):
    return VectorNamespace(**{**world.namespace.model_dump(), "embedding_generation": "other-generation"})


# --- credentials and trust boundary -------------------------------------------------------------
def test_child_side_repository_holds_no_database_client_or_credential():
    sent = []
    client = BrokeredLegalRetrievalRepository(lambda request: sent.append(request) or {"ok": []})
    assert not hasattr(client, "client") and not hasattr(client, "table")
    assert SECRET.encode() not in pickle.dumps(BrokeredLegalRetrievalRepository(None))
    assert BrokeredLegalRetrievalRepository.__slots__ == ("_transport",) and not hasattr(client, "__dict__")


def test_isolated_child_environment_never_inherits_database_credentials(monkeypatch, tmp_path):
    from app.workers.ai_child_entrypoint import child_environment

    for name in ("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_URL", "SUPABASE_ANON_KEY"):
        monkeypatch.setenv(name, SECRET)
    assert not any(SECRET in value for value in child_environment(tmp_path).values())


def test_missing_repository_or_transport_fails_closed(world):
    with pytest.raises(RetrievalRefused) as caught:
        RetrievalBroker(None, RetrievalPolicy.for_queries(world.namespace, 1))
    assert caught.value.code == "RETRIEVAL_UNAVAILABLE"
    with pytest.raises(LegalVectorStoreError) as unavailable:
        BrokeredLegalRetrievalRepository(None).lexical_search(world.namespace, "q", 5)
    assert unavailable.value.code == "RETRIEVAL_UNAVAILABLE"


def test_database_permission_failure_surfaces_only_a_safe_code(world, repo):
    repo.search_error = LegalVectorStoreError("DATABASE_PERMISSION_DENIED")
    client = client_for(broker_for(world, repo))
    with pytest.raises(LegalVectorStoreError) as caught:
        client.search(VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=POOL_SIZE))
    assert caught.value.code == "DATABASE_PERMISSION_DENIED"


# --- allowlist, namespace, limits ---------------------------------------------------------------
@pytest.mark.parametrize("request_body", [
    {"op": "rpc", "name": "legal_rag_stage_batch"},
    {"op": "legal_rag_finish_run"},
    {"op": "table", "name": "legal_rag_chunks"},
    {"op": "stage"},
    {"op": "begin"},
    {},
    {"op": None},
    "search",
    ["search"],
])
def test_operations_outside_the_allowlist_are_refused_and_never_reach_the_repository(world, repo, request_body):
    response = broker_for(world, repo).handle(request_body)
    assert set(response) == {"error"} and response["error"] in {"RETRIEVAL_OP_NOT_ALLOWED", "RETRIEVAL_REQUEST_INVALID"}
    assert repo.calls == []


def test_write_style_methods_do_not_exist_on_the_child_side_repository():
    for name in ("stage", "begin", "complete", "finish", "progress", "preflight", "run_item_states", "_rpc", "client"):
        assert not hasattr(BrokeredLegalRetrievalRepository, name)


def test_unknown_keys_including_a_child_supplied_credential_or_metadata_are_rejected(world, repo):
    broker = broker_for(world, repo)
    body = {"op": "lexical_search", "namespace": world.namespace.model_dump(mode="json"), "query": "q", "limit": 5}
    for extra in ({"service_role_key": SECRET}, {"metadata": {"stage": "backend_validation"}}, {"rpc": "x"}):
        assert broker.handle({**body, **extra}) == {"error": "RETRIEVAL_REQUEST_INVALID"}
    assert repo.calls == []


def test_only_the_approved_namespace_is_served(world, repo):
    foreign = other_namespace(world)
    client = client_for(broker_for(world, repo))
    with pytest.raises(LegalVectorStoreError) as caught:
        client.lexical_search(foreign, "q", 5)
    assert caught.value.code == "RETRIEVAL_NAMESPACE_DENIED"
    with pytest.raises(LegalVectorStoreError):
        client.search(VectorSearchRequest(namespace=foreign, vector=[0.5] * 768, limit=5))
    assert repo.calls == []
    assert client.lexical_search(world.namespace, "q", 5) is not None  # approved namespace still served


def test_evidence_candidates_from_another_namespace_are_denied(world, repo):
    broker = broker_for(world, repo)
    candidates = HybridRetrievalService(world.namespace, FakeProvider(), repo).retrieve("q")
    repo.calls.clear()
    body = {"op": "load_evidence", "namespace": world.namespace.model_dump(mode="json"),
            "candidates": [{**c.model_dump(mode="json"), "namespace_id": "f" * 64} for c in candidates]}
    assert broker.handle(body) == {"error": "RETRIEVAL_NAMESPACE_DENIED"}
    assert repo.calls == []


@pytest.mark.parametrize("limit", [0, POOL_SIZE + 1, 100, -1])
def test_pool_size_is_capped_for_every_branch(world, repo, limit):
    broker = broker_for(world, repo)
    ns = world.namespace.model_dump(mode="json")
    assert broker.handle({"op": "lexical_search", "namespace": ns, "query": "q", "limit": limit})["error"] == "RETRIEVAL_LIMIT_EXCEEDED"
    assert broker.handle({"op": "exact_lookup", "namespace": ns, "document_number": "1", "article_number": None,
                          "clause_number": None, "point_label": None, "limit": limit})["error"] == "RETRIEVAL_LIMIT_EXCEEDED"
    search = VectorSearchRequest.model_construct(namespace=world.namespace, vector=[0.5] * 768, limit=limit,
                                                 document_id=None, scope_category=None, approximate=False)
    assert broker.handle({"op": "search", "request": search.model_dump(mode="json")})["error"] in {
        "RETRIEVAL_LIMIT_EXCEEDED", "RETRIEVAL_REQUEST_INVALID"}
    assert repo.calls == []


def test_approximate_index_search_and_oversized_evidence_batches_are_refused(world, repo):
    broker = broker_for(world, repo)
    approx = VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=5, approximate=True)
    assert broker.handle({"op": "search", "request": approx.model_dump(mode="json")}) == {"error": "RETRIEVAL_REQUEST_INVALID"}
    candidates = HybridRetrievalService(world.namespace, FakeProvider(), repo).retrieve("q")
    repo.calls.clear()
    row = candidates[0].model_dump(mode="json")
    body = {"op": "load_evidence", "namespace": world.namespace.model_dump(mode="json"), "candidates": [row] * 121}
    assert broker.handle(body)["error"] == "RETRIEVAL_LIMIT_EXCEEDED"
    assert repo.calls == []


def test_exact_lookup_requires_a_selector_and_bounded_text(world, repo):
    broker = broker_for(world, repo)
    ns = world.namespace.model_dump(mode="json")
    base = {"op": "exact_lookup", "namespace": ns, "document_number": None, "article_number": None,
            "clause_number": None, "point_label": None, "limit": 5}
    assert broker.handle(base) == {"error": "RETRIEVAL_REQUEST_INVALID"}
    assert broker.handle({**base, "article_number": "x" * 500}) == {"error": "RETRIEVAL_REQUEST_INVALID"}
    assert broker.handle({**base, "query": "long query"}) == {"error": "RETRIEVAL_REQUEST_INVALID"}


def test_empty_or_oversized_lexical_query_is_refused(world, repo):
    broker = broker_for(world, repo)
    ns = world.namespace.model_dump(mode="json")
    for query in ("", "   ", "x" * 5000, None, 7):
        assert broker.handle({"op": "lexical_search", "namespace": ns, "query": query, "limit": 5})["error"] == "RETRIEVAL_REQUEST_INVALID"
    assert repo.calls == []


# --- budget ----------------------------------------------------------------------------------
def test_query_budget_is_enforced_per_branch_and_exhaustion_does_not_call_the_database(world, repo):
    client = client_for(broker_for(world, repo, queries=2))
    for _ in range(2):
        client.lexical_search(world.namespace, "q", 5)
    with pytest.raises(LegalVectorStoreError) as caught:
        client.lexical_search(world.namespace, "q", 5)
    assert caught.value.code == "RETRIEVAL_BUDGET_EXCEEDED"
    assert repo.count("lexical_search") == 2
    client.search(VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=5))  # other branch has its own budget


def test_failed_database_calls_still_consume_budget(world, repo):
    repo.lexical_error = LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")
    client = client_for(broker_for(world, repo, queries=1))
    with pytest.raises(LegalVectorStoreError):
        client.lexical_search(world.namespace, "q", 5)
    with pytest.raises(LegalVectorStoreError) as caught:
        client.lexical_search(world.namespace, "q", 5)
    assert caught.value.code == "RETRIEVAL_BUDGET_EXCEEDED"
    assert repo.count("lexical_search") == 1


def test_policy_rejects_unbounded_or_invalid_settings(world):
    for bad in (0, -1, 10_000):
        with pytest.raises(ValueError):
            RetrievalPolicy.for_queries(world.namespace, bad)
    with pytest.raises(ValueError):
        RetrievalPolicy(world.namespace, max_search=1, max_lexical=1, max_exact=1, max_evidence=1, max_pool=POOL_SIZE + 1)


# --- response validation ------------------------------------------------------------------------
def test_response_with_more_rows_than_requested_is_rejected(world, repo):
    big = FakeRepository(world, dense=list(world.items))
    assert len(world.items) >= 2
    broker = RetrievalBroker(big, RetrievalPolicy.for_queries(world.namespace, 2))
    request = VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=1)
    assert broker.handle({"op": "search", "request": request.model_dump(mode="json")}) == {"error": "RETRIEVAL_RESPONSE_INVALID"}


def test_rows_from_a_foreign_namespace_never_reach_the_child(world, repo):
    class Foreign(FakeRepository):
        def lexical_search(self, namespace, query, limit):
            return [{**row, "namespace_id": "f" * 64} for row in super().lexical_search(namespace, query, limit)]

    foreign = Foreign(world, dense=[])
    ns = world.namespace.model_dump(mode="json")
    response = broker_for(world, foreign).handle({"op": "lexical_search", "namespace": ns, "query": "đặt", "limit": 5})
    assert response == {"error": "RETRIEVAL_NAMESPACE_DENIED"} or response == {"ok": []}
    monkey_rows = Foreign(world, dense=[])
    monkey_rows.lexical_search = lambda namespace, query, limit: [{"namespace_id": "f" * 64, "chunk_id": "c"}]
    denied = broker_for(world, monkey_rows).handle({"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5})
    assert denied == {"error": "RETRIEVAL_NAMESPACE_DENIED"}


def test_non_json_or_nan_responses_are_rejected(world, repo):
    repo.lexical_search = lambda namespace, query, limit: [{"score": float("nan")}]
    ns = world.namespace.model_dump(mode="json")
    assert broker_for(world, repo).handle({"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5}) == {
        "error": "RETRIEVAL_RESPONSE_INVALID"}
    repo.lexical_search = lambda namespace, query, limit: [{"payload": object()}]
    assert broker_for(world, repo).handle({"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5}) == {
        "error": "RETRIEVAL_RESPONSE_INVALID"}


# --- deadline, cancellation, fencing ------------------------------------------------------------
def test_expired_deadline_or_lost_lease_stops_retrieval_before_any_database_call(world, repo):
    def expired():
        raise TimeoutError("deadline")

    def fenced():
        raise PermissionError("lease lost")

    ns = world.namespace.model_dump(mode="json")
    body = {"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5}
    assert broker_for(world, repo, guard=expired).handle(body) == {"error": "RETRIEVAL_DEADLINE"}
    assert broker_for(world, repo, guard=fenced).handle(body) == {"error": "RETRIEVAL_FENCED"}
    assert repo.calls == []


def test_a_result_arriving_after_the_deadline_is_discarded(world, repo):
    state = {"calls": 0}

    def guard():
        state["calls"] += 1
        if state["calls"] > 1:
            raise TimeoutError("deadline passed during the database call")

    ns = world.namespace.model_dump(mode="json")
    response = broker_for(world, repo, guard=guard).handle({"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5})
    assert response == {"error": "RETRIEVAL_DEADLINE"} and repo.count("lexical_search") == 1


# --- no secret/contract leakage -----------------------------------------------------------------
def test_errors_and_logs_never_contain_contract_text_or_secrets(world, repo, caplog):
    repo.lexical_search = lambda namespace, query, limit: (_ for _ in ()).throw(
        RuntimeError(f"boom {query} {SECRET} https://example.invalid/?key={SECRET}"))
    client = client_for(broker_for(world, repo))
    with caplog.at_level(logging.DEBUG), pytest.raises(LegalVectorStoreError) as caught:
        client.lexical_search(world.namespace, CONTRACT_TEXT, 5)
    assert caught.value.code == "RETRIEVAL_FAILED"
    haystack = caplog.text + repr(caught.value) + str(caught.value) + (repr(caught.value.__cause__) or "")
    assert SECRET not in haystack and CONTRACT_TEXT not in haystack and caught.value.__cause__ is None


def test_wire_messages_are_plain_json_and_carry_no_secret(world, repo):
    wire = []
    broker = broker_for(world, repo)

    def transport(request):
        wire.append(json.dumps(request, allow_nan=False))
        return broker.handle(json.loads(wire[-1]))

    client = BrokeredLegalRetrievalRepository(transport)
    client.lexical_search(world.namespace, "q", 5)
    client.search(VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=5))
    assert len(wire) == 2 and not any(SECRET in message for message in wire)


# --- AI pipeline compatibility ------------------------------------------------------------------
def test_hybrid_retrieval_through_the_boundary_equals_direct_retrieval(world):
    direct_repo = FakeRepository(world, dense=list(world.items)[:3])
    brokered_repo = FakeRepository(world, dense=list(world.items)[:3])
    client = client_for(broker_for(world, brokered_repo))
    direct = HybridRetrievalService(world.namespace, FakeProvider(), direct_repo).retrieve("đặt cọc")
    through = HybridRetrievalService(world.namespace, FakeProvider(), client).retrieve("đặt cọc")
    assert [c.model_dump() for c in through] == [c.model_dump() for c in direct] and through
    expanded_direct = HybridRetrievalService(world.namespace, FakeProvider(), direct_repo).expand(direct)
    expanded_through = HybridRetrievalService(world.namespace, FakeProvider(), client).expand(through)
    assert [e.model_dump() for e in expanded_through] == [e.model_dump() for e in expanded_direct] and expanded_through
    assert [call[0] for call in brokered_repo.calls] == [call[0] for call in direct_repo.calls]


def test_ai_core_dense_pool_limit_and_exact_mode_pass_the_boundary_unchanged(world):
    repo = FakeRepository(world, dense=list(world.items)[:3])
    client = client_for(broker_for(world, repo))
    HybridRetrievalService(world.namespace, FakeProvider(), client).retrieve("q")
    assert ("search", POOL_SIZE, False) in repo.calls


# --- provenance, ACK and fencing ----------------------------------------------------------------
def test_retrieval_metadata_is_gemini_index_identity_without_invented_revision(world):
    metadata = retrieval_metadata(world.namespace, "synthetic-corpus-v1")
    assert (metadata.stage, metadata.provider) == ("retrieval", "gemini")
    assert metadata.embedding_model == world.namespace.model_id and metadata.dimension == 768
    assert metadata.embedding_namespace_id == world.namespace.namespace_id
    assert metadata.input_policy_version == world.namespace.input_policy_version
    assert metadata.embedding_revision is None and metadata.segmenter_id is None and metadata.requested_revision is None


def test_each_database_read_is_acknowledged_before_it_happens(world, repo):
    events, order = [], []

    def sink(event):
        events.append(event)
        order.append(event.kind)

    metadata = retrieval_metadata(world.namespace, "synthetic-corpus-v1")
    original = repo.lexical_search
    repo.lexical_search = lambda *a: order.append("database") or original(*a)
    client = client_for(broker_for(world, repo, metadata=metadata))
    with tracing(sink):
        client.lexical_search(world.namespace, CONTRACT_TEXT, 5)
    assert order == ["start", "database", "finish"]
    assert events[0].metadata.embedding_namespace_id == world.namespace.namespace_id
    assert events[1].revision_status in {"not_reported", "not_applicable"} and events[1].reported_revision is None
    assert CONTRACT_TEXT not in json.dumps([e.model_dump(mode="json") for e in events])


def test_a_rejected_acknowledgement_prevents_the_database_read(world, repo):
    def sink(event):
        raise ProvenanceError("ACK unavailable")

    client = client_for(broker_for(world, repo, metadata=retrieval_metadata(world.namespace, "synthetic-corpus-v1")))
    with tracing(sink), pytest.raises(LegalVectorStoreError) as caught:
        client.lexical_search(world.namespace, "q", 5)
    assert caught.value.code == "RETRIEVAL_PROVENANCE_REJECTED" and repo.calls == []


def test_broker_metadata_must_describe_the_approved_namespace(world, repo):
    wrong = retrieval_metadata(other_namespace(world), "synthetic-corpus-v1")
    with pytest.raises(RetrievalRefused):
        broker_for(world, repo, metadata=wrong)
    with pytest.raises(RetrievalRefused):
        broker_for(world, repo, metadata=retrieval_metadata(world.namespace, "c").model_copy(update={"stage": "embedding"}))


def test_child_cannot_choose_provenance_identity_or_a_call_id(world, repo):
    broker = broker_for(world, repo, metadata=retrieval_metadata(world.namespace, "c"))
    body = {"op": "lexical_search", "namespace": world.namespace.model_dump(mode="json"), "query": "q", "limit": 5,
            "call_id": str(uuid4()), "operation_id": str(uuid4())}
    assert broker.handle(body) == {"error": "RETRIEVAL_REQUEST_INVALID"}
    assert repo.calls == []


# --- Phase III-D contract repairs: namespace evidence and aggregate budget ------------------------
def _bound_row(world, **override):
    row = world.row(next(iter(world.items)))
    payload = row["payload"]
    payload["request"].update(override)
    return row


def test_rpc_rows_without_namespace_id_are_bound_by_stored_payload_identity(world, repo):
    """legal_rag_search/lexical/exact return no namespace_id column: the stored payload must prove the namespace."""
    ns = world.namespace.model_dump(mode="json")
    body = {"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5}
    for field, value in (("model_id", "other-model"), ("input_policy_version", "other-policy"),
                         ("output_dimensionality", 512)):
        repo.lexical_search = lambda namespace, query, limit, f=field, v=value: [_bound_row(world, **{f: v})]
        assert broker_for(world, repo).handle(body) == {"error": "RETRIEVAL_NAMESPACE_DENIED"}, field
    decision = world.row(next(iter(world.items)))
    decision["payload"]["request"]["activation_decision"]["approval_sha256"] = "9" * 64
    repo.lexical_search = lambda namespace, query, limit: [decision]
    assert broker_for(world, repo).handle(body) == {"error": "RETRIEVAL_NAMESPACE_DENIED"}
    repo.lexical_search = lambda namespace, query, limit: [_bound_row(world)]
    assert "ok" in broker_for(world, repo).handle(body)


def test_rpc_rows_missing_the_payload_proof_are_rejected_not_trusted(world, repo):
    ns = world.namespace.model_dump(mode="json")
    body = {"op": "exact_lookup", "namespace": ns, "document_number": "1", "article_number": None,
            "clause_number": None, "point_label": None, "limit": 5}
    for row in ({"chunk_id": "c"}, {"chunk_id": "c", "payload": {}}, {"chunk_id": "c", "payload": {"request": "x"}}):
        repo.exact_lookup = lambda *a, row=row: [row]
        assert broker_for(world, repo).handle(body) == {"error": "RETRIEVAL_RESPONSE_INVALID"}


def test_aggregate_retrieval_budget_is_enforced_across_branches(world, repo):
    policy = RetrievalPolicy(world.namespace, max_search=5, max_lexical=5, max_exact=5, max_evidence=5, max_total=3)
    client = client_for(RetrievalBroker(repo, policy))
    client.lexical_search(world.namespace, "q", 5)
    client.lexical_search(world.namespace, "q", 5)
    client.search(VectorSearchRequest(namespace=world.namespace, vector=[0.5] * 768, limit=5))
    with pytest.raises(LegalVectorStoreError) as caught:
        client.lexical_search(world.namespace, "q", 5)
    assert caught.value.code == "RETRIEVAL_BUDGET_EXCEEDED" and len(repo.calls) == 3


def test_policy_total_cannot_exceed_the_sum_of_branch_budgets_or_be_non_positive(world):
    for bad in (0, -1, 1000):
        with pytest.raises(ValueError):
            RetrievalPolicy(world.namespace, max_search=1, max_lexical=1, max_exact=1, max_evidence=1, max_total=bad)


def test_mvp_review_budget_matches_the_ai_flow_and_covers_rewrites(world):
    from app.services.contract_legal_retrieval import MAX_QUERIES_TOTAL
    from app.services.mvp_contract_review import MAX_RETRIEVAL_REWRITES_PER_QUERY

    policy = RetrievalPolicy.for_mvp_review(world.namespace)
    attempts = MAX_QUERIES_TOTAL * (1 + MAX_RETRIEVAL_REWRITES_PER_QUERY)  # every query once plus its single rewrite
    # H3 owner trial: 100 per kind / 300 total, which must still cover one full pass (every query plus its rewrite).
    assert policy.max_search == policy.max_lexical == policy.max_evidence == 100 >= attempts
    assert policy.max_total == 300 >= 3 * attempts and policy.max_pool == POOL_SIZE


def test_a_closed_broker_serves_nothing_and_never_reaches_the_repository(world, repo):
    broker = broker_for(world, repo)
    broker.close()
    ns = world.namespace.model_dump(mode="json")
    assert broker.handle({"op": "lexical_search", "namespace": ns, "query": "q", "limit": 5}) == {
        "error": "RETRIEVAL_UNAVAILABLE"}
    assert repo.calls == []
