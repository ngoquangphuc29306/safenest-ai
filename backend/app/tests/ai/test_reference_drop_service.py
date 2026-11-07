"""Task 10D: when the optional legal references were dropped to fit the input limit, the
contract-only screening still counts, and nothing the model says about a reference is shown."""

from uuid import uuid4

from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.schemas.legal_retrieval import SourceCheckedReferenceContext
from app.services import mvp_contract_review as mvp_module
from app.services.mvp_contract_review import MvpContractReviewService
from app.tests.ai.test_mvp_contract_review import Generator, Retrieval, fake_evidence

TEXT = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
ITEM = {"issue_code": "deposit", "risk_type": "deposit_terms",
        "focus_quote": "hoàn trả khi hợp đồng kết thúc", "related_quotes": []}


class Reasoner:
    def __init__(self, *, dropped, notes=()):
        self.dropped, self.notes, self.references_seen = dropped, list(notes), None

    def generate_selection(self, _clause, _topics, references, **_kwargs):
        self.references_seen = len(references)
        candidate = RiskSelectionCandidate.model_validate({"items": [ITEM], "legal_notes": self.notes})
        return RiskSelectionResult(candidate, 120, 40, 3 if self.dropped else 2, "c",
                                   references_dropped=self.dropped)


def review(monkeypatch, reasoner):
    evidence, expanded = fake_evidence()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context",
                        lambda _item: SourceCheckedReferenceContext(expanded=expanded))
    source = ContractClause(
        clause_id="synthetic-clause", contract_id=uuid4(), source_text=TEXT,
        page_number=1, block_index=0, start_offset=0, end_offset=len(TEXT),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(TEXT), "source_text": TEXT, "source_sha256": "a" * 64}],
    )
    service = MvpContractReviewService(
        Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"]),
        Retrieval(candidates=[evidence.expanded.candidate], contexts=[expanded]), reasoner=reasoner)
    report = service.review_clauses([source], contract_id=source.contract_id, ocr_run_id=uuid4())
    return report, report.items[0]


def test_dropped_references_keep_the_contract_only_screening_complete(monkeypatch):
    report, item = review(monkeypatch, Reasoner(dropped=True))
    assert item.reference_contexts                                   # retrieved, but not sent
    assert item.screening_status == "complete" and report.screening_status == "complete"
    assert "REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET" in item.review_flags
    assert "REFERENCE_CONTEXT_UNUSED" not in item.review_flags        # it was never sent
    assert item.reasoning_status == "gemini_partial_source_checked"   # the legal context was not used
    assert item.reasoning_request_count == 3 and len(item.potential_risks) == 1
    assert report.screening_coverage.requests_used == 3


def test_a_legal_note_about_dropped_references_is_refused(monkeypatch):
    note = {"reference_index": 0, "exact_quote": "Tài liệu tham khảo tổng hợp về tiền đặt cọc."}
    _, item = review(monkeypatch, Reasoner(dropped=True, notes=[note]))
    assert item.legal_observations == []
    assert "LEGAL_NOTE_REJECTED" in item.review_flags
    assert item.screening_status == "complete"                        # a refused note only flags


def test_kept_references_are_validated_as_before(monkeypatch):
    _, item = review(monkeypatch, Reasoner(dropped=False))
    assert "REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET" not in item.review_flags
    assert "REFERENCE_CONTEXT_UNUSED" in item.review_flags            # sent, no note used it
    assert item.reasoning_status == "gemini_partial_source_checked"


def test_a_call_with_references_may_use_three_requests_without_being_an_overrun(monkeypatch):
    report, _ = review(monkeypatch, Reasoner(dropped=True))
    assert "SCREENING_BUDGET_OVERRUN" not in report.review_flags
