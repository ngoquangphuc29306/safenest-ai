"""Source-grounded legal reasoning without provider calls."""

from uuid import uuid4

from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from app.services.legal_reasoning_mvp import reason_from_contract


def test_reasoning_uses_exact_second_page_offsets_and_source_hash():
    first = ClauseSourceSegment(
        page_number=1, block_index=0, start_offset=5, end_offset=17,
        source_text="Điều 6. Cọc.", source_sha256="a" * 64,
    )
    second = ClauseSourceSegment(
        page_number=2, block_index=3, start_offset=12, end_offset=31,
        source_text="Tiền đặt cọc sẽ trả", source_sha256="b" * 64,
    )
    clause = ContractClause(
        clause_id="clause-6", contract_id=uuid4(),
        source_text=f"{first.source_text}\n{second.source_text}",
        page_number=first.page_number, block_index=first.block_index,
        start_offset=first.start_offset, end_offset=first.end_offset,
        clause_type="article", legal_issues=[], review_flags=[],
        source_segments=[first, second],
    )

    risks, explanation, questions = reason_from_contract(
        clause, ["deposit"], {"deposit": ("Tiền đặt cọc",)},
        {"deposit": ("Cần làm rõ cách hoàn cọc.", ("Khi nào hoàn cọc?",))},
    )

    assert explanation == "Cần làm rõ cách hoàn cọc."
    assert questions == ["Khi nào hoàn cọc?"]
    assert len(risks) == 1
    span = risks[0].source_spans[0]
    assert (span.page_number, span.block_index, span.segment_index) == (2, 3, 1)
    assert (span.start_offset, span.end_offset) == (12, 24)
    assert span.source_text == "Tiền đặt cọc"
    assert span.source_sha256 == "b" * 64


def test_unmatched_suggestion_cannot_create_contract_risk():
    text = "Bên thuê giữ gìn phòng."
    clause = ContractClause(
        clause_id="clause-1", contract_id=uuid4(), source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="paragraph", legal_issues=[], review_flags=[],
    )

    risks, explanation, questions = reason_from_contract(
        clause, ["deposit"], {"deposit": ("tiền đặt cọc",)},
        {"deposit": ("Có rủi ro về cọc.", ("Cọc ở đâu?",))},
    )

    assert risks == []
    assert explanation == ""
    assert questions == []
