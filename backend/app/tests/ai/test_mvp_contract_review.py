"""Offline MVP orchestration tests; all providers and retrieval storage are mocked."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import (
    GeminiReasoningCandidate,
    GeminiReasoningResult,
)
from app.schemas.contract_legal_queries import ContractClause, LegalQuery, LegalQueryGeneration
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    InputQuality,
    UncertaintyKind,
    UncertaintySpan,
)
from app.schemas.gemini_embedding import GenerationContextFragment
from app.schemas.legal_chunker import SourceSpan
from app.schemas.legal_retrieval import (
    ContextExpandedCandidate,
    RetrievedCandidate,
    SourceCheckedReferenceContext,
    ValidatedEvidence,
)
from app.schemas.mvp_contract_review import (
    AI_REVIEW_DISCLAIMER,
    LEGAL_STATUS_UNVERIFIED,
    MvpReferenceContext,
)
from app.services import mvp_contract_review as mvp_module
from app.services.mvp_contract_review import (
    MvpContractReviewService,
    _is_structural_reference_excerpt,
    _rank_reasoning_references,
)


def extraction(text: str, *, uncertain: bool = False) -> ContractExtractionResult:
    uncertainty = ([UncertaintySpan(start_offset=0, end_offset=4, kind=UncertaintyKind.AMBIGUOUS)]
                   if uncertain else [])
    return ContractExtractionResult(
        contract_id=uuid4(), method=ExtractionMethod.OCR,
        input_quality=InputQuality.DEGRADED if uncertain else InputQuality.ACCEPTABLE,
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(
            text=text, uncertainty_spans=uncertainty,
        )])],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
    )


class Generator:
    def __init__(self, tags, queries):
        self.tags, self.queries, self.calls = tags, queries, []

    def generate(self, clause):
        self.calls.append(clause)
        return LegalQueryGeneration(
            clause_id=clause.clause_id, status="ready", legal_issues=self.tags,
            queries=[LegalQuery(text=value) for value in self.queries],
        )


def fake_evidence():
    candidate = RetrievedCandidate(
        namespace_id="test-namespace", chunk_id="test-chunk", document_id="test-document",
        source_sha256="a" * 64, scope_id="test-scope", scope_category="document",
        amendment_roles=[], branch_ranks={"dense": 1}, rrf_score=1 / 61,
    )
    fragment = GenerationContextFragment(
        document_id="test-document", source_sha256="a" * 64, scope_id="test-scope",
        source_span=SourceSpan(block_index=0, start=0, end=48),
        text="Tài liệu tham khảo tổng hợp về tiền đặt cọc.",
    )
    expanded = ContextExpandedCandidate(
        candidate=candidate, context_sha256="b" * 64,
        fragments=[fragment.model_dump(mode="json")], blocked_reason_codes=[],
    )
    return ValidatedEvidence(expanded=expanded, reference_token="c" * 64), expanded


class Retrieval:
    def __init__(self, *, candidates=None, contexts=None):
        self.candidates = candidates or []
        self.contexts = contexts or []
        self.queries = []

    def retrieve(self, query):
        self.queries.append(query)
        return list(self.candidates)

    def expand(self, candidates):
        return list(self.contexts) if candidates else []


def test_end_to_end_mocked_retrieval_and_report_only_use_validated_evidence(monkeypatch):
    text = "Tiền đặt cọc được hoàn trả; bên thuê có nghĩa vụ báo hư hỏng."
    generator = Generator(
        ["deposit", "tenant_obligation"],
        ["Tiền đặt cọc được hoàn trả trong trường hợp nào?",
         "Nghĩa vụ bên thuê được thực hiện như thế nào?"],
    )
    evidence, context = fake_evidence()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _expanded: evidence)
    retrieval = Retrieval(candidates=[evidence.expanded.candidate], contexts=[context])
    report = MvpContractReviewService(generator, retrieval).review_extraction(extraction(text))

    assert len(generator.calls) == 1
    assert len(retrieval.queries) == 3
    assert len(report.items) == 1
    item = report.items[0]
    assert item.source_text in text
    assert item.source_segments[0].source_text == item.source_text
    assert item.source_matched_issue_suggestions == ["deposit", "tenant_obligation"]
    assert item.query_attempts[0].lineage.issue_binding == "source_topic_matched"
    assert item.query_attempts[0].lineage.bound_issue_codes == ["deposit"]
    assert item.query_attempts[0].lineage.source_identity_sha256 == item.source_identity_sha256
    assert item.query_attempts[0].outcome == "accepted_reference"
    assert len(item.legal_references) == 1
    assert item.legal_references[0].legal_status == LEGAL_STATUS_UNVERIFIED
    assert item.legal_context_status == "validated_reference_available"
    assert len(item.potential_risks) == 2
    assert all(risk.basis == "contract_text" and risk.source_spans for risk in item.potential_risks)
    assert report.disclaimer == AI_REVIEW_DISCLAIMER
    assert report.status == "ready_for_human_review"


def test_source_checked_reference_reaches_reasoner_without_citation_permission(monkeypatch):
    evidence, expanded = fake_evidence()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context",
                        lambda _item: SourceCheckedReferenceContext(expanded=expanded))
    seen = []

    class Reasoner:
        def generate(self, _clause, _risks, references):
            seen.extend(references)
            raise mvp_module.GeminiReasoningError("provider_unavailable")

    generator = Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"])
    report = MvpContractReviewService(
        generator, Retrieval(candidates=[evidence.expanded.candidate], contexts=[expanded]),
        reasoner=Reasoner(),
    ).review_extraction(extraction("Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."))
    item = report.items[0]
    assert item.query_attempts[0].source_checked_context_count == 1
    assert item.query_attempts[0].validated_evidence_count == 0
    assert item.query_attempts[0].outcome == "accepted_reference"
    assert item.reference_contexts and not item.legal_references
    assert seen == [item.reference_contexts[0]]
    assert item.legal_context_status == "source_checked_reference_available"
    assert item.reference_contexts[0].legal_status == (
        "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."
    )
    assert item.reasoning_status == "deterministic_fallback"


def test_unchecked_expansion_never_reaches_reasoner(monkeypatch):
    evidence, expanded = fake_evidence()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context", lambda _item: None)
    seen = []

    class Reasoner:
        def generate(self, _clause, _risks, references):
            seen.extend(references)
            raise mvp_module.GeminiReasoningError("provider_unavailable")

    text = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
    source = ContractClause(
        clause_id="synthetic-clause", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(text), "source_text": text,
                          "source_sha256": "a" * 64}],
    )
    report = MvpContractReviewService(
        Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"]),
        Retrieval(candidates=[evidence.expanded.candidate], contexts=[expanded]),
        reasoner=Reasoner(),
    ).review_clauses([source], contract_id=source.contract_id, ocr_run_id=uuid4())
    assert seen == []
    assert report.items[0].retrieval_status == "candidates_not_validated"
    assert not report.items[0].reference_contexts


def test_reference_without_gemini_legal_note_stays_partial(monkeypatch):
    evidence, expanded = fake_evidence()
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(mvp_module, "validate_reference_context",
                        lambda _item: SourceCheckedReferenceContext(expanded=expanded))
    class Reasoner:
        def generate(self, _clause, _risks, _references):
            return GeminiReasoningResult(GeminiReasoningCandidate(
                status="ready", explanation="Điều khoản nói về tiền đặt cọc.",
                risks=[{"issue_code": "deposit",
                        "exact_quote": "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc.",
                        "description": "Cần làm rõ thời điểm hoàn tiền cọc.",
                        "reason": "Điều khoản nêu hoàn trả tiền cọc khi kết thúc."}],
                questions=["Chủ trọ hoàn cọc khi nào?"], legal_notes=[],
            ), 120, 150, 2)

    text = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
    source = ContractClause(
        clause_id="synthetic-clause", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{"page_number": 1, "block_index": 0, "start_offset": 0,
                          "end_offset": len(text), "source_text": text,
                          "source_sha256": "a" * 64}],
    )
    report = MvpContractReviewService(
        Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"]),
        Retrieval(candidates=[evidence.expanded.candidate], contexts=[expanded]),
        reasoner=Reasoner(),
    ).review_clauses([source], contract_id=source.contract_id, ocr_run_id=uuid4())
    item = report.items[0]
    assert item.reasoning_error_code is None, item.reasoning_error_code
    assert item.reasoning_status == "gemini_partial_source_checked"
    assert item.legal_observations == []
    assert "REFERENCE_CONTEXT_UNUSED" in item.review_flags


def test_paraphrased_source_checked_note_remains_for_human_review(monkeypatch):
    _, base = fake_evidence()
    excerpt = "Tiền đặt cọc có thể được hoàn trả khi kết thúc hợp đồng."
    expanded = base.model_copy(update={"fragments": [GenerationContextFragment(
        document_id="deposit-doc", source_sha256="d" * 64, scope_id="deposit-scope",
        source_span=SourceSpan(block_index=0, start=0, end=len(excerpt)), text=excerpt,
    ).model_dump(mode="json")]})
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(
        mvp_module, "validate_reference_context",
        lambda item: SourceCheckedReferenceContext(expanded=item),
    )

    class Reasoner:
        def generate(self, _clause, _risks, references):
            assert len(references) == 1 and references[0].excerpt == excerpt
            return GeminiReasoningResult(GeminiReasoningCandidate(
                status="ready", explanation="Điều khoản nói về việc hoàn tiền đặt cọc.",
                risks=[{
                    "issue_code": "deposit",
                    "exact_quote": "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc.",
                    "description": "Cần làm rõ thời điểm hoàn tiền cọc.",
                    "reason": "Điều khoản nêu hoàn trả tiền cọc khi kết thúc hợp đồng.",
                }],
                questions=["Chủ trọ hoàn tiền cọc khi nào?"],
                legal_notes=[{
                    "reference_index": 0, "exact_quote": excerpt,
                    "observation": "Tài liệu nêu tiền cọc có thể được hoàn lại khi hợp đồng kết thúc.",
                }],
            ), 120, 150, 2)

    source_text = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
    source = ContractClause(
        clause_id="synthetic-deposit", contract_id=uuid4(), source_text=source_text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(source_text),
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[{
            "page_number": 1, "block_index": 0, "start_offset": 0,
            "end_offset": len(source_text), "source_text": source_text,
            "source_sha256": "a" * 64,
        }],
    )
    report = MvpContractReviewService(
        Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"]),
        Retrieval(contexts=[expanded], candidates=[base.candidate]),
        reasoner=Reasoner(),
    ).review_clauses([source], contract_id=source.contract_id, ocr_run_id=uuid4())

    item = report.items[0]
    assert len(item.legal_observations) == 1
    assert item.legal_observations[0].basis == "source_checked_reference"
    assert item.legal_observations[0].legal_status == (
        "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."
    )
    assert "LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW" in item.review_flags
    assert report.status == "ready_for_human_review"


def test_reasoner_receives_relevant_excerpt_instead_of_structural_headings(monkeypatch):
    _, base = fake_evidence()
    heading = base.model_copy(update={"fragments": [GenerationContextFragment(
        document_id="heading-doc", source_sha256="d" * 64, scope_id="heading-scope",
        source_span=SourceSpan(block_index=0, start=0, end=13), text="## Chương X",
    ).model_dump(mode="json")]})
    relevant = base.model_copy(update={"fragments": [GenerationContextFragment(
        document_id="termination-doc", source_sha256="e" * 64, scope_id="termination-scope",
        source_span=SourceSpan(block_index=0, start=0, end=90),
        text="Việc đơn phương chấm dứt hợp đồng thuê nhà phải căn cứ vào điều kiện đã thỏa thuận.",
    ).model_dump(mode="json")]})
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(
        mvp_module, "validate_reference_context",
        lambda item: SourceCheckedReferenceContext(expanded=item),
    )
    seen = []

    class Reasoner:
        def generate(self, _clause, _risks, references):
            seen.extend(references)
            raise mvp_module.GeminiReasoningError("offline-test")

    clause = "Điều 1. Bên cho thuê có quyền đơn phương chấm dứt hợp đồng thuê nhà khi có vi phạm."
    generator = Generator(
        ["termination"], ["Điều kiện đơn phương chấm dứt hợp đồng thuê nhà là gì?"],
    )
    report = MvpContractReviewService(
        generator, Retrieval(contexts=[heading, relevant], candidates=[base.candidate]),
        reasoner=Reasoner(),
    ).review_extraction(extraction(clause))

    assert len(report.items[0].reference_contexts) == 2
    assert [reference.excerpt for reference in seen] == [
        "Việc đơn phương chấm dứt hợp đồng thuê nhà phải căn cứ vào điều kiện đã thỏa thuận."
    ]
    assert "REFERENCE_CONTEXT_NOT_RELEVANT" not in report.items[0].review_flags


def test_irrelevant_source_checked_contexts_are_not_sent_to_reasoner(monkeypatch):
    _, base = fake_evidence()
    unrelated = base.model_copy(update={"fragments": [GenerationContextFragment(
        document_id="unrelated-doc", source_sha256="f" * 64, scope_id="unrelated-scope",
        source_span=SourceSpan(block_index=0, start=0, end=65),
        text="Quy định về định mức nước tưới tiêu nông nghiệp theo mùa vụ.",
    ).model_dump(mode="json")]})
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    monkeypatch.setattr(
        mvp_module, "validate_reference_context",
        lambda item: SourceCheckedReferenceContext(expanded=item),
    )
    seen = []

    class Reasoner:
        def generate(self, _clause, _risks, references):
            seen.extend(references)
            raise mvp_module.GeminiReasoningError("offline-test")

    generator = Generator(["termination"], ["Điều kiện đơn phương chấm dứt hợp đồng là gì?"])
    report = MvpContractReviewService(
        generator, Retrieval(contexts=[unrelated], candidates=[base.candidate]),
        reasoner=Reasoner(),
        ).review_extraction(extraction("Điều 1. Bên thuê có quyền đơn phương chấm dứt hợp đồng."))

    item = report.items[0]
    assert seen == []
    assert item.reference_contexts == []
    assert item.retrieval_status == "candidates_not_validated"
    assert all(attempt.outcome in {"retry", "abstain"} for attempt in item.query_attempts)


def test_article_title_is_not_selected_as_a_reasoning_excerpt():
    query = "Điều kiện đơn phương chấm dứt hợp đồng thuê nhà là gì?"
    heading = MvpReferenceContext(
        namespace_id="namespace", chunk_id="heading", document_id="heading-doc",
        source_sha256="1" * 64, scope_id="scope",
        source_span=SourceSpan(block_index=0, start=0, end=60),
        excerpt="Điều 27. Đơn phương chấm dứt hợp đồng thuê nhà ở",
    )
    first_body = heading.model_copy(update={
        "chunk_id": "body-1", "document_id": "body-doc-1",
        "source_sha256": "2" * 64,
        "source_span": SourceSpan(block_index=0, start=0, end=90),
        "excerpt": "Bên thuê có quyền đơn phương chấm dứt hợp đồng khi đủ điều kiện đã thỏa thuận.",
    })
    second_body = heading.model_copy(update={
        "chunk_id": "body-2", "document_id": "body-doc-2",
        "source_sha256": "3" * 64,
        "source_span": SourceSpan(block_index=1, start=0, end=90),
        "excerpt": "Việc đơn phương chấm dứt hợp đồng thuê nhà phải tuân theo điều kiện và thủ tục.",
    })

    selected = _rank_reasoning_references([
        (query, heading), (query, first_body), (query, second_body),
    ])

    assert [reference.chunk_id for reference in selected] == ["body-1", "body-2"]


def test_saved_source_checked_references_select_two_non_heading_excerpts():
    private_result = (Path(__file__).resolve().parents[3]
                      / "tests/fixtures/contracts/review_output/2.0-2.2"
                      / "multipage_e2e_20261101_result.json")
    if not private_result.is_file():
        pytest.skip("private live artifact is unavailable")
    report = json.loads(private_result.read_text(encoding="utf-8"))["report"]
    item = next(value for value in report["items"]
                if "REFERENCE_CONTEXT_UNUSED" in value["review_flags"])
    accepted = next(attempt for attempt in item["query_attempts"]
                    if attempt["outcome"] == "accepted_reference")
    references = [MvpReferenceContext.model_validate(value)
                  for value in item["reference_contexts"]]

    selected = _rank_reasoning_references([
        (accepted["query_text"], reference) for reference in references
    ])

    assert len(selected) == 2
    assert all(reference in references for reference in selected)
    assert all(not _is_structural_reference_excerpt(reference.excerpt)
               for reference in selected)
    assert all(reference.namespace_id and reference.document_id and reference.scope_id
               and reference.source_sha256 for reference in selected)


def test_one_source_anchored_retry_then_insufficient_information(monkeypatch):
    text = "Tiền đặt cọc được giữ lại nếu khách tự ý rời đi."
    generator = Generator(["deposit"], ["Khi nào khoản cọc được hoàn lại?"])
    retrieval = Retrieval()
    service = MvpContractReviewService(generator, retrieval)
    report = service.review_extraction(extraction(text))

    item = report.items[0]
    assert len(retrieval.queries) == 2
    assert len(item.query_attempts) == 2
    original, rewritten = item.query_attempts
    assert original.lineage.root_query_id == rewritten.lineage.root_query_id
    assert rewritten.lineage.parent_query_id == original.lineage.query_id
    assert rewritten.lineage.rewrite_depth == 1
    assert "Tiền đặt cọc" in rewritten.query_text
    assert all(attempt.outcome != "accepted_reference" for attempt in item.query_attempts)
    assert not item.legal_references
    assert item.retrieval_status == "insufficient_information"
    assert item.legal_context_status == "no_validated_reference"
    assert "chưa có kết luận pháp lý" in item.legal_context_explanation
    assert item.potential_risks[0].source_spans[0].source_text == "Tiền đặt cọc"
    assert report.status == "needs_review"


def test_no_safe_source_anchor_means_no_rewrite_and_no_fake_reference():
    text = "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
    generator = Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"])
    candidate = SimpleNamespace()
    retrieval = Retrieval(candidates=[candidate], contexts=[])
    report = MvpContractReviewService(generator, retrieval).review_extraction(extraction(text))

    item = report.items[0]
    assert retrieval.queries == [generator.queries[0]]
    assert len(item.query_attempts) == 1
    assert item.query_attempts[0].outcome == "abstain"
    assert item.query_attempts[0].retrieved_candidate_count == 1
    assert not item.legal_references
    assert item.retrieval_status == "candidates_not_validated"
    assert item.legal_references == []


def test_ocr_blocker_prevents_query_generation_and_retrieval():
    generator = Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"])
    retrieval = Retrieval(candidates=[SimpleNamespace()])
    report = MvpContractReviewService(generator, retrieval).review_extraction(
        extraction("Tiền đặt cọc được hoàn trả.", uncertain=True),
    )

    assert generator.calls == []
    assert retrieval.queries == []
    assert report.items[0].query_attempts == []
    assert report.items[0].retrieval_status == "blocked"
    assert "OCR_UNCERTAIN_SPAN" in report.items[0].review_flags


def test_unmatched_issue_blocks_clause_level_queries_but_keeps_grounded_risk():
    generator = Generator(["deposit", "privacy"], [
        "Tiền đặt cọc được hoàn trả khi nào?",
        "Chủ nhà vào phòng trong trường hợp nào?",
    ])
    retrieval = Retrieval(candidates=[SimpleNamespace()])
    report = MvpContractReviewService(generator, retrieval).review_extraction(
        extraction("Tiền đặt cọc được hoàn trả sau khi kết thúc hợp đồng."),
    )

    item = report.items[0]
    assert retrieval.queries == [generator.queries[0]]
    assert item.source_matched_issue_suggestions == ["deposit"]
    assert [risk.issue_code for risk in item.potential_risks] == ["deposit"]
    assert sum(attempt.outcome == "source_blocked" for attempt in item.query_attempts) == 1
    assert "QUERY_ISSUE_BINDING_UNRESOLVED" in item.review_flags
    assert "QUERY_SOURCE_TOPIC_UNRESOLVED" in item.review_flags
    assert item.retrieval_status == "candidates_not_validated"
    assert item.legal_references == []


def test_live_query_cap_reports_skipped_queries_without_retrieving_them():
    generator = Generator(["deposit"], [
        "Tiền cọc được hoàn trả khi nào?",
        "Các điều kiện hoàn cọc là gì?",
        "Khoản tiền cọc bị giữ lại trong trường hợp nào?",
    ])
    retrieval = Retrieval()
    report = MvpContractReviewService(
        generator, retrieval, max_retrieval_queries_per_clause=1,
    ).review_extraction(extraction("Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."))

    item = report.items[0]
    assert len(retrieval.queries) <= 2
    assert sum(attempt.outcome == "budget_blocked" for attempt in item.query_attempts) == 2
    assert "MVP_RETRIEVAL_QUERY_CAP_PARTIAL" in item.review_flags


def test_saved_contract_entry_point_uses_existing_owned_extraction_service():
    contract_id, owner_id = uuid4(), uuid4()
    saved = extraction("Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc.")
    saved = saved.model_copy(update={"contract_id": contract_id})

    class ExtractionService:
        calls = []

        def extract_and_persist(self, requested_owner, requested_contract):
            self.calls.append((requested_owner, requested_contract))
            return saved

    extraction_service = ExtractionService()
    generator = Generator(["deposit"], ["Tiền đặt cọc được hoàn trả khi nào?"])
    report = MvpContractReviewService(generator, Retrieval()).review_saved_contract(
        owner_id, contract_id, extraction_service,
    )

    assert extraction_service.calls == [(owner_id, contract_id)]
    assert report.contract_id == contract_id
    assert report.ocr_run_id == saved.ocr_run_id
    assert report.items[0].source_text == "Tiền đặt cọc được hoàn trả khi hợp đồng kết thúc."
