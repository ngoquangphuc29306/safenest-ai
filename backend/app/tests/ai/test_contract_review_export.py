"""Offline checks for the private review renderer; never load contract fixtures."""

import json
from pathlib import Path
from uuid import uuid4

from PIL import Image

from app.core.config import GeminiOcrSettings
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    UncertaintySpan,
)
from app.services.contract_legal_retrieval import extract_contract_clauses
from scripts import export_contract_image_review as review_export
from scripts.export_contract_image_review import highlighted, render_review


def test_review_highlights_exact_span_and_escapes_untrusted_ocr_text():
    text = "Điều 1. <script>alert(1)</script> tiền cọc.\nĐiều 2. Sửa chữa."
    start = text.index("tiền")
    span = UncertaintySpan(start_offset=start, end_offset=start + 4, kind="ambiguous")
    extraction = ContractExtractionResult(
        contract_id=uuid4(), method="ocr", input_quality="degraded",
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(
            text=text, uncertainty_spans=[span],
        )])],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
    )
    clauses = extract_contract_clauses(extraction)
    page = render_review(extraction, clauses, "0123456789abcdef")

    assert len(clauses) == 2
    assert "<mark title=\"OCR chưa chắc chắn\">tiền</mark>" in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<script>alert(1)</script>" not in page
    assert page.count('class="card"') == 2
    assert 'src="../1.0.jpg"' in page
    assert "URL.createObjectURL" in page and "review_decisions.json" in page
    assert "query_generation_eligible" not in page  # Review status is rendered, not inferred by JS.


def test_highlight_handles_overlapping_spans_without_changing_text():
    spans = [
        UncertaintySpan(start_offset=1, end_offset=4, kind="ambiguous"),
        UncertaintySpan(start_offset=3, end_offset=5, kind="illegible"),
    ]
    assert highlighted("a<b>c", spans) == (
        'a<mark title="OCR chưa chắc chắn">&lt;b</mark>'
        '<mark title="OCR chưa chắc chắn">&gt;</mark>'
        '<mark title="OCR chưa chắc chắn">c</mark>'
    )


def test_export_creates_private_review_files_without_copying_source_image(tmp_path: Path, monkeypatch):
    image = tmp_path / "1.0.jpg"
    Image.new("RGB", (4, 4), "white").save(image, format="JPEG")
    text = "Điều 1. Tiền cọc.\nĐiều 2. Sửa chữa."
    extraction = ContractExtractionResult(
        contract_id=uuid4(), method="ocr", input_quality="acceptable",
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(text=text)])],
        metadata=ExtractionMetadata(provider="gemini", attempts=1, latency_ms=1),
    )

    class FakeRouter:
        def __init__(self, *_):
            pass

        def extract(self, _, path, mime_type):
            assert path == image and mime_type == "image/jpeg"
            return extraction

    monkeypatch.setattr(review_export, "SOURCE_IMAGE", image)
    monkeypatch.setattr(review_export, "OUTPUT", tmp_path / "review_output")
    monkeypatch.setattr(review_export, "ExtractionRouter", FakeRouter)
    monkeypatch.setattr(review_export, "load_dotenv", lambda *_: None)
    monkeypatch.setattr(review_export.GeminiOcrSettings, "from_env", lambda: GeminiOcrSettings(
        api_key="fake", model="fake",
    ))
    metadata = review_export.export()
    output = tmp_path / "review_output"
    payload = json.loads((output / "clauses.json").read_text(encoding="utf-8"))
    page = (output / "review.html").read_text(encoding="utf-8")

    assert metadata["fragments"] == 2
    assert (output / "ocr_output.txt").read_text(encoding="utf-8") == text
    assert [item["source_text"] for item in payload["fragments"]] == [
        "Điều 1. Tiền cọc.", "Điều 2. Sửa chữa.",
    ]
    assert payload["run_id"] == metadata["run_id"]
    assert 'src="../1.0.jpg"' in page
    assert sorted(item.name for item in output.iterdir()) == [
        "clauses.json", "ocr_output.txt", "review.html",
    ]
