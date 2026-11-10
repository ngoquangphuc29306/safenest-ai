"""Child side of reference passages: pick which already-retrieved chunks to name. Ids only; the parent re-checks everything."""

from __future__ import annotations

from app.schemas.mvp_contract_review import MvpContractRiskReport
from app.schemas.reference_passages import (
    MAX_PASSAGES_PER_CLAUSE,
    MAX_REFERENCE_PASSAGES,
    ReferenceDraft,
    ReferenceDraftEntry,
)
from app.services.legal_relevance import UNKNOWN, ContractProfile
from app.services.mvp_contract_review import MIN_GRADE_COVERAGE, MIN_GRADE_TERMS, _query_terms


def passage_is_relevant(queries: list[str], excerpt: str) -> bool:
    """Per passage, with the same overlap rule the retrieval step uses for a whole result set: at least MIN_GRADE_TERMS shared terms
    and MIN_GRADE_COVERAGE of the query's terms for the clause's best query. A weak neighbour of a good hit is not named."""
    passage_terms = _query_terms(excerpt)
    for query in queries:
        terms = _query_terms(query)
        if len(terms) < MIN_GRADE_TERMS:
            continue
        matches = len(terms & passage_terms)
        if matches >= MIN_GRADE_TERMS and matches / len(terms) >= MIN_GRADE_COVERAGE:
            return True
    return False


def draft_from_report(report: MvpContractRiskReport, profile: ContractProfile = UNKNOWN) -> ReferenceDraft:
    """At most MAX_PASSAGES_PER_CLAUSE per clause and MAX_REFERENCE_PASSAGES overall, in report order, for every clause alike."""
    entries: list[ReferenceDraftEntry] = []
    for item in report.items:
        queries = [attempt.query_text for attempt in item.query_attempts]
        named: set[str] = set()
        for context in item.reference_contexts:
            if len(entries) >= MAX_REFERENCE_PASSAGES or len(named) >= MAX_PASSAGES_PER_CLAUSE:
                break
            if context.chunk_id in named or not passage_is_relevant(queries, context.excerpt):
                continue
            named.add(context.chunk_id)
            entries.append(ReferenceDraftEntry(
                clause_id=item.clause_id, chunk_id=context.chunk_id, document_id=context.document_id,
                source_sha256=context.source_sha256, scope_id=context.scope_id))
    return ReferenceDraft(entries=entries, contract_transaction=profile.transaction, contract_property=profile.property_kind)
