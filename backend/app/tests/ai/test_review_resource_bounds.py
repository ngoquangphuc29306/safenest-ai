"""W1-T1: a review bounds its OCR cost and memory BEFORE any page is rasterized or sent to Gemini.

Upload validation accepts up to 500 PDF pages and any page size (it never renders). A review OCRs every page of an image-only PDF at 2x, one paid
Gemini call per page, on a 512 MiB / 0.1 CPU instance. So the review path has its own, much smaller budget: a page count and a rendered-pixel
budget per page, checked from the PDF structure only. The limits are module constants (not environment variables), so the parent/child
configuration contract is unchanged; they are PROPOSED defaults awaiting the owner's confirmation (plan §6.1).
All documents here are synthetic and blank.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import fitz
import pytest

from app.integrations.ai.adapter import AnalysisContext
from app.integrations.ai.extraction_adapter import ExtractionReviewAdapter
from app.integrations.ai.gemini_ocr import OcrPageResponse
from app.schemas.extractions import ExtractedBlock, GeminiPageCandidate
from app.schemas.reviews import InputQualityEnum
from app.services.extractions import (
    REVIEW_MAX_OCR_PAGES,
    REVIEW_MAX_PAGE_PIXELS,
    DigitalPdfExtractor,
    DocumentExtractionError,
    ExtractionOrchestrator,
    ExtractionRouter,
)

A4 = (595, 842)
A3 = (842, 1191)
RENDER_SCALE = 2          # DigitalPdfExtractor.render_pages renders at 2x


class CountingProvider:
    def __init__(self):
        self.calls = []

    def extract_page(self, path: Path, mime_type: str) -> OcrPageResponse:
        self.calls.append(path.name)
        return OcrPageResponse(GeminiPageCandidate(blocks=[ExtractedBlock(text="Văn bản hợp đồng tổng hợp")]), None, attempts=1)


def blank_pdf(path: Path, pages: int, size=A4) -> Path:
    document = fitz.open()
    for _ in range(pages):
        document.new_page(width=size[0], height=size[1])
    document.save(path)
    document.close()
    return path


@pytest.fixture
def no_raster(monkeypatch):
    """Any rasterization after a rejection is a failure: the guard must act on the PDF structure alone."""
    calls = []
    original = fitz.Page.get_pixmap

    def spy(self, *args, **kwargs):
        calls.append(self.number)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(fitz.Page, "get_pixmap", spy)
    return calls


def router(provider):
    return ExtractionRouter(DigitalPdfExtractor(min_characters_per_page=40), provider)


def test_the_proposed_limits_are_far_below_what_upload_validation_accepts():
    assert 2 <= REVIEW_MAX_OCR_PAGES <= 10                      # the owner's staging PDF has 2 pages; upload accepts up to 500
    a3 = (A3[0] * RENDER_SCALE) * (A3[1] * RENDER_SCALE)
    assert a3 <= REVIEW_MAX_PAGE_PIXELS <= 20_000_000           # A3 scans still fit; never above the image-upload pixel limit


@pytest.mark.parametrize("pages", [1, 2, REVIEW_MAX_OCR_PAGES])
def test_documents_within_the_budget_are_ocr_ed_page_by_page(tmp_path, pages, no_raster):
    provider = CountingProvider()
    result = router(provider).extract(uuid4(), blank_pdf(tmp_path / "ok.pdf", pages), "application/pdf")
    assert len(provider.calls) == pages and len(result.pages) == pages and len(no_raster) == pages


@pytest.mark.parametrize("pages", [REVIEW_MAX_OCR_PAGES + 1, 40, 500])
def test_too_many_pages_are_rejected_before_any_rendering_or_provider_call(tmp_path, pages, no_raster):
    provider = CountingProvider()
    source = blank_pdf(tmp_path / "many.pdf", pages)
    assert source.stat().st_size < 2 * 1024 * 1024               # small in bytes: byte limits alone cannot catch it
    with pytest.raises(DocumentExtractionError) as caught:
        router(provider).extract(uuid4(), source, "application/pdf")
    assert caught.value.category == "document_exceeds_review_limits"
    assert provider.calls == [] and no_raster == []
    assert str(caught.value) == "document_exceeds_review_limits"  # a stable code, never a path, name or text


@pytest.mark.parametrize("size", [(14400, 14400), (5000, 5000), (2000, 800), (200, 8000)])   # all above 6 Mpx once rendered at 2x
def test_an_oversized_page_is_rejected_before_it_is_rasterized(tmp_path, size, no_raster):
    provider = CountingProvider()
    with pytest.raises(DocumentExtractionError) as caught:
        router(provider).extract(uuid4(), blank_pdf(tmp_path / "huge.pdf", 1, size), "application/pdf")
    assert caught.value.category == "document_exceeds_review_limits"
    assert provider.calls == [] and no_raster == []


@pytest.mark.parametrize("size", [A4, A3, (2000, 700), (140, 10000)])   # the last two are extreme but just under the pixel budget
def test_pages_up_to_the_pixel_budget_are_accepted(tmp_path, size, no_raster):
    assert (size[0] * RENDER_SCALE) * (size[1] * RENDER_SCALE) <= REVIEW_MAX_PAGE_PIXELS
    provider = CountingProvider()
    assert len(router(provider).extract(uuid4(), blank_pdf(tmp_path / "wide.pdf", 1, size), "application/pdf").pages) == 1


def test_one_oversized_page_among_normal_pages_rejects_the_whole_document_before_any_rendering(tmp_path, no_raster):
    document = fitz.open()
    document.new_page(width=A4[0], height=A4[1])
    document.new_page(width=14400, height=14400)
    path = tmp_path / "mixed.pdf"
    document.save(path)
    document.close()
    provider = CountingProvider()
    with pytest.raises(DocumentExtractionError):
        router(provider).extract(uuid4(), path, "application/pdf")
    assert provider.calls == [] and no_raster == []              # page 1 was not rendered either: no partial paid work


def test_a_rotated_page_is_measured_as_displayed(tmp_path, no_raster):
    document = fitz.open()
    page = document.new_page(width=A4[0], height=A4[1])
    page.set_rotation(90)
    path = tmp_path / "rotated.pdf"
    document.save(path)
    document.close()
    provider = CountingProvider()
    assert len(router(provider).extract(uuid4(), path, "application/pdf").pages) == 1


def test_a_malformed_pdf_is_unreadable_and_makes_no_provider_call(tmp_path, no_raster):
    provider = CountingProvider()
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF")
    with pytest.raises(DocumentExtractionError) as caught:
        router(provider).extract(uuid4(), broken, "application/pdf")
    assert caught.value.category == "document_unreadable" and provider.calls == [] and no_raster == []


def test_an_encrypted_pdf_is_unreadable_and_makes_no_provider_call(tmp_path, no_raster):
    document = fitz.open()
    document.new_page()
    path = tmp_path / "locked.pdf"
    document.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-pw", user_pw="user-pw")
    document.close()
    provider = CountingProvider()
    with pytest.raises(DocumentExtractionError) as caught:
        router(provider).extract(uuid4(), path, "application/pdf")
    assert caught.value.category == "document_unreadable" and provider.calls == [] and no_raster == []


def test_a_document_with_a_text_layer_is_not_subject_to_the_ocr_page_budget(tmp_path, no_raster):
    """The budget protects PAID OCR and rasterization. A text PDF is read by PyMuPDF only (the clause limit bounds the review)."""
    document = fitz.open()
    for index in range(REVIEW_MAX_OCR_PAGES + 3):
        page = document.new_page()
        page.insert_text((72, 72), f"Điều {index + 1}. Nội dung hợp đồng văn bản có lớp chữ rõ ràng và đủ dài.")
    path = tmp_path / "text.pdf"
    document.save(path)
    document.close()
    provider = CountingProvider()
    result = router(provider).extract(uuid4(), path, "application/pdf")
    assert len(result.pages) == REVIEW_MAX_OCR_PAGES + 3 and provider.calls == [] and no_raster == []


# ---- through the review adapter: a safe, existing outcome and no paid work ---------------------------------------------------------
def adapter_for(provider):
    def must_not_run(*args, **kwargs):
        raise AssertionError("no candidate may be generated for a rejected document")

    return ExtractionReviewAdapter(lambda: ExtractionOrchestrator(router(provider)), must_not_run)


def context_for(tmp_path: Path, source: Path) -> AnalysisContext:
    work = tmp_path / "work"
    work.mkdir()
    return AnalysisContext(uuid4(), uuid4(), "demo", source.read_bytes(), "application/pdf", 5, str(work))


def test_the_review_adapter_turns_a_rejected_document_into_the_existing_unreadable_outcome(tmp_path, no_raster):
    provider = CountingProvider()
    source = blank_pdf(tmp_path / "many.pdf", REVIEW_MAX_OCR_PAGES + 1)
    output = adapter_for(provider).analyze(context_for(tmp_path, source))
    assert output.evidence.input_quality == InputQualityEnum.UNREADABLE and output.candidate == {}
    assert provider.calls == [] and no_raster == []


def test_the_review_adapter_still_processes_a_normal_two_page_document(tmp_path):
    provider = CountingProvider()
    source = blank_pdf(tmp_path / "two.pdf", 2)
    with pytest.raises(AssertionError, match="no candidate may be generated"):
        adapter_for(provider).analyze(context_for(tmp_path, source))   # reached candidate generation: both pages were OCR-ed first
    assert len(provider.calls) == 2
