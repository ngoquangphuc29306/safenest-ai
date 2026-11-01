"""Offline contract-clause bridge tests; no Gemini or Supabase calls."""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    QueryGenerationError,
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
from app.schemas.legal_retrieval import ContextExpandedCandidate, RetrievedCandidate
from app.services.contract_legal_retrieval import (
    ContractLegalRetrievalPipeline,
    extract_contract_clauses,
)


def extraction(text: str, *, uncertain: bool = False) -> ContractExtractionResult:
    spans = [UncertaintySpan(start_offset=0, end_offset=4, kind=UncertaintyKind.AMBIGUOUS)] if uncertain else []
    return ContractExtractionResult(
        contract_id=uuid4(), method=ExtractionMethod.OCR,
        input_quality=InputQuality.DEGRADED if uncertain else InputQuality.ACCEPTABLE,
        pages=[ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=text, uncertainty_spans=spans)])],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
    )


def test_extraction_keeps_exact_ocr_spans_and_uncertainty():
    source = "  Tiền cọc được trả lại.\n\nTiền điện tính theo hóa đơn."
    result = extraction(source, uncertain=True)
    clauses = extract_contract_clauses(result)
    assert len(clauses) == 2
    assert [item.source_text for item in clauses] == [
        "Tiền cọc được trả lại.", "Tiền điện tính theo hóa đơn.",
    ]
    for clause in clauses:
        assert source[clause.start_offset:clause.end_offset] == clause.source_text
        assert clause.page_number == 2 and clause.block_index == 0
    assert "OCR_UNCERTAIN_SPAN" in clauses[0].review_flags
    assert "OCR_UNCERTAIN_SPAN" not in clauses[1].review_flags
    assert clauses[0].clause_id != clauses[1].clause_id


class FakeModels:
    def __init__(self, payload: dict):
        self.payload = payload
        self.calls = []

    def count_tokens(self, **kwargs):
        self.calls.append(("count", kwargs))
        return SimpleNamespace(total_tokens=40)

    def generate_content(self, **kwargs):
        self.calls.append(("generate", kwargs))
        return SimpleNamespace(
            text=json.dumps(self.payload),
            usage_metadata=SimpleNamespace(prompt_token_count=40, candidates_token_count=25),
        )


def clause(text: str = "Bên thuê mất toàn bộ tiền cọc khi chấm dứt hợp đồng.") -> ContractClause:
    return ContractClause(
        clause_id="clause-1", contract_id=uuid4(), source_text=text, page_number=1,
        block_index=0, start_offset=0, end_offset=len(text), clause_type="deposit",
        legal_issues=["deposit"], review_flags=[],
    )


def test_generator_uses_structured_output_and_tracks_cost_inputs():
    models = FakeModels({
        "status": "ready", "legal_issues": ["deposit"],
        "queries": ["Khi nào tài sản đặt cọc được hoàn trả cho bên thuê?",
                    "Các ngoại lệ và nghĩa vụ liên quan đến việc giữ tiền cọc là gì?"],
    })
    operations = []
    generator = GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="test", model="configured-model"),
        client=SimpleNamespace(models=models), on_request=operations.append,
    )
    result = generator.generate(clause())
    assert result.status == "ready" and result.clause_id == "clause-1"
    assert len(result.queries) == 2 and result.request_count == 2
    assert result.input_tokens == 40 and result.output_tokens == 25
    assert operations == ["legal_query_count_tokens", "legal_query_generation"]
    assert [name for name, _ in models.calls] == ["count", "generate"]
    assert models.calls[1][1]["config"].max_output_tokens == 384


def test_generator_fails_closed_on_unverified_identifiers_and_ocr_uncertainty():
    models = FakeModels({
        "status": "ready", "legal_issues": ["deposit"],
        "queries": ["Điều 328 Bộ luật Dân sự áp dụng như thế nào?"],
    })
    generator = GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="test", model="configured-model"),
        client=SimpleNamespace(models=models),
    )
    with pytest.raises(QueryGenerationError, match="unverified_legal_identifier"):
        generator.generate(clause())
    unknown = clause().model_copy(update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    result = generator.generate(unknown)
    assert result.status == "uncertain" and not result.queries
    assert len(models.calls) == 2


def test_generator_budget_and_unknown_issue_do_not_retrieve():
    models = FakeModels({
        "status": "ready", "legal_issues": ["other"],
        "queries": ["Những nghĩa vụ nào có thể liên quan đến điều khoản này?"],
    })
    limited = GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="test", model="configured-model", max_input_tokens=30),
        client=SimpleNamespace(models=models),
    )
    over_budget = limited.generate(clause())
    assert over_budget.status == "insufficient_context" and over_budget.request_count == 1
    assert [name for name, _ in models.calls] == ["count"]
    normal = GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="test", model="configured-model"),
        client=SimpleNamespace(models=models),
    )
    unknown = normal.generate(clause())
    assert unknown.status == "uncertain" and not unknown.queries
    assert "LEGAL_ISSUE_UNCLEAR" in unknown.review_flags


def test_pipeline_preserves_clause_query_and_retrieval_boundaries():
    source = extraction("Bên thuê được tự ý giữ tiền cọc khi chấm dứt hợp đồng.")

    class Generator:
        def generate(self, item):
            return LegalQueryGeneration(
                clause_id=item.clause_id, status="ready", legal_issues=["deposit"],
                queries=[LegalQuery(text="Khi nào tài sản đặt cọc được hoàn trả?")],
            )

    class Retrieval:
        def __init__(self):
            self.queries = []

        def retrieve(self, query):
            self.queries.append(query)
            return []

        def expand(self, candidates):
            assert candidates == []
            return []

    retrieval = Retrieval()
    result = ContractLegalRetrievalPipeline(
        Generator(), retrieval, use_legacy_generator=True,
    ).run(source)
    assert len(result) == 1 and result[0].clause.source_text in source.text
    assert result[0].generation.clause_id == result[0].clause.clause_id
    assert retrieval.queries == ["Khi nào tài sản đặt cọc được hoàn trả?"]
    assert result[0].query_runs[0].retrieved_candidates == []
    assert result[0].query_runs[0].validated_evidence == []


def test_pipeline_keeps_blocked_candidate_out_of_validated_evidence():
    source = extraction("Bên thuê mất tiền cọc trong mọi trường hợp.")
    candidate = RetrievedCandidate(
        namespace_id="namespace", chunk_id="chunk", document_id="document",
        source_sha256="a" * 64, scope_id="main", scope_category="document",
        amendment_roles=[], branch_ranks={"dense": 1}, rrf_score=1 / 61,
    )
    expanded = ContextExpandedCandidate(
        candidate=candidate, context_sha256="", fragments=[],
        blocked_reason_codes=["REVIEW_REQUIRED"],
    )

    class Generator:
        def generate(self, item):
            return LegalQueryGeneration(
                clause_id=item.clause_id, status="ready", legal_issues=["deposit"],
                queries=[LegalQuery(text="Khi nào tài sản đặt cọc được hoàn trả?")],
            )

    class Retrieval:
        def retrieve(self, _query):
            return [candidate]

        def expand(self, selected):
            assert selected == [candidate]
            return [expanded]

    run = ContractLegalRetrievalPipeline(
        Generator(), Retrieval(), use_legacy_generator=True,
    ).run(source)[0].query_runs[0]
    assert run.retrieved_candidates[0].state == "retrieved_candidate"
    assert run.context_expanded_candidates[0].state == "context_expanded_candidate"
    assert run.validated_evidence == []


def test_clause_extraction_exposes_only_source_text_to_generator():
    samples = [f"Điều {index}. Tiền cọc được hoàn trả theo thỏa thuận {index}."
               for index in range(1, 16)]
    for source_text in samples:
        result = extract_contract_clauses(extraction(source_text))
        assert len(result) == 1 and result[0].source_text == source_text
        assert not hasattr(result[0], "expected_legal_retrieval_queries")
        assert not hasattr(result[0], "relevance")
