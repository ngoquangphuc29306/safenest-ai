"""Phase 2C: service-level invariants. Legal evidence is optional; it never costs or alters the
contract-only findings, and a source-checked passage is never upgraded to validated evidence."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.schemas.gemini_embedding import GenerationContextFragment
from app.schemas.legal_chunker import SourceSpan
from app.schemas.legal_retrieval import (
    SourceCheckedReferenceContext,
    ValidatedEvidence,
)
from app.services import mvp_contract_review as mvp_module
from app.services.contract_risk_presentation import LEGAL_OBSERVATION_TEXT
from app.services.mvp_contract_review import MvpContractReviewService
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval, fake_evidence

CLAUSE = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
EXCERPT = ("Tiền đặt cọc được hoàn trả khi kết thúc hợp đồng, "
           "trừ trường hợp quy định tại khoản 3 Điều 5.")
QUERY = ["Tiền đặt cọc được hoàn trả khi nào?"]


def _clause() -> ContractClause:
    return ContractClause(
        clause_id="synthetic-clause", contract_id=uuid4(), source_text=CLAUSE,
        page_number=1, block_index=0, start_offset=0, end_offset=len(CLAUSE),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(CLAUSE), "source_text": CLAUSE,
                          "source_sha256": "a" * 64}],
    )


def _context(excerpt: str = EXCERPT, blocked=()):
    _, base = fake_evidence()
    return base.model_copy(update={
        "fragments": [GenerationContextFragment(
            document_id="doc", source_sha256="d" * 64, scope_id="scope",
            source_span=SourceSpan(block_index=0, start=0, end=len(excerpt)), text=excerpt,
        ).model_dump(mode="json")],
        "blocked_reason_codes": list(blocked),
    })


class Reasoner:
    def __init__(self, notes):
        self.notes = notes

    def generate_selection(self, _clause, _topics, _references, **_kwargs):
        return RiskSelectionResult(RiskSelectionCandidate.model_validate({
            "items": [{"issue_code": "deposit", "risk_type": "deposit_terms",
                       "focus_quote": "hoàn trả khi hợp đồng kết thúc", "related_quotes": []}],
            "legal_notes": self.notes,
        }), 120, 150, 2)


def _review(retrieval, reasoner=None):
    clause = _clause()
    return MvpContractReviewService(Generator(["deposit"], QUERY), retrieval, reasoner=reasoner
                                    ).review_clauses([clause], contract_id=clause.contract_id,
                                                     ocr_run_id=uuid4()).items[0]


def _accept_as_source_checked(monkeypatch):
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context",
                        lambda item: SourceCheckedReferenceContext(expanded=item))


def _contract_only(item):
    return (item.potential_risks, item.unclear_points, item.student_questions,
            item.issue_explanation, item.attention_level)


@pytest.mark.parametrize("code", [
    "MISSING_REQUIRED_PARENT_CONTEXT", "SOURCE_IDENTITY_MISMATCH",
    "MISSING_SOURCE_ROW", "SOURCE_EVIDENCE_INVALID",
])
def test_blocked_source_never_becomes_a_reference_and_keeps_findings(code):
    candidate = fake_evidence()[1].candidate
    blocked = _context(blocked=[code])
    item = _review(Retrieval(candidates=[candidate], contexts=[blocked]), Reasoner([]))
    clean = _review(Retrieval(), Reasoner([]))
    assert not item.legal_references and not item.reference_contexts
    assert item.legal_context_status == "no_validated_reference"
    assert item.query_attempts[0].context_block_reason_counts.get(code) == 1
    assert item.retrieval_status == "candidates_not_validated"
    assert _contract_only(item) == _contract_only(clean)


def test_source_checked_context_is_never_promoted_to_validated_evidence(monkeypatch):
    _accept_as_source_checked(monkeypatch)
    candidate = fake_evidence()[1].candidate
    note = [{"reference_index": 0, "exact_quote": EXCERPT}]
    item = _review(Retrieval(candidates=[candidate], contexts=[_context()]), Reasoner(note))
    assert item.reference_contexts and not item.legal_references
    assert item.query_attempts[0].validated_evidence_count == 0
    assert item.query_attempts[0].source_checked_context_count == 1
    assert item.legal_context_status == "source_checked_reference_available"
    assert [o.basis for o in item.legal_observations] == ["source_checked_reference"]
    assert item.legal_observations[0].observation == LEGAL_OBSERVATION_TEXT
    assert item.legal_observations[0].legal_status.endswith("phạm vi áp dụng.")
    assert not issubclass(SourceCheckedReferenceContext, ValidatedEvidence)
    assert "reference_token" not in SourceCheckedReferenceContext.model_fields


@pytest.mark.parametrize("note", [
    pytest.param({"reference_index": 1, "exact_quote": EXCERPT}, id="index-one-past-the-end"),
    pytest.param({"reference_index": 0, "exact_quote": "Chủ nhà được giữ toàn bộ tiền cọc."},
                 id="quote-not-in-excerpt"),
    pytest.param({"reference_index": 0,
                  "exact_quote": "Tiền đặt cọc được hoàn trả khi kết thúc hợp đồng"},
                 id="quote-drops-the-exception"),
])
def test_rejected_legal_note_leaves_contract_only_findings_untouched(monkeypatch, note):
    _accept_as_source_checked(monkeypatch)
    candidate = fake_evidence()[1].candidate
    retrieval = Retrieval(candidates=[candidate], contexts=[_context()])
    with_note = _review(retrieval, Reasoner([note]))
    without_note = _review(Retrieval(candidates=[candidate], contexts=[_context()]), Reasoner([]))
    assert with_note.legal_observations == []
    assert "LEGAL_NOTE_REJECTED" in with_note.review_flags
    assert "LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW" not in with_note.review_flags
    assert _contract_only(with_note) == _contract_only(without_note)
    if note["exact_quote"] not in EXCERPT:         # a fabricated quote leaks nowhere in the report
        assert note["exact_quote"] not in with_note.model_dump_json()


def test_quote_that_keeps_the_exception_is_accepted_with_the_fixed_sentence_only(monkeypatch):
    _accept_as_source_checked(monkeypatch)
    candidate = fake_evidence()[1].candidate
    item = _review(Retrieval(candidates=[candidate], contexts=[_context()]),
                   Reasoner([{"reference_index": 0, "exact_quote": EXCERPT}]))
    assert len(item.legal_observations) == 1
    assert "trừ trường hợp quy định tại khoản 3 Điều 5" in item.legal_observations[0].exact_quote
    assert item.legal_observations[0].observation == LEGAL_OBSERVATION_TEXT   # no model-written claim


def test_failed_retrieval_still_gives_the_model_screening_and_no_reference():
    class Down(Retrieval):
        def retrieve(self, query):
            from app.repositories.legal_vectors import LegalVectorStoreError
            raise LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")

    seen = []

    class Spy(Reasoner):
        def generate_selection(self, clause, topics, references, **kwargs):
            seen.append(len(references))
            return super().generate_selection(clause, topics, references, **kwargs)

    item = _review(Down(), Spy([]))
    assert seen == [0]
    assert item.potential_risks and not item.legal_references and not item.reference_contexts
    assert "RETRIEVAL_SERVICE_UNAVAILABLE" in item.review_flags
    assert item.reasoning_status == "gemini_source_checked"


def test_schema_invalid_reference_index_falls_back_to_contract_only(monkeypatch):
    """Index 5 breaks the response schema (max 1): the whole selection is refused, not only the note."""
    _accept_as_source_checked(monkeypatch)
    candidate = fake_evidence()[1].candidate
    item = _review(Retrieval(candidates=[candidate], contexts=[_context()]),
                   Reasoner([{"reference_index": 5, "exact_quote": EXCERPT}]))
    assert item.legal_observations == [] and item.potential_risks
    assert "LEGAL_REASONING_FALLBACK" in item.review_flags
    assert item.reasoning_status == "deterministic_fallback"
