"""Internal candidate retrieval and deterministic rank fusion.

Evidence assembly is deliberately unavailable until the live storage schema is verified.
"""

from __future__ import annotations

import hashlib
from typing import Protocol

from pydantic import ValidationError

from app.core.config import GeminiEmbeddingSettings
from app.schemas.gemini_embedding import GenerationContextFragment
from app.schemas.legal_activation import ChunkActivationDecision, payload_hash
from app.schemas.legal_chunker import ParentContext
from app.schemas.legal_ingestion import (
    IngestionItem,
    VectorNamespace,
    VectorSearchRequest,
    validate_stored_source,
)
from app.schemas.legal_retrieval import (
    ContextExpandedCandidate,
    RetrievedCandidate,
    SourceCheckedReferenceContext,
    ValidatedEvidence,
)
from app.services.legal_amendment_resolution import AmendmentResolver

POOL_SIZE = 40
RRF_K = 60


class QueryEmbeddingProvider(Protocol):
    settings: GeminiEmbeddingSettings

    def embed_query(self, query: str) -> list[float]: ...


class LegalRetrievalRepository(Protocol):
    def search(self, request: VectorSearchRequest) -> list[dict]: ...

    def lexical_search(self, namespace: VectorNamespace, query: str, limit: int) -> list[dict]: ...

    def exact_lookup(
        self, namespace: VectorNamespace, document_number: str | None,
        article_number: str | None, clause_number: str | None,
        point_label: str | None, limit: int,
    ) -> list[dict]: ...

    def load_evidence(self, namespace: VectorNamespace, candidates: list[RetrievedCandidate]) -> dict: ...


def expand_candidate(namespace: VectorNamespace, candidate: RetrievedCandidate,
                     chunk_row: dict | None, document_row: dict | None,
                     parent_row: dict | None, *, resolver: AmendmentResolver | None = None,
                     target_documents: dict[str, dict] | None = None,
                     requires_temporal_applicability: bool = False) -> ContextExpandedCandidate:
    """Validate stored source using the same source checks as ingestion."""
    blockers = []
    fragments = []
    context_sha256 = ""
    amendment_resolution = None
    decision = None
    try:
        if chunk_row is None or document_row is None:
            raise ValueError("MISSING_SOURCE_ROW")
        item = IngestionItem.model_validate(chunk_row["payload"])
        chunk, decision = item.chunk, item.request.activation_decision
        if (
            candidate.namespace_id != namespace.namespace_id
            or item.request.model_id != namespace.model_id
            or item.request.model_revision != namespace.model_revision
            or item.request.output_dimensionality != namespace.output_dimensionality
            or item.request.input_policy_version != namespace.input_policy_version
            or decision.policy_version != namespace.eligibility_policy_version
            or decision.approval_sha256 != namespace.approval_sha256
            or (chunk_row["namespace_id"], chunk_row["chunk_id"], chunk_row["document_id"],
             chunk_row["source_sha256"], chunk_row["scope_id"], chunk_row["parent_context_id"])
            != (candidate.namespace_id, candidate.chunk_id, candidate.document_id,
                candidate.source_sha256, candidate.scope_id, chunk.parent_context_id)
            or (document_row["namespace_id"], document_row["document_id"],
                document_row["source_sha256"])
            != (candidate.namespace_id, candidate.document_id, candidate.source_sha256)
            or chunk.scope_category != candidate.scope_category
            or chunk.amendment_roles != candidate.amendment_roles
            or not decision.retrieval_candidate_eligible
        ):
            raise ValueError("SOURCE_IDENTITY_MISMATCH")
        parent = None
        if chunk.parent_context_id:
            if parent_row is None or (
                parent_row.get("namespace_id"), parent_row.get("context_id"),
                parent_row.get("document_id"), parent_row.get("source_sha256"),
                parent_row.get("scope_id"),
            ) != (candidate.namespace_id, chunk.parent_context_id, candidate.document_id,
                  candidate.source_sha256, candidate.scope_id):
                raise ValueError("MISSING_REQUIRED_PARENT_CONTEXT")
            parent = ParentContext.model_validate(parent_row["payload"])
        validate_stored_source(item, document_row["payload"], parent)
        context_sha256 = decision.context_sha256
        fragments = [f.model_dump(mode="json") for f in item.request.generation_context]
        blockers = list(decision.citation_blocked_reason_codes)
        if parent is not None:
            blockers = [code for code in blockers if code != "PARENT_EXPANSION_REQUIRED"]
        if decision.review_required or decision.blocking_review_flags:
            blockers.append("REVIEW_REQUIRED")
        if decision.requires_amendment_context or chunk.amendment_roles:
            blockers.append("AMENDMENT_CITATION_POLICY_UNRESOLVED")
            if resolver is None:
                blockers.append("AMENDMENT_RESOLUTION_REQUIRED")
            else:
                amendment_resolution = resolver.resolve(
                    item, document_row["payload"], target_documents or {},
                    requires_temporal_applicability=requires_temporal_applicability,
                )
                blockers.extend(amendment_resolution.blocked_reason_codes)
            if resolver is None and requires_temporal_applicability:
                blockers.append("APPLICABILITY_NOT_EVALUATED")
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        code = str(exc) if str(exc) in {
            "MISSING_SOURCE_ROW", "SOURCE_IDENTITY_MISMATCH", "MISSING_REQUIRED_PARENT_CONTEXT"
        } else "SOURCE_EVIDENCE_INVALID"
        blockers = [code]
        decision = None
    return ContextExpandedCandidate(
        candidate=candidate, source_namespace_id=namespace.namespace_id,
        context_sha256=context_sha256,
        fragments=fragments, activation_decision=decision,
        amendment_resolution=amendment_resolution,
        blocked_reason_codes=sorted(set(blockers)),
    )


def validate_expanded_evidence(expanded: ContextExpandedCandidate) -> ValidatedEvidence | None:
    """Issue an opaque internal token only for fully checked, unblocked source evidence."""
    if (
        expanded.blocked_reason_codes or not expanded.fragments or not expanded.context_sha256
        or expanded.amendment_resolution is not None or expanded.candidate.amendment_roles
    ):
        return None
    candidate = expanded.candidate
    if expanded.activation_decision is None:
        return None
    try:
        decision = ChunkActivationDecision.model_validate(expanded.activation_decision.model_dump())
        fragments = [GenerationContextFragment.model_validate(fragment) for fragment in expanded.fragments]
    except ValidationError:
        return None
    if (
        not decision.independent_citation_eligible or not decision.retrieval_candidate_eligible
        or decision.citation_blocked_reason_codes or decision.review_required
        or decision.requires_parent_expansion or decision.requires_amendment_context
        or (decision.chunk_id, decision.document_id, decision.source_sha256, decision.scope_id)
        != (candidate.chunk_id, candidate.document_id, candidate.source_sha256, candidate.scope_id)
        or decision.context_sha256 != expanded.context_sha256
        or any(not fragment.text.strip() for fragment in fragments)
        or any((fragment.document_id, fragment.source_sha256)
               != (candidate.document_id, candidate.source_sha256) for fragment in fragments)
        or payload_hash([
            [fragment.document_id, fragment.source_sha256, fragment.scope_id,
             fragment.source_span.model_dump(), fragment.text]
            for fragment in fragments
        ]) != expanded.context_sha256
    ):
        return None
    token = hashlib.sha256(
        f"{candidate.namespace_id}:{candidate.chunk_id}:{expanded.context_sha256}".encode()
    ).hexdigest()
    return ValidatedEvidence(expanded=expanded, reference_token=token)


def validate_reference_context(
    expanded: ContextExpandedCandidate,
) -> SourceCheckedReferenceContext | None:
    """Accept only a stored, source-checked retrieval context for unverified reference use."""
    decision = expanded.activation_decision
    candidate = expanded.candidate
    if (decision is None or not expanded.fragments or not expanded.context_sha256
            or expanded.source_namespace_id != candidate.namespace_id
            or expanded.amendment_resolution is not None or candidate.amendment_roles
            or not candidate.namespace_id or not candidate.chunk_id or not candidate.scope_id
            or not candidate.document_id or not candidate.source_sha256):
        return None
    # Citation/review flags do not grant citation permission; all other expansion blockers fail closed.
    allowed = set(decision.citation_blocked_reason_codes) | {"REVIEW_REQUIRED"}
    if set(expanded.blocked_reason_codes) - allowed:
        return None
    try:
        checked = ChunkActivationDecision.model_validate(decision.model_dump())
        fragments = [GenerationContextFragment.model_validate(raw) for raw in expanded.fragments]
    except ValidationError:
        return None
    if (not checked.retrieval_candidate_eligible or checked.requires_amendment_context
            or checked.blocked_reason_codes
            or (checked.chunk_id, checked.document_id, checked.source_sha256,
                checked.scope_id, checked.scope_category, checked.amendment_roles)
            != (candidate.chunk_id, candidate.document_id, candidate.source_sha256,
                candidate.scope_id, candidate.scope_category, candidate.amendment_roles)
            or checked.context_sha256 != expanded.context_sha256
            or any(not fragment.text.strip() or
                   (fragment.document_id, fragment.source_sha256, fragment.scope_id)
                   != (candidate.document_id, candidate.source_sha256, candidate.scope_id)
                   for fragment in fragments)
            or payload_hash([
                [fragment.document_id, fragment.source_sha256, fragment.scope_id,
                 fragment.source_span.model_dump(), fragment.text]
                for fragment in fragments
            ]) != expanded.context_sha256):
        return None
    return SourceCheckedReferenceContext(expanded=expanded)


def fuse_candidates(namespace_id: str, branches: dict[str, list[dict]]) -> list[RetrievedCandidate]:
    """Fuse only matching source identities; scores confer no evidence permission."""
    found: dict[str, tuple[tuple, dict[str, int]]] = {}
    for branch in ("dense", "lexical", "exact"):
        seen = set()
        for rank, row in enumerate(branches.get(branch, [])[:POOL_SIZE], 1):
            if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
                raise ValueError("invalid retrieval row")
            chunk = row["payload"].get("chunk")
            if not isinstance(chunk, dict) or not isinstance(row["payload"].get("request"), dict):
                raise ValueError("invalid retrieval payload")
            decision = row["payload"]["request"].get("activation_decision")
            if not isinstance(decision, dict) or decision.get("retrieval_candidate_eligible") is not True:
                raise ValueError("ineligible retrieval payload")
            chunk_id = row.get("chunk_id")
            identity = (
                chunk.get("chunk_id"), chunk.get("document_id"),
                chunk.get("source_sha256"), chunk.get("scope_id"),
                chunk.get("scope_category"), tuple(chunk.get("amendment_roles", [])),
            )
            if (
                not isinstance(chunk_id, str) or chunk_id in seen
                or chunk_id != identity[0] or row.get("document_id") != identity[1]
                or row.get("scope_id") != identity[3]
                or decision.get("chunk_id") != chunk_id
                or decision.get("document_id") != identity[1]
                or decision.get("source_sha256") != identity[2]
                or decision.get("scope_id") != identity[3]
                or row.get("namespace_id", namespace_id) != namespace_id
            ):
                raise ValueError("retrieval identity mismatch")
            seen.add(chunk_id)
            if chunk_id in found:
                previous, ranks = found[chunk_id]
                if previous != identity:
                    raise ValueError("retrieval source mismatch")
                ranks[branch] = rank
            else:
                found[chunk_id] = (identity, {branch: rank})
    results = [
        RetrievedCandidate(
            namespace_id=namespace_id, chunk_id=chunk_id,
            document_id=identity[1], source_sha256=identity[2], scope_id=identity[3],
            scope_category=identity[4], amendment_roles=list(identity[5]),
            branch_ranks=ranks, rrf_score=sum(1 / (RRF_K + rank) for rank in ranks.values()),
        )
        for chunk_id, (identity, ranks) in found.items()
    ]
    return sorted(results, key=lambda item: (-item.rrf_score, item.chunk_id))


class HybridRetrievalService:
    def __init__(
        self, namespace: VectorNamespace, provider: QueryEmbeddingProvider,
        repository: LegalRetrievalRepository, *, resolver: AmendmentResolver | None = None,
    ) -> None:
        if (
            provider.settings.model != namespace.model_id
            or provider.settings.model_revision != namespace.model_revision
            or provider.settings.output_dimensionality != namespace.output_dimensionality
            or provider.settings.input_policy_version != namespace.input_policy_version
            or provider.settings.usable_input_tokens != namespace.usable_input_tokens
        ):
            raise ValueError("query provider namespace mismatch")
        if resolver is not None and payload_hash(resolver.approval.model_dump(mode="json")) != namespace.approval_sha256:
            raise ValueError("amendment approval namespace mismatch")
        self.namespace = namespace
        self.provider = provider
        self.repository = repository
        self.resolver = resolver

    def retrieve(
        self, query: str, *, document_number: str | None = None,
        article_number: str | None = None, clause_number: str | None = None,
        point_label: str | None = None, lexical_query: str | None = None,
    ) -> list[RetrievedCandidate]:
        """``lexical_query`` (optional) replaces the query for the lexical branch only; the dense branch,
        fusion, limits and filters are unchanged. None keeps the old behaviour: one query for both."""
        if not query.strip():
            raise ValueError("query must not be empty")
        if lexical_query is not None and not lexical_query.strip():
            raise ValueError("lexical query must not be empty")
        vector = self.provider.embed_query(query)
        branches = {
            "dense": self.repository.search(VectorSearchRequest(
                namespace=self.namespace, vector=vector, limit=POOL_SIZE, approximate=False,
            )),
            "lexical": self.repository.lexical_search(
                self.namespace, query if lexical_query is None else lexical_query, POOL_SIZE),
            "exact": self.repository.exact_lookup(
                self.namespace, document_number, article_number, clause_number, point_label,
                POOL_SIZE,
            ) if any((document_number, article_number, clause_number, point_label)) else [],
        }
        return fuse_candidates(self.namespace.namespace_id, branches)

    def expand(self, candidates: list[RetrievedCandidate], *,
               requires_temporal_applicability: bool = False) -> list[ContextExpandedCandidate]:
        rows = self.repository.load_evidence(self.namespace, candidates)
        chunks = {(r["namespace_id"], r["chunk_id"]): r for r in rows["chunks"]}
        documents = {(r["namespace_id"], r["document_id"], r["source_sha256"]): r
                     for r in rows["documents"]}
        contexts = {(r["namespace_id"], r["context_id"]): r for r in rows["contexts"]}
        target_documents = {
            row["payload"].get("metadata", {}).get("document_number"): row["payload"]
            for row in rows["documents"]
            if row.get("namespace_id") == self.namespace.namespace_id
            and row.get("document_id") == row.get("payload", {}).get("document_id")
            and row.get("source_sha256") == row.get("payload", {}).get("source_sha256")
        }
        result = []
        for candidate in candidates:
            chunk = chunks.get((candidate.namespace_id, candidate.chunk_id))
            result.append(expand_candidate(
                self.namespace, candidate, chunk,
                documents.get((candidate.namespace_id, candidate.document_id,
                               candidate.source_sha256)),
                contexts.get((candidate.namespace_id, chunk.get("parent_context_id")))
                if chunk else None,
                resolver=self.resolver, target_documents=target_documents,
                requires_temporal_applicability=requires_temporal_applicability,
            ))
        return result
