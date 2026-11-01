"""Synthetic OCR fixtures only: never load private contract images or call providers."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
)
from app.schemas.contract_legal_queries import ContractClause, LegalQueryGeneration
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    PageSourceProvenance,
    UncertaintySpan,
)
from app.services.contract_legal_retrieval import (
    ContractLegalRetrievalPipeline,
    extract_contract_clauses,
)


@pytest.fixture
def make_extraction():
    def build(text, uncertain=(), *, pages=None, degraded=None, contract_id=None, assembly_flags=()):
        spans = [UncertaintySpan(start_offset=start, end_offset=end, kind="ambiguous")
                 for start, end in uncertain]
        return ContractExtractionResult(
            contract_id=contract_id or uuid4(), method="ocr",
            input_quality="degraded" if (bool(spans) if degraded is None else degraded) else "acceptable",
            pages=pages or [ExtractedPage(page_number=1, blocks=[ExtractedBlock(
                text=text, uncertainty_spans=spans,
            )])],
            metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
            assembly_review_flags=list(assembly_flags),
        )
    return build


def assert_provenance(extraction, clauses):
    pages = {page.page_number: page for page in extraction.pages}
    locations = []
    for clause in clauses:
        block = pages[clause.page_number].blocks[clause.block_index]
        assert clause.source_text == block.text[clause.start_offset:clause.end_offset]
        locations.append((clause.page_number, clause.block_index, clause.start_offset))
        expected = [
            (max(span.start_offset, clause.start_offset) - clause.start_offset,
             min(span.end_offset, clause.end_offset) - clause.start_offset, span.kind)
            for span in block.uncertainty_spans
            if span.start_offset < clause.end_offset and span.end_offset > clause.start_offset
        ]
        assert [(span.start_offset, span.end_offset, span.kind) for span in clause.uncertainty_spans] == expected
    assert locations == sorted(locations)
    assert len({clause.clause_id for clause in clauses}) == len(clauses)


class CountingModels:
    def __init__(self):
        self.calls = []
        self.prompts = []

    def count_tokens(self, **kwargs):
        self.calls.append("count")
        return SimpleNamespace(total_tokens=50)

    def generate_content(self, **kwargs):
        self.calls.append("generate")
        self.prompts.append(kwargs["contents"])
        return SimpleNamespace(
            text='{"status":"ready","legal_issues":["repair"],'
                 '"queries":["Nghĩa vụ sửa chữa nhà cho thuê được xác định thế nào?"]}',
            usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=25),
        )


def generator(models):
    return GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings(api_key="fake", model="offline-model"),
        client=SimpleNamespace(models=models),
    )


def test_articles_localize_uncertainty_and_only_safe_clauses_generate(make_extraction):
    text = ("  Điều 1. Tiền đặt cọc\r\nBên thuê đặt cọc 2.000.000 đồng.\r\n"
            "Điều 2: Sửa chữa\r\nBên cho thuê sửa chữa mái nhà.\r\n"
            "Điều 3. Tiền nước\r\nTiền nước thanh toán theo hóa đơn.  ")
    offset = text.index("2.000.000")
    extraction = make_extraction(text, [(offset, offset + 1)])
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 3
    assert [clause.segmentation_method for clause in clauses] == ["article_heading"] * 3
    assert [bool(clause.query_generation_blockers) for clause in clauses] == [True, False, False]
    assert all("EXTRACTION_DEGRADED" in clause.review_flags for clause in clauses)
    assert_provenance(extraction, clauses)
    models = CountingModels()
    results = [generator(models).generate(clause) for clause in clauses]
    assert [result.status for result in results] == ["uncertain", "ready", "ready"]
    assert models.calls == ["count", "generate"] * 2


def test_preamble_in_same_block_is_excluded_without_poisoning_first_article(make_extraction):
    text = ("HỢP ĐỒNG THUÊ PHÒNG\nNgười ký: [illegible]\n\n"
            "Điều 1. Tiền cọc\nBên thuê đặt cọc theo thỏa thuận.\n"
            "Điều 2. Sửa chữa\nBên cho thuê sửa chữa mái nhà.")
    marker = text.index("[illegible]")
    extraction = make_extraction(text, [(marker, marker + len("[illegible]"))])

    clauses = extract_contract_clauses(extraction)

    assert len(clauses) == 2
    assert [clause.segmentation_method for clause in clauses] == ["article_heading"] * 2
    assert [clause.start_offset for clause in clauses] == [text.index("Điều 1"), text.index("Điều 2")]
    assert all(not clause.uncertainty_spans for clause in clauses)
    assert all(not clause.query_generation_blockers for clause in clauses)
    assert_provenance(extraction, clauses)


def test_preamble_across_blocks_and_pages_never_reaches_generator(make_extraction):
    preamble = "Người ký: [illegible]"
    marker = preamble.index("[illegible]")
    pages = [
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text="HỢP ĐỒNG THUÊ PHÒNG")]),
        ExtractedPage(page_number=2, blocks=[
            ExtractedBlock(text=preamble, uncertainty_spans=[
                UncertaintySpan(start_offset=marker, end_offset=marker + len("[illegible]"), kind="ambiguous"),
            ]),
            ExtractedBlock(text="Điều 1. Tiền cọc\nBên thuê đặt cọc."),
            ExtractedBlock(text="Điều 2. Sửa chữa\nBên cho thuê sửa chữa."),
        ]),
    ]
    extraction = make_extraction("", pages=pages, degraded=True)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2
    assert [(clause.page_number, clause.block_index, clause.start_offset)
            for clause in clauses] == [(2, 1, 0), (2, 2, 0)]
    assert all(not clause.query_generation_blockers for clause in clauses)
    assert_provenance(extraction, clauses)

    class Generator:
        def __init__(self):
            self.seen = []

        def generate(self, clause):
            self.seen.append(clause.source_text)
            return LegalQueryGeneration(clause_id=clause.clause_id, status="uncertain")

    generator = Generator()
    results = ContractLegalRetrievalPipeline(
        generator, object(), use_legacy_generator=True,
    ).run(extraction)
    assert len(results) == 2
    assert generator.seen == [clause.source_text for clause in clauses]


def test_article_keeps_multiline_exception_and_blank_paragraphs(make_extraction):
    text = ("Điều 1. Bồi thường\nBên thuê bồi thường thiệt hại.\n\n"
            "Trừ trường hợp thiệt hại do bên cho thuê gây ra.\n"
            "Điều 2. Sửa chữa\nBên cho thuê sửa chữa mái nhà.")
    extraction = make_extraction(text)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2
    assert "Trừ trường hợp" in clauses[0].source_text
    assert not any(clause.query_generation_blockers for clause in clauses)
    assert_provenance(extraction, clauses)


def test_uncertainty_in_discarded_separator_blocks_both_neighbors(make_extraction):
    text = "Bên thuê trả tiền thuê đúng hạn.\n\nBên cho thuê sửa chữa mái nhà."
    start = text.index("\n\n")
    extraction = make_extraction(text, [(start, start + 2)])
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2
    assert all(not clause.uncertainty_spans for clause in clauses)
    assert all("CLAUSE_BOUNDARY_UNCERTAIN" in clause.query_generation_blockers for clause in clauses)
    models = CountingModels()
    assert all(generator(models).generate(clause).status == "uncertain" for clause in clauses)
    assert models.calls == []
    assert_provenance(extraction, clauses)


def test_uncertain_heading_blocks_both_sides_without_poisoning_next_article(make_extraction):
    text = "Điều 1. Tiền cọc.\nĐiều 2. Sửa chữa.\nĐiều 3. Tiền nước."
    start = text.index("Điều 2") + 5
    extraction = make_extraction(text, [(start, start + 1)])
    clauses = extract_contract_clauses(extraction)
    assert [bool(clause.query_generation_blockers) for clause in clauses] == [True, True, False]
    assert_provenance(extraction, clauses)


@pytest.mark.parametrize("text", [
    "Điều : Tiền cọc\nBên thuê đặt cọc theo thỏa thuận.",
    "Điều [illegible]. Tiền cọc\nBên thuê đặt cọc theo thỏa thuận.",
    "1. Bên thuê đặt cọc theo thỏa thuận.\n2. Bên cho thuê sửa chữa mái nhà.",
])
def test_missing_or_ambiguous_numbering_is_not_invented(make_extraction, text):
    extraction = make_extraction(text)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 1 and clauses[0].source_text == text
    assert clauses[0].segmentation_method == "unresolved"
    assert "CLAUSE_BOUNDARY_UNCERTAIN" in clauses[0].query_generation_blockers


def test_single_wrapped_clause_remains_one_exact_substring(make_extraction):
    text = "  Bên cho thuê có trách nhiệm\nsửa chữa mái nhà khi phát sinh hư hỏng.  "
    extraction = make_extraction(text)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 1 and not clauses[0].query_generation_blockers
    assert clauses[0].segmentation_method == "paragraph"
    assert_provenance(extraction, clauses)


def test_cross_page_clause_fragments_require_review_without_joining(make_extraction):
    pages = [
        ExtractedPage(page_number=4, blocks=[ExtractedBlock(text="Điều 1. Bên thuê phải bồi thường")]),
        ExtractedPage(page_number=5, blocks=[ExtractedBlock(
            text="thiệt hại thực tế, trừ trường hợp bất khả kháng.\nĐiều 2. Bên cho thuê sửa chữa mái nhà.",
        )]),
    ]
    extraction = make_extraction("", pages=pages)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 3
    assert [clause.page_number for clause in clauses] == [4, 5, 5]
    assert all("CLAUSE_CONTINUATION_UNRESOLVED" in clause.query_generation_blockers for clause in clauses[:2])
    assert not clauses[2].query_generation_blockers
    assert_provenance(extraction, clauses)


def test_three_page_contract_joins_only_proven_continuation_and_preserves_segments(make_extraction):
    p1 = "HỢP ĐỒNG\nĐiều 1. Bên thuê có nghĩa vụ thanh toán đúng hạn,"
    p2 = "đồng thời bảo quản tài sản theo Khoản 1."
    p3 = "Điều 2. Bên cho thuê sửa chữa hư hỏng."
    contract_id = uuid4()
    pages = [
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)], provenance=PageSourceProvenance(
            image_reference="private/page-1", source_sha256="a" * 64, content_type="image/jpeg",
            provider="gemini", model="synthetic", prompt_version="gemini-ocr-v1", attempts=1,
        )),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=p2)], provenance=PageSourceProvenance(
            image_reference="private/page-2", source_sha256="b" * 64, content_type="image/jpeg",
            provider="gemini", model="synthetic", prompt_version="gemini-ocr-v1", attempts=1,
        )),
        ExtractedPage(page_number=3, blocks=[ExtractedBlock(text=p3)], provenance=PageSourceProvenance(
            image_reference="private/page-3", source_sha256="c" * 64, content_type="image/jpeg",
            provider="gemini", model="synthetic", prompt_version="gemini-ocr-v1", attempts=1,
        )),
    ]
    extraction = make_extraction("", pages=pages, contract_id=contract_id)

    clauses = extract_contract_clauses(extraction)

    assert len(clauses) == 2
    joined = clauses[0]
    first_start = p1.index("Điều 1")
    assert joined.source_text == p1[first_start:] + "\n" + p2
    assert [(s.page_number, s.block_index, s.start_offset, s.end_offset, s.source_text,
             s.source_sha256, s.image_reference) for s in joined.source_segments] == [
        (1, 0, first_start, len(p1), p1[first_start:], "a" * 64, "private/page-1"),
        (2, 0, 0, len(p2), p2, "b" * 64, "private/page-2"),
    ]
    assert clauses[1].source_text == p3
    assert not any(clause.query_generation_blockers for clause in clauses)
    assert joined.clause_id == extract_contract_clauses(extraction)[0].clause_id

    models = CountingModels()
    generated = generator(models).generate(joined)
    assert generated.status == "ready"
    assert joined.source_text in models.prompts[0]


def test_point_continuation_at_page_top_is_retained_and_joined_after_colon(make_extraction):
    p1 = "Điều 1. Nghĩa vụ của bên thuê. Khoản 1:"
    p2 = "a) Sử dụng phòng đúng mục đích;\nb) Bảo quản tài sản."
    extraction = make_extraction("", pages=[
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)]),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=p2)]),
    ])

    clauses = extract_contract_clauses(extraction)

    assert len(clauses) == 1
    assert clauses[0].source_text == p1 + "\n" + p2
    assert [segment.page_number for segment in clauses[0].source_segments] == [1, 2]
    assert "a) Sử dụng" in clauses[0].source_text and "b) Bảo quản" in clauses[0].source_text
    assert not clauses[0].query_generation_blockers


def test_clause_continuation_across_three_pages_keeps_all_exact_segments(make_extraction):
    p1 = "Điều 1. Bên thuê có nghĩa vụ thanh toán tiền thuê hàng tháng,"
    p2 = "đồng thời bảo quản tài sản và chịu trách nhiệm bồi thường,"
    p3 = "thiệt hại đối với thiết bị của phòng."
    pages = [
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)], provenance=PageSourceProvenance(
            image_reference="private/page-1", source_sha256="a" * 64, content_type="image/jpeg",
        )),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=p2)], provenance=PageSourceProvenance(
            image_reference="private/page-2", source_sha256="b" * 64, content_type="image/jpeg",
        )),
        ExtractedPage(page_number=3, blocks=[ExtractedBlock(text=p3)], provenance=PageSourceProvenance(
            image_reference="private/page-3", source_sha256="c" * 64, content_type="image/jpeg",
        )),
    ]

    clauses = extract_contract_clauses(make_extraction("", pages=pages))

    assert len(clauses) == 1
    assert clauses[0].source_text == "\n".join((p1, p2, p3))
    assert [(segment.page_number, segment.start_offset, segment.end_offset, segment.source_text,
             segment.source_sha256, segment.image_reference)
            for segment in clauses[0].source_segments] == [
        (1, 0, len(p1), p1, "a" * 64, "private/page-1"),
        (2, 0, len(p2), p2, "b" * 64, "private/page-2"),
        (3, 0, len(p3), p3, "c" * 64, "private/page-3"),
    ]
    assert not clauses[0].query_generation_blockers


def test_article_heading_at_next_page_top_is_never_joined_or_dropped(make_extraction):
    p1 = "Điều 1. Bên thuê thanh toán đúng hạn,"
    p2 = "Điều 2. Bên cho thuê sửa chữa hư hỏng."
    extraction = make_extraction("", pages=[
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)]),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=p2)]),
    ])

    clauses = extract_contract_clauses(extraction)

    assert [clause.source_text for clause in clauses] == [p1, p2]
    assert all(not clause.query_generation_blockers for clause in clauses)


def test_article_heading_at_page_end_joins_its_body_on_next_page(make_extraction):
    p1 = "Phần I\nĐiều 2. Quyền và nghĩa vụ của các bên"
    p2 = "Bên thuê thanh toán tiền thuê đúng hạn.\nĐiều 3. Bảo quản tài sản."
    contract_id = uuid4()
    pages = [
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)], provenance=PageSourceProvenance(
            image_reference="private/page-1", source_sha256="d" * 64,
            content_type="image/jpeg", provider="gemini", model="synthetic",
            prompt_version="gemini-ocr-v1", attempts=1,
        )),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=p2)], provenance=PageSourceProvenance(
            image_reference="private/page-2", source_sha256="e" * 64,
            content_type="image/jpeg", provider="gemini", model="synthetic",
            prompt_version="gemini-ocr-v1", attempts=1,
        )),
    ]

    clauses = extract_contract_clauses(make_extraction("", pages=pages, contract_id=contract_id))

    assert len(clauses) == 2
    article_two, article_three = clauses
    heading_start = p1.index("Điều 2")
    assert article_two.source_text == p1[heading_start:] + "\n" + p2.split("\n")[0]
    assert [
        (segment.page_number, segment.block_index, segment.start_offset, segment.end_offset,
         segment.source_sha256, segment.image_reference)
        for segment in article_two.source_segments
    ] == [
        (1, 0, heading_start, len(p1), "d" * 64, "private/page-1"),
        (2, 0, 0, len("Bên thuê thanh toán tiền thuê đúng hạn."), "e" * 64, "private/page-2"),
    ]
    assert article_three.source_text == "Điều 3. Bảo quản tài sản."
    assert article_two.clause_id == extract_contract_clauses(
        make_extraction("", pages=pages, contract_id=contract_id)
    )[0].clause_id
    assert not article_two.query_generation_blockers


def test_heading_continuation_retains_ocr_uncertainty_in_joined_body(make_extraction):
    p1 = "Điều 2. Quyền và nghĩa vụ"
    p2 = "Bên thuê thanh toán đúng hạn."
    uncertain = UncertaintySpan(start_offset=6, end_offset=11, kind="ambiguous")
    extraction = make_extraction("", pages=[
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)]),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(
            text=p2, uncertainty_spans=[uncertain],
        )]),
    ])

    clauses = extract_contract_clauses(extraction)

    assert len(clauses) == 1
    assert clauses[0].source_text == p1 + "\n" + p2
    assert clauses[0].uncertainty_spans[0].start_offset == len(p1) + 1 + 6
    assert "OCR_UNCERTAIN_SPAN" in clauses[0].query_generation_blockers


def test_boundary_uncertainty_blocks_cross_page_join_and_query_generation(make_extraction):
    p1 = "Điều 1. Bên thuê thanh toán đúng hạn,"
    p2 = "đồng thời bảo quản tài sản."
    uncertainty_start = len(p1) - 1
    extraction = make_extraction("", pages=[
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1, uncertainty_spans=[
            UncertaintySpan(start_offset=uncertainty_start, end_offset=len(p1), kind="ambiguous"),
        ])]),
        ExtractedPage(page_number=2, blocks=[ExtractedBlock(text=p2)]),
    ])
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2
    assert all("CLAUSE_CONTINUATION_UNRESOLVED" in c.query_generation_blockers for c in clauses)
    assert "OCR_UNCERTAIN_SPAN" in clauses[0].query_generation_blockers

    class MustNotRun:
        def generate(self, _):
            pytest.fail("uncertain page boundary reached query generation")

    result = ContractLegalRetrievalPipeline(MustNotRun(), object()).run(extraction)
    assert all(run.generation.status == "uncertain" for run in result)


def test_missing_page_blocks_auto_join_and_entire_document_query_gate(make_extraction):
    p1 = "Điều 1. Bên thuê thanh toán đúng hạn,"
    p3 = "đồng thời bảo quản tài sản."
    extraction = make_extraction("", pages=[
        ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=p1)]),
        ExtractedPage(page_number=3, blocks=[ExtractedBlock(text=p3)]),
    ], assembly_flags=["PAGE_COVERAGE_INCOMPLETE"])

    clauses = extract_contract_clauses(extraction)

    assert len(clauses) == 2
    assert all("PAGE_COVERAGE_INCOMPLETE" in c.query_generation_blockers for c in clauses)
    assert all("CLAUSE_CONTINUATION_UNRESOLVED" in c.query_generation_blockers for c in clauses)


@pytest.mark.parametrize("critical", ["2.000.000 đồng", "30 ngày", "Bên thuê", "không", "bồi thường"])
def test_even_one_uncertain_character_in_critical_text_blocks_only_that_article(make_extraction, critical):
    text = f"Điều 1. {critical} theo nội dung hợp đồng.\nĐiều 2. Bên cho thuê sửa chữa mái nhà."
    start = text.index(critical)
    extraction = make_extraction(text, [(start, start + 1)])
    clauses = extract_contract_clauses(extraction)
    assert [bool(clause.query_generation_blockers) for clause in clauses] == [True, False]
    assert clauses[0].uncertainty_spans[0].end_offset - clauses[0].uncertainty_spans[0].start_offset == 1
    assert_provenance(extraction, clauses)


def test_missing_text_without_provider_span_still_requires_review(make_extraction):
    clause = extract_contract_clauses(make_extraction("Bên thuê trả [illegible] đồng mỗi tháng."))[0]
    assert "OCR_UNCERTAINTY_UNLOCATED" in clause.query_generation_blockers


def test_located_illegible_marker_keeps_span_instead_of_claiming_unlocated_uncertainty(make_extraction):
    text = "Bên thuê trả [illegible] đồng mỗi tháng."
    start = text.index("[illegible]")
    clause = extract_contract_clauses(make_extraction(text, [(start, start + len("[illegible]"))]))[0]
    assert clause.query_generation_blockers == ["OCR_UNCERTAIN_SPAN"]


def test_standalone_unknown_separator_blocks_adjacent_paragraphs(make_extraction):
    text = "Bên thuê trả tiền thuê.\n\n[illegible]\n\nBên cho thuê sửa chữa mái nhà."
    clauses = extract_contract_clauses(make_extraction(text))
    assert len(clauses) == 3
    assert all("CLAUSE_BOUNDARY_UNCERTAIN" in clause.query_generation_blockers for clause in clauses)


def test_crossing_span_is_clipped_into_each_clause(make_extraction):
    text = "Bên thuê trả tiền thuê.\n\nBên cho thuê sửa chữa mái nhà."
    boundary = text.index("\n\n")
    extraction = make_extraction(text, [(boundary - 2, boundary + 5)])
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2 and all(clause.uncertainty_spans for clause in clauses)
    assert_provenance(extraction, clauses)


def test_pipeline_does_not_call_injected_generator_for_unsafe_input(make_extraction):
    class MustNotRun:
        def generate(self, _):
            pytest.fail("unsafe clause reached generator")

    results = ContractLegalRetrievalPipeline(MustNotRun(), object()).run(
        make_extraction("Điều : Bên thuê trả tiền cọc."),
    )
    assert results[0].generation.status == "uncertain" and results[0].query_runs == []


def test_clause_dto_checks_offsets_and_uncertainty_without_relying_on_flags(make_extraction):
    text = "Bên thuê trả tiền cọc."
    clause = extract_contract_clauses(make_extraction(text, [(1, 2)]))[0]
    payload = clause.model_dump()
    payload["review_flags"] = []
    assert "OCR_UNCERTAIN_SPAN" in ContractClause.model_validate(payload).query_generation_blockers
    payload["end_offset"] += 1
    with pytest.raises(ValidationError):
        ContractClause.model_validate(payload)


def test_unlocated_degraded_quality_fails_closed(make_extraction):
    clause = extract_contract_clauses(make_extraction("Bên thuê trả tiền cọc.", degraded=True))[0]
    assert "OCR_UNCERTAINTY_UNLOCATED" in clause.query_generation_blockers


def test_separate_blocks_do_not_hide_unresolved_continuation(make_extraction):
    pages = [ExtractedPage(page_number=1, blocks=[
        ExtractedBlock(text="Điều 1. Bên thuê phải bồi thường thiệt hại."),
        ExtractedBlock(text="Trừ trường hợp thiệt hại do bên cho thuê gây ra."),
    ])]
    extraction = make_extraction("", pages=pages)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2
    assert all("CLAUSE_CONTINUATION_UNRESOLVED" in clause.query_generation_blockers for clause in clauses)
    assert_provenance(extraction, clauses)


def test_clean_heading_on_next_page_is_a_reliable_boundary(make_extraction):
    pages = [ExtractedPage(page_number=i, blocks=[ExtractedBlock(text=f"Điều {i}. Bên thuê trả tiền thuê.")])
             for i in (1, 2)]
    extraction = make_extraction("", pages=pages)
    clauses = extract_contract_clauses(extraction)
    assert len(clauses) == 2 and not any(clause.query_generation_blockers for clause in clauses)
    assert_provenance(extraction, clauses)


def test_numbering_gap_requires_review_without_inventing_a_missing_article(make_extraction):
    clauses = extract_contract_clauses(make_extraction("Điều 1. Tiền thuê.\nĐiều 3. Sửa chữa."))
    assert len(clauses) == 2
    assert all("CLAUSE_NUMBER_SEQUENCE_REVIEW" in clause.query_generation_blockers for clause in clauses)


def test_invalid_page_order_fails_closed(make_extraction):
    pages = [ExtractedPage(page_number=i, blocks=[ExtractedBlock(text="Bên thuê trả tiền thuê.")])
             for i in (2, 1)]
    with pytest.raises(ValueError, match="extraction page order invalid"):
        extract_contract_clauses(make_extraction("", pages=pages))
