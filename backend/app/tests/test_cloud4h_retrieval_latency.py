"""Cloud-4H P1: per-review document cache in the Legal RAG repository and retrieval timing telemetry (offline, fake client)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.integrations.ai import telemetry
from app.integrations.ai.legal_rag_boundary import RetrievalBroker, RetrievalPolicy
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from app.schemas.legal_retrieval import RetrievedCandidate
from app.tests.ai.legal_rag_world import FakeRepository, World

NS = "n" * 8


class Query:
    def __init__(self, client, table):
        self.client, self.table, self.filters = client, table, {}

    def select(self, _columns):
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def in_(self, column, values):
        self.filters[column] = list(values)
        return self

    def execute(self):
        self.client.calls.append((self.table, tuple(self.filters.get("document_id", self.filters.get("chunk_id", ())))))
        if self.client.fail and self.table == "legal_rag_documents":
            raise RuntimeError("network down")
        rows = self.client.rows[self.table]
        key = "document_id" if self.table == "legal_rag_documents" else "chunk_id" if self.table == "legal_rag_chunks" else "context_id"
        wanted = set(self.filters.get(key, []))
        return type("R", (), {"data": [r for r in rows if r[key] in wanted]})()


class Client:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail
        doc = {"namespace_id": NS, "document_id": "91/2015/QH13", "source_sha256": "a" * 64, "payload": {"canonical_text": "x" * 1000}}
        other = {**doc, "document_id": "29/2023/QH15"}
        self.rows = {
            "legal_rag_chunks": [{"namespace_id": NS, "chunk_id": f"c{n}", "document_id": d, "source_sha256": "a" * 64,
                                  "scope_id": "main", "parent_context_id": None, "payload": {}}
                                 for n, d in enumerate(["91/2015/QH13", "91/2015/QH13", "29/2023/QH15"])],
            "legal_rag_documents": [doc, other], "legal_rag_contexts": []}

    def table(self, name):
        return Query(self, name)


def candidate(chunk_id, document_id):
    return RetrievedCandidate(namespace_id=NS, chunk_id=chunk_id, document_id=document_id, source_sha256="a" * 64, scope_id="main",
                              scope_category="document", amendment_roles=[], branch_ranks={}, rrf_score=1.0)


class Namespace:
    namespace_id = NS


def test_a_document_is_downloaded_once_per_review_and_the_result_is_identical():
    client = Client()
    repo = SupabaseLegalVectorRepository(client)
    first = repo.load_evidence(Namespace, [candidate("c0", "91/2015/QH13")])
    second = repo.load_evidence(Namespace, [candidate("c1", "91/2015/QH13"), candidate("c2", "29/2023/QH15")])
    third = repo.load_evidence(Namespace, [candidate("c0", "91/2015/QH13")])
    document_reads = [ids for table, ids in client.calls if table == "legal_rag_documents"]
    assert document_reads == [("91/2015/QH13",), ("29/2023/QH15",)]            # the cached BLDS row is not fetched again
    assert first["documents"] == third["documents"] and len(second["documents"]) == 2
    assert {r["document_id"] for r in second["documents"]} == {"91/2015/QH13", "29/2023/QH15"}


def test_a_new_repository_starts_with_an_empty_cache():
    client = Client()
    SupabaseLegalVectorRepository(client).load_evidence(Namespace, [candidate("c0", "91/2015/QH13")])
    SupabaseLegalVectorRepository(client).load_evidence(Namespace, [candidate("c0", "91/2015/QH13")])
    assert [t for t, _ in client.calls].count("legal_rag_documents") == 2


def test_a_failed_document_read_is_not_cached_and_still_fails_closed():
    client = Client(fail=True)
    repo = SupabaseLegalVectorRepository(client)
    with pytest.raises(LegalVectorStoreError):
        repo.load_evidence(Namespace, [candidate("c0", "91/2015/QH13")])
    client.fail = False
    assert repo.load_evidence(Namespace, [candidate("c0", "91/2015/QH13")])["documents"]


def test_every_broker_read_records_operation_outcome_and_time(tmp_path, monkeypatch):
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path / "t"))
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)
    world = World(tmp_path / "corpus")
    broker = RetrievalBroker(FakeRepository(world, dense=[]), RetrievalPolicy.for_mvp_review(world.namespace))
    ns = world.namespace.model_dump(mode="json")
    with telemetry.review_tag("r-4h"):
        assert "ok" in broker.handle({"op": "lexical_search", "namespace": ns, "query": "đặt cọc", "limit": 40})
        assert "error" in broker.handle({"op": "exact_lookup", "namespace": ns, "document_number": None, "article_number": None,
                                         "clause_number": None, "point_label": None, "limit": 40})
    rows = [json.loads(line) for file in Path(tmp_path / "t").glob("*.jsonl") for line in file.read_text(encoding="utf-8").splitlines()]
    reads = [r for r in rows if r["event"] == "broker_read"]
    assert [(r["operation"], r["outcome"], r["review_id"]) for r in reads] == [("lexical_search", "success", "r-4h")]
    assert isinstance(reads[0]["elapsed_ms"], int)                         # the refused request never reached the database
