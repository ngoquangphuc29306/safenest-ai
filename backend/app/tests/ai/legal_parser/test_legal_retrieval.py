"""Offline query and candidate tests; no database or Gemini requests."""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.gemini_embedding import GeminiEmbeddingError, GeminiEmbeddingProvider
from app.repositories.legal_vectors import SupabaseLegalVectorRepository
from app.schemas.legal_ingestion import IngestionItem, VectorNamespace
from app.schemas.legal_retrieval import RetrievedCandidate
from app.services.legal_amendment_resolution import AmendmentResolver
from app.services.legal_corpus_activation import (
    evaluate_corpus_activation,
    load_approval,
    validate_evidence_candidate,
)
from app.services.legal_embedding_input import build_document_embedding_input
from app.services.legal_retrieval import (
    HybridRetrievalService,
    expand_candidate,
    fuse_candidates,
    validate_expanded_evidence,
    validate_reference_context,
)
from app.tests.ai.legal_parser.activation_fixtures import approved_corpus
from scripts.evaluate_legal_retrieval import evaluate


class FakeModels:
    def __init__(self, count=10, vector=None):
        self.count = count
        self.vector = vector if vector is not None else [0.1] * 768
        self.calls = []

    def count_tokens(self, **kwargs):
        self.calls.append(("count", kwargs))
        return SimpleNamespace(total_tokens=self.count)

    def embed_content(self, **kwargs):
        self.calls.append(("embed", kwargs))
        return SimpleNamespace(embeddings=[SimpleNamespace(values=self.vector)])


def test_query_embedding_counts_prefixed_input_and_checks_vector():
    models = FakeModels()
    settings = GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True,
                                       min_request_interval_seconds=0)
    result = GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=models)).embed_query(
        "  Điều 1 về tiền cọc  "
    )
    assert len(result) == 768
    assert models.calls[0][1]["contents"] == "task: search result | query: Điều 1 về tiền cọc"
    assert [name for name, _ in models.calls] == ["count", "embed"]


@pytest.mark.parametrize("count,vector,expected_calls", [
    (8000, [0.1] * 768, 1),
    (10, [0.0] * 768, 2),
    (10, [0.1] * 767, 2),
])
def test_query_embedding_fails_closed(count, vector, expected_calls):
    models = FakeModels(count, vector)
    settings = GeminiEmbeddingSettings(api_key="test-only", live_requests_enabled=True,
                                       min_request_interval_seconds=0)
    with pytest.raises(GeminiEmbeddingError):
        GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=models)).embed_query("Điều 1")
    assert len(models.calls) == expected_calls


def row(chunk_id, document_id="doc", scope_id="scope", source="a" * 64):
    return {
        "chunk_id": chunk_id, "document_id": document_id, "scope_id": scope_id,
        "payload": {
            "chunk": {"chunk_id": chunk_id, "document_id": document_id,
                      "source_sha256": source, "scope_id": scope_id,
                      "scope_category": "document", "amendment_roles": []},
            "request": {"activation_decision": {
                "chunk_id": chunk_id, "document_id": document_id,
                "source_sha256": source, "scope_id": scope_id,
                "retrieval_candidate_eligible": True,
            }},
        },
    }


def test_rrf_keeps_candidates_separate_and_deterministic():
    result = fuse_candidates("namespace", {
        "dense": [row("b"), row("a")],
        "lexical": [row("a"), row("b")],
        "exact": [row("a", document_id="doc")],
    })
    assert [item.chunk_id for item in result] == ["a", "b"]
    assert result[0].state == "retrieved_candidate"
    assert result[0].branch_ranks == {"dense": 2, "lexical": 1, "exact": 1}
    assert not hasattr(result[0], "reference_token")


def test_rrf_rejects_source_and_eligibility_mismatch():
    with pytest.raises(ValueError, match="source mismatch"):
        fuse_candidates("namespace", {"dense": [row("a")],
                                      "lexical": [row("a", scope_id="other")]})
    blocked = row("b")
    blocked["payload"]["request"]["activation_decision"]["retrieval_candidate_eligible"] = False
    with pytest.raises(ValueError, match="ineligible"):
        fuse_candidates("namespace", {"dense": [blocked]})


def test_service_uses_exact_dense_and_explicit_identifier_lookup():
    namespace = VectorNamespace(
        model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
        eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test",
        corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64,
        approval_sha256="c" * 64, usable_input_tokens=7936,
    )

    class Repository:
        def search(self, request):
            assert request.namespace == namespace
            assert request.approximate is False
            assert request.limit == 40
            return [row("a")]

        def lexical_search(self, selected, query, limit):
            assert (selected, query, limit) == (namespace, "Điều 1", 40)
            return []

        def exact_lookup(self, selected, document_number, article_number,
                         clause_number, point_label, limit):
            assert (selected, document_number, article_number, clause_number,
                    point_label, limit) == (namespace, None, "1", None, None, 40)
            return [row("a")]

    service = HybridRetrievalService(
        namespace,
        SimpleNamespace(settings=GeminiEmbeddingSettings(), embed_query=lambda _: [0.1] * 768),
        Repository(),
    )
    results = service.retrieve("Điều 1", article_number="1")
    assert results[0].branch_ranks == {"dense": 1, "exact": 1}
    with pytest.raises(ValueError, match="namespace mismatch"):
        HybridRetrievalService(
            namespace,
            SimpleNamespace(settings=GeminiEmbeddingSettings(model="other"),
                            embed_query=lambda _: [0.1] * 768),
            Repository(),
        )


def test_stored_context_expansion_checks_source_and_parent(tmp_path: Path):
    document, result, approval = approved_corpus(tmp_path)
    activation = evaluate_corpus_activation(document, result, approval=approval, corpus_root=tmp_path)
    chunk = result.retrieval_chunks[0]
    request = build_document_embedding_input(document, result, chunk.chunk_id, activation=activation)
    item = IngestionItem(chunk=chunk, request=request)
    namespace = VectorNamespace(
        model_id=request.model_id, model_revision=request.model_revision,
        input_policy_version=request.input_policy_version,
        eligibility_policy_version=request.activation_decision.policy_version,
        embedding_generation="test", corpus_snapshot_sha256="a" * 64,
        input_set_sha256="b" * 64,
        approval_sha256=request.activation_decision.approval_sha256,
        usable_input_tokens=GeminiEmbeddingSettings().usable_input_tokens,
    )
    namespace_id = namespace.namespace_id
    candidate = RetrievedCandidate(
        namespace_id=namespace_id, chunk_id=chunk.chunk_id, document_id=chunk.document_id,
        source_sha256=chunk.source_sha256, scope_id=chunk.scope_id,
        scope_category=chunk.scope_category, amendment_roles=chunk.amendment_roles,
        branch_ranks={"dense": 1}, rrf_score=1 / 61,
    )
    chunk_row = {
        "namespace_id": namespace_id, "chunk_id": chunk.chunk_id, "document_id": chunk.document_id,
        "source_sha256": chunk.source_sha256, "scope_id": chunk.scope_id,
        "parent_context_id": chunk.parent_context_id, "payload": item.model_dump(mode="json"),
    }
    document_row = {
        "namespace_id": namespace_id, "document_id": chunk.document_id,
        "source_sha256": chunk.source_sha256,
        "payload": {
            "document_id": chunk.document_id, "source_sha256": chunk.source_sha256,
            "canonical_sha256": document.canonical_text_sha256,
            "canonical_text": document.canonical_text,
            "node_index": {node.node_id: {"scope_id": node.scope_id} for node in document.nodes},
        },
    }
    parent_row = None
    if chunk.parent_context_id:
        parent = next(p for p in result.parent_contexts
                      if p.parent_context_id == chunk.parent_context_id)
        parent_row = {
            "namespace_id": namespace_id, "context_id": parent.parent_context_id,
            "document_id": chunk.document_id, "source_sha256": chunk.source_sha256,
            "scope_id": chunk.scope_id, "payload": parent.model_dump(mode="json"),
        }
    expanded = expand_candidate(namespace, candidate, chunk_row, document_row, parent_row)
    assert expanded.state == "context_expanded_candidate"
    assert "SOURCE_EVIDENCE_INVALID" not in expanded.blocked_reason_codes
    if not expanded.amendment_resolution and not chunk.amendment_roles:
        checked = validate_reference_context(expanded)
        assert checked is not None
        assert checked.expanded.candidate.namespace_id == namespace_id
        assert checked.expanded.context_sha256 == expanded.context_sha256
        corrupted = expanded.model_copy(update={"context_sha256": "0" * 64})
        assert validate_reference_context(corrupted) is None
        wrong_namespace = expanded.model_copy(update={"candidate": candidate.model_copy(
            update={"namespace_id": "wrong"})})
        assert validate_reference_context(wrong_namespace) is None
        missing_identity = expanded.model_copy(update={"candidate": candidate.model_copy(
            update={"chunk_id": ""})})
        assert validate_reference_context(missing_identity) is None
    if not expanded.blocked_reason_codes:
        assert validate_evidence_candidate(document, result, activation, chunk.chunk_id)
        assert not expanded.activation_decision.independent_citation_eligible
        assert validate_expanded_evidence(expanded) is None
        promoted = expanded.model_copy(update={
            "activation_decision": expanded.activation_decision.model_copy(
                update={"independent_citation_eligible": True}
            ),
        })
        assert validate_expanded_evidence(promoted) is None

    document_row["payload"]["canonical_text"] += "tampered"
    blocked = expand_candidate(namespace, candidate, chunk_row, document_row, parent_row)
    assert "SOURCE_EVIDENCE_INVALID" in blocked.blocked_reason_codes
    assert validate_expanded_evidence(blocked) is None
    assert validate_reference_context(blocked) is None
    if parent_row:
        assert "MISSING_REQUIRED_PARENT_CONTEXT" in expand_candidate(
            namespace, candidate, chunk_row, {**document_row, "payload": {**document_row["payload"],
            "canonical_text": document.canonical_text}}, None,
        ).blocked_reason_codes


def test_repository_calls_scoped_lexical_and_exact_rpcs():
    namespace = VectorNamespace(
        model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
        eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test",
        corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64,
        approval_sha256="c" * 64, usable_input_tokens=7936,
    )
    calls = []
    repository = SupabaseLegalVectorRepository(object())
    repository._rpc = lambda name, params: calls.append((name, params)) or []
    repository.lexical_search(namespace, "Điều 1")
    repository.exact_lookup(namespace, article_number="1")
    assert [name for name, _ in calls] == ["legal_rag_lexical_search", "legal_rag_exact_lookup"]
    assert all(params["p_namespace_id"] == namespace.namespace_id
               and params["p_namespace"] == namespace.model_dump(mode="json")
               for _, params in calls)
    assert calls[1][1]["p_article_number"] == "1"
    with pytest.raises(ValueError, match="invalid exact lookup"):
        repository.exact_lookup(namespace)


def test_repository_loads_amendment_targets_in_same_namespace():
    namespace = VectorNamespace(
        model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
        eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test",
        corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64,
        approval_sha256="c" * 64, usable_input_tokens=7936,
    )
    candidate = RetrievedCandidate(
        namespace_id=namespace.namespace_id, chunk_id="chunk", document_id="source",
        source_sha256="d" * 64, scope_id="main", scope_category="main",
        amendment_roles=[], branch_ranks={"dense": 1}, rrf_score=1 / 61,
    )
    chunk = {
        "parent_context_id": "parent",
        "payload": {"request": {"activation_decision": {
            "amendment_bundle_requirements": [{"amendment_document": "target-a"}],
            "amendment_resolution_records": [{"target_documents": ["target-b"]}],
        }}},
    }

    class FakeQuery:
        def __init__(self, table, calls):
            self.table, self.calls, self.filters = table, calls, {}

        def select(self, *_):
            return self

        def eq(self, key, value):
            self.filters[key] = value
            return self

        def in_(self, key, values):
            self.filters[key] = values
            return self

        def execute(self):
            self.calls.append((self.table, self.filters))
            return SimpleNamespace(data=[chunk] if self.table == "legal_rag_chunks" else [])

    calls = []
    client = SimpleNamespace(table=lambda name: FakeQuery(name, calls))
    SupabaseLegalVectorRepository(client).load_evidence(namespace, [candidate])
    assert calls == [
        ("legal_rag_chunks", {"namespace_id": namespace.namespace_id, "chunk_id": ["chunk"]}),
        ("legal_rag_documents", {"namespace_id": namespace.namespace_id,
                                 "document_id": ["source", "target-a", "target-b"]}),
        ("legal_rag_contexts", {"namespace_id": namespace.namespace_id,
                                "context_id": ["parent"]}),
    ]


def test_amendment_mapping_keeps_citation_blocked_and_checks_target_snapshot():
    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not (corpus / "verification-approval-v1.json").is_file() or not (corpus / "version-links.json").is_file():
        pytest.skip("requires legal corpus approval snapshots, excluded from clean MVP PR")
    approval = load_approval(corpus / "verification-approval-v1.json")
    links = json.loads((corpus / "version-links.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="version link approval mismatch"):
        AmendmentResolver(approval, {**links, "links": []})
    resolver = AmendmentResolver(approval, links)
    requirement = {
        "base_document": "27/2023/QH15", "base_articles": ["197"],
        "amendment_document": "43/2024/QH15", "amendment_article": "2",
        "effective_from": "2024-08-01",
    }
    source_record = next(d for d in approval.documents if d.document_number == "27/2023/QH15")
    source = {
        "document_id": source_record.document_id,
        "source_sha256": source_record.source_sha256,
        "canonical_sha256": source_record.canonical_sha256,
        "metadata": {"document_number": source_record.document_number},
        "scope_ids": ["source-scope"],
    }
    item = SimpleNamespace(
        request=SimpleNamespace(activation_decision=SimpleNamespace(
            amendment_bundle_requirements=[requirement], amendment_resolution_records=[],
            source_sha256=source_record.source_sha256, scope_id="source-scope")),
        chunk=SimpleNamespace(document_id=source_record.document_id,
                              source_sha256=source_record.source_sha256,
                              scope_id="source-scope", article_number="197"),
    )
    record = next(d for d in approval.documents if d.document_number == "43/2024/QH15")
    target = {
        "document_id": record.document_id, "source_sha256": record.source_sha256,
        "canonical_sha256": record.canonical_sha256,
        "metadata": {"document_number": record.document_number},
    }
    resolved = resolver.resolve(item, source, {record.document_number: target})
    assert resolved.status == "structurally_resolved"
    assert resolved.legally_applicable == "not_evaluated"
    assert resolved.source_bundle[0]["amendment_document"] == "43/2024/QH15"
    assert resolved.source_bundle[0]["effective_from"] == "2024-08-01"
    assert "AMENDMENT_CITATION_POLICY_UNRESOLVED" in resolved.blocked_reason_codes
    assert "APPLICABILITY_NOT_EVALUATED" not in resolved.blocked_reason_codes
    temporal = resolver.resolve(
        item, source, {record.document_number: target}, requires_temporal_applicability=True,
    )
    assert temporal.status == resolved.status
    assert temporal.source_bundle == resolved.source_bundle
    assert "APPLICABILITY_NOT_EVALUATED" in temporal.blocked_reason_codes
    assert "AMENDMENT_NOT_YET_EFFECTIVE" not in temporal.blocked_reason_codes
    partial = resolver.resolve(
        item, source, {record.document_number: {**target, "source_sha256": "bad"}},
    )
    assert partial.status == "partial"
    assert "AMENDMENT_TARGET_SNAPSHOT_MISMATCH" in partial.blocked_reason_codes
    wrong_source = resolver.resolve(item, {**source, "source_sha256": "bad"},
                                    {record.document_number: target})
    assert "AMENDMENT_SOURCE_SNAPSHOT_MISMATCH" in wrong_source.blocked_reason_codes
    wrong_scope = resolver.resolve(item, {**source, "scope_ids": ["other"]},
                                   {record.document_number: target})
    assert "AMENDMENT_SOURCE_SCOPE_MISMATCH" in wrong_scope.blocked_reason_codes
    changed_date = {**requirement, "effective_from": "2099-01-01"}
    item.request.activation_decision.amendment_bundle_requirements = [changed_date]
    date_metadata_mismatch = resolver.resolve(item, source, {record.document_number: target})
    assert date_metadata_mismatch.status == "structurally_resolved"
    assert date_metadata_mismatch.source_bundle[0]["effective_from"] == "2024-08-01"
    assert "AMENDMENT_EFFECTIVE_FROM_METADATA_MISMATCH" in date_metadata_mismatch.blocked_reason_codes
    assert "VERSION_LINK_MISSING" not in date_metadata_mismatch.blocked_reason_codes


def test_amendment_instruction_requires_source_node_and_approved_mapping():
    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not (corpus / "verification-approval-v1.json").is_file() or not (corpus / "version-links.json").is_file():
        pytest.skip("requires legal corpus approval snapshots, excluded from clean MVP PR")
    approval = load_approval(corpus / "verification-approval-v1.json")
    links = json.loads((corpus / "version-links.json").read_text(encoding="utf-8"))
    resolver = AmendmentResolver(approval, links)
    source_record = next(d for d in approval.documents if d.document_number == "43/2024/QH15")
    target_record = next(d for d in approval.documents if d.document_number == "27/2023/QH15")
    source = {
        "document_id": source_record.document_id,
        "source_sha256": source_record.source_sha256,
        "canonical_sha256": source_record.canonical_sha256,
        "metadata": {"document_number": source_record.document_number},
        "scope_ids": ["instruction-scope"],
        "canonical_text": "Sửa đổi Điều 197",
        "node_index": {"instruction": {"scope_id": "instruction-scope"}},
    }
    target = {
        "document_id": target_record.document_id,
        "source_sha256": target_record.source_sha256,
        "canonical_sha256": target_record.canonical_sha256,
        "metadata": {"document_number": target_record.document_number},
    }
    resolution_record = {
        "status": "RESOLVED_ARTICLE", "target_classification": "TARGET_IN_CORPUS",
        "instruction_node_id": "instruction", "source_instruction": "Sửa đổi Điều 197",
        "target_documents": ["27/2023/QH15"], "target_articles": ["197"],
        "mapping_sources": ["version-links.json#/links/0/article_map/0"],
    }
    item = SimpleNamespace(
        request=SimpleNamespace(activation_decision=SimpleNamespace(
            amendment_bundle_requirements=[], amendment_resolution_records=[resolution_record],
            source_sha256=source_record.source_sha256, scope_id="instruction-scope")),
        chunk=SimpleNamespace(document_id=source_record.document_id,
                              source_sha256=source_record.source_sha256,
                              scope_id="instruction-scope", article_number="2",
                              amendment_context_node_ids=[]),
    )
    resolved = resolver.resolve(item, source, {target_record.document_number: target})
    assert resolved.status == "structurally_resolved"
    assert resolved.source_bundle[0]["effective_from"] == ["2024-08-01"]
    assert "AMENDMENT_CITATION_POLICY_UNRESOLVED" in resolved.blocked_reason_codes
    missing_instruction = resolver.resolve(
        item, {**source, "node_index": {}}, {target_record.document_number: target},
    )
    assert "AMENDMENT_INSTRUCTION_MISSING" in missing_instruction.blocked_reason_codes
    wrong_mapping = dict(resolution_record, mapping_sources=["version-links.json#/links/1/article_map/0"])
    item.request.activation_decision.amendment_resolution_records = [wrong_mapping]
    assert "VERSION_LINK_MISSING" in resolver.resolve(
        item, source, {target_record.document_number: target},
    ).blocked_reason_codes


def test_amendment_mapping_pointer_uses_document_relevant_link_index():
    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not (corpus / "verification-approval-v1.json").is_file() or not (corpus / "version-links.json").is_file():
        pytest.skip("requires legal corpus approval snapshots, excluded from clean MVP PR")
    approval = load_approval(corpus / "verification-approval-v1.json")
    links = json.loads((corpus / "version-links.json").read_text(encoding="utf-8"))
    resolver = AmendmentResolver(approval, links)
    source_record = next(d for d in approval.documents if d.document_number == "69/2026/NĐ-CP")
    target_record = next(d for d in approval.documents if d.document_number == "106/2025/NĐ-CP")
    source = {
        "document_id": source_record.document_id, "source_sha256": source_record.source_sha256,
        "canonical_sha256": source_record.canonical_sha256,
        "metadata": {"document_number": source_record.document_number},
        "scope_ids": ["main"], "canonical_text": "Sửa đổi Điều 36",
        "node_index": {"instruction": {"scope_id": "main"}},
    }
    target = {
        "document_id": target_record.document_id, "source_sha256": target_record.source_sha256,
        "canonical_sha256": target_record.canonical_sha256,
        "metadata": {"document_number": target_record.document_number},
    }
    record = {
        "status": "RESOLVED_ARTICLE", "target_classification": "TARGET_IN_CORPUS",
        "instruction_node_id": "instruction", "source_instruction": "Sửa đổi Điều 36",
        "target_documents": [target_record.document_number], "target_articles": ["36"],
        "mapping_sources": ["version-links.json#/links/0/article_map/19"],
    }
    item = SimpleNamespace(
        request=SimpleNamespace(activation_decision=SimpleNamespace(
            amendment_bundle_requirements=[], amendment_resolution_records=[record],
            source_sha256=source_record.source_sha256, scope_id="main")),
        chunk=SimpleNamespace(document_id=source_record.document_id,
                              source_sha256=source_record.source_sha256, scope_id="main",
                              article_number="20", amendment_context_node_ids=[]),
    )
    resolved = resolver.resolve(item, source, {target_record.document_number: target})
    assert resolved.status == "structurally_resolved"
    assert "VERSION_LINK_MISSING" not in resolved.blocked_reason_codes
    assert "AMENDMENT_CITATION_POLICY_UNRESOLVED" in resolved.blocked_reason_codes


def test_approved_gold_metrics_gate_unsupported_evidence():
    gold = {
        "approval_status": "approved", "snapshot_sha256": "a" * 64,
        "queries": [{"id": "q1", "set": "held_out", "relevance": {"a": 3, "b": 1},
                     "required_evidence": ["a"], "parents": {"a": ["parent"]},
                     "amendments": {"a": "not_applicable"}, "blockers": {"a": []}}],
    }
    run = {
        "snapshot_sha256": "a" * 64,
        "branches": {"dense": {"q1": ["b", "a"]},
                     "lexical": {"q1": ["a"]}, "hybrid": {"q1": ["a", "b"]}},
        "evidence": {"q1": [{"chunk_id": "a", "state": "validated_evidence",
                             "parent_ids": ["parent"], "amendment_status": "not_applicable",
                             "blocked_reason_codes": []}]},
    }
    result = evaluate(gold, run)
    assert result["retrieval"]["held_out"]["hybrid"]["mrr_at_10"] == 1
    assert result["evidence_completeness"] == 1
    assert result["unsupported_evidence_rate"] == 0
    assert result["safety_gate"] and result["quality_gate"]
    run["evidence"]["q1"].append({"chunk_id": "unknown", "state": "validated_evidence"})
    assert not evaluate(gold, run)["safety_gate"]
    with pytest.raises(ValueError, match="approved"):
        evaluate({**gold, "approval_status": "draft"}, run)
    no_basis = {"id": "q2", "set": "tuning", "category": "no_basis", "relevance": {},
                "required_evidence": [], "blockers": {}}
    gold["queries"].append(no_basis)
    for branch in run["branches"].values():
        branch["q2"] = []
    run["evidence"]["q2"] = []
    assert evaluate(gold, run)["retrieval_query_count"]["held_out"] == 1


def test_gold_metrics_use_graded_relevance_and_require_present_evidence_rows():
    gold = {
        "approval_status": "approved", "snapshot_sha256": "a" * 64,
        "queries": [{
            "id": "q", "set": "held_out", "category": "condition",
            "relevance": {"primary": 3, "support": 2, "decoy": 0},
            "required_evidence": [], "parents": {"primary": []},
            "blockers": {"primary": []},
        }],
    }
    run = {
        "snapshot_sha256": "a" * 64,
        "branches": {
            "dense": {"q": ["decoy", "primary"]},
            "lexical": {"q": ["support"]},
            "hybrid": {"q": ["primary", "support", "decoy"]},
        },
        "evidence": {"q": []},
    }
    result = evaluate(gold, run)
    assert result["evidence_completeness"] is None
    dense = result["retrieval"]["held_out"]["dense"]
    assert dense["recall_at_5"] == dense["recall_at_10"] == dense["recall_at_20"] == 0.5
    assert dense["mrr_at_10"] == 0.5
    assert dense["ndcg_at_10"] == pytest.approx((7 / math.log2(3)) / (7 + 3 / math.log2(3)))
    assert result["retrieval"]["held_out"]["hybrid"]["ndcg_at_10"] == 1
    assert result["parent_expansion_accuracy"] == 0
    assert result["citation_blocker_accuracy"] == 0
    assert not result["safety_gate"]
    run["evidence"]["q"] = [{"chunk_id": "primary", "state": "context_expanded_candidate",
                             "parent_ids": [], "blocked_reason_codes": []}]
    repaired = evaluate(gold, run)
    assert repaired["parent_expansion_accuracy"] == repaired["citation_blocker_accuracy"] == 1
    assert not repaired["safety_gate"]
    gold["queries"][0]["relevance"]["primary"] = True
    with pytest.raises(ValueError, match="grades 0-3"):
        evaluate(gold, run)
