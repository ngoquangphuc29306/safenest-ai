"""Phase 2 targeted check: malformed expanded-context data at the validation and grading steps.

These steps sit outside the retrieval try/except of ``_retrieve_query``. The real validators (no
monkeypatching) must refuse bad data by returning ``None``/an empty result, never by raising.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.schemas.contract_legal_queries import ContractClause
from app.schemas.legal_activation import ChunkActivationDecision, payload_hash
from app.schemas.legal_retrieval import ContextExpandedCandidate
from app.services.legal_retrieval import validate_expanded_evidence, validate_reference_context
from app.services.mvp_contract_review import MvpContractReviewService, _grade_documents
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval, fake_evidence

CLAUSE = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
QUERY = ["Tiền đặt cọc được hoàn trả khi nào?"]
TEXT = "Tiền đặt cọc được hoàn trả khi kết thúc hợp đồng."
SHA = "a" * 64


def _fragment(**override) -> dict:
    fragment = {"document_id": "test-document", "source_sha256": SHA, "scope_id": "test-scope",
                "source_span": {"block_index": 0, "start": 0, "end": len(TEXT)}, "text": TEXT}
    fragment.update(override)
    return fragment


def _decision(context_sha256: str) -> ChunkActivationDecision:
    return ChunkActivationDecision.model_validate({
        "policy_version": "legal-rag-eligibility-v2", "indexing_eligible": True,
        "retrieval_candidate_eligible": True, "independent_citation_eligible": True,
        "requires_parent_expansion": False, "requires_amendment_context": False,
        "review_required": False, "blocked_reason_codes": [], "citation_blocked_reason_codes": [],
        "amendment_context_node_ids": [], "amendment_target_expressions": [],
        "amendment_resolution_records": [], "approval_id": "approval", "approval_sha256": "c" * 64,
        "document_id": "test-document", "source_sha256": SHA, "chunk_id": "test-chunk",
        "scope_id": "test-scope", "scope_category": "document", "chunk_type": "article",
        "amendment_roles": [], "source_text_sha256": "d" * 64, "source_spans_sha256": "d" * 64,
        "chunk_payload_sha256": "d" * 64, "context_sha256": context_sha256,
        "legal_verification_status": "VERIFIED", "structural_status": "STRUCTURAL_ACCEPTED",
        "embedding_eligibility": "ELIGIBLE", "retrieval_eligibility": "ELIGIBLE",
        "review_status": "CLEAR", "review_flags": [], "blocking_review_flags": [],
        "block_reasons": [], "parent_expansion_required": False, "required_parent_context_ids": [],
        "amendment_bundle_requirements": [], "evidence_refs": ["evidence"],
    })


def _context(fragments: list[dict], *, context_sha256: str | None = None) -> ContextExpandedCandidate:
    candidate = fake_evidence()[1].candidate
    digest = context_sha256 or payload_hash([
        [f.get("document_id"), f.get("source_sha256"), f.get("scope_id"), f.get("source_span"),
         f.get("text")] for f in fragments
    ])
    return ContextExpandedCandidate(
        candidate=candidate, source_namespace_id=candidate.namespace_id, context_sha256=digest,
        fragments=fragments, activation_decision=_decision(digest), blocked_reason_codes=[],
    )


MALFORMED = {
    "empty-fragment": [{}],
    "text-not-a-string": [_fragment(text=5)],
    "text-null": [_fragment(text=None)],
    "text-blank": [_fragment(text="   ")],
    "span-negative": [_fragment(source_span={"block_index": -1, "start": 0, "end": 4})],
    "span-missing": [{k: v for k, v in _fragment().items() if k != "source_span"}],
    "span-not-a-mapping": [_fragment(source_span="0-10")],
    "foreign-document": [_fragment(document_id="other-document")],
    "one-good-one-bad": [_fragment(), {}],
}


def _clause() -> ContractClause:
    return ContractClause(
        clause_id="synthetic-clause", contract_id=uuid4(), source_text=CLAUSE,
        page_number=1, block_index=0, start_offset=0, end_offset=len(CLAUSE),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(CLAUSE), "source_text": CLAUSE, "source_sha256": SHA}],
    )


def _review(context):
    clause = _clause()
    candidate = context.candidate
    return MvpContractReviewService(
        Generator(["deposit"], QUERY), Retrieval(candidates=[candidate], contexts=[context]),
    ).review_clauses([clause], contract_id=clause.contract_id, ocr_run_id=uuid4()).items[0]


def test_positive_control_valid_context_yields_validated_evidence_with_real_validators():
    context = _context([_fragment()])
    assert validate_expanded_evidence(context) is not None
    item = _review(context)
    assert item.legal_references and item.legal_context_status == "validated_reference_available"


@pytest.mark.parametrize("fragments", MALFORMED.values(), ids=MALFORMED.keys())
def test_malformed_fragments_are_refused_not_raised(fragments):
    context = _context(fragments)
    # The hash is the one the decision carries and the one computed from these very fragments, so the
    # refusal below is about the fragment content, not a hash mismatch.
    assert context.context_sha256 == context.activation_decision.context_sha256
    assert context.context_sha256 != "b" * 64
    assert validate_reference_context(context) is None
    assert validate_expanded_evidence(context) is None


def test_blank_fragment_text_should_not_become_validated_evidence():
    assert validate_expanded_evidence(_context(MALFORMED["text-blank"])) is None


@pytest.mark.parametrize("fragments", MALFORMED.values(), ids=MALFORMED.keys())
def test_malformed_fragments_keep_the_contract_only_report(fragments):
    item = _review(_context(fragments))
    assert item.potential_risks and not item.legal_references and not item.reference_contexts
    assert item.legal_context_status == "no_validated_reference"
    assert item.retrieval_status == "candidates_not_validated"


def test_context_hash_mismatch_is_refused():
    context = _context([_fragment()]).model_copy(update={"context_sha256": "e" * 64})
    assert validate_expanded_evidence(context) is None
    assert validate_reference_context(context) is None
    assert not _review(context).reference_contexts


TEXTLESS = ["empty-fragment", "text-not-a-string", "text-null", "text-blank"]


def test_grading_tolerates_fragments_without_usable_text():
    """Grading only reads ``text`` and runs on contexts that already passed validation; it still must
    not raise on any shape, and a context without usable text never grades as relevant."""
    for name, fragments in MALFORMED.items():
        grade = _grade_documents(QUERY[0], [_context(fragments)])
        if name in TEXTLESS:
            assert grade in {"irrelevant", "insufficient"}, name
    assert _grade_documents(QUERY[0], []) == "insufficient"
    assert _grade_documents("ngắn", [_context([_fragment()])]) == "insufficient"
