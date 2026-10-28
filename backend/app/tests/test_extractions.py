from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import fitz
import pytest
from pydantic import ValidationError

from app.core.config import GeminiOcrSettings
from app.integrations.ai.gemini_ocr import (
    GeminiVisionOcrProvider,
    OcrPageResponse,
    OcrProviderError,
)
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    GeminiPageCandidate,
    InputQuality,
    UncertaintyKind,
    UncertaintySpan,
)
from app.services.extractions import (
    ContractExtractionService,
    DigitalPdfExtractor,
    DocumentExtractionError,
    ExtractionRouter,
)


class FakeVisionProvider:
    def __init__(self, candidate: GeminiPageCandidate | None = None) -> None:
        self.calls: list[tuple[Path, str]] = []
        self.candidate = candidate or GeminiPageCandidate(blocks=[ExtractedBlock(text="Văn bản hợp đồng")])

    def extract_page(self, path: Path, mime_type: str) -> OcrPageResponse:
        self.calls.append((path, mime_type))
        return OcrPageResponse(self.candidate, None, attempts=1)


def pdf_with_text(path: Path, text: str) -> None:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    document.save(path)
    document.close()


def test_selectable_pdf_uses_pymupdf_without_gemini(tmp_path: Path):
    source = tmp_path / "contract.pdf"
    pdf_with_text(source, "Hợp đồng thuê phòng. Giá thuê hằng tháng là 3.000.000 đồng.")
    provider = FakeVisionProvider()
    router = ExtractionRouter(DigitalPdfExtractor(min_characters_per_page=10), provider)

    result = router.extract(uuid4(), source, "application/pdf")

    assert result.method is ExtractionMethod.PDF_TEXT
    assert result.input_quality is InputQuality.ACCEPTABLE
    assert provider.calls == []
    assert "3.000.000" in result.text


def test_sparse_pdf_falls_back_to_page_level_gemini(tmp_path: Path):
    source = tmp_path / "scan.pdf"
    pdf_with_text(source, "")
    provider = FakeVisionProvider(
        GeminiPageCandidate(
            blocks=[
                ExtractedBlock(
                    text="Tiền cọc [illegible] đồng",
                    uncertainty_spans=[
                        UncertaintySpan(
                            start_offset=10,
                            end_offset=22,
                            kind=UncertaintyKind.ILLEGIBLE,
                        )
                    ],
                )
            ]
        )
    )
    router = ExtractionRouter(DigitalPdfExtractor(min_characters_per_page=10), provider)

    result = router.extract(uuid4(), source, "application/pdf")

    assert result.method is ExtractionMethod.OCR
    assert result.input_quality is InputQuality.DEGRADED
    assert [page.page_number for page in result.pages] == [1]
    assert provider.calls[0][1] == "image/png"


def test_scanned_pdf_preserves_page_order(tmp_path: Path):
    source = tmp_path / "scan.pdf"
    document = fitz.open()
    document.new_page()
    document.new_page()
    document.save(source)
    document.close()
    provider = FakeVisionProvider()
    router = ExtractionRouter(DigitalPdfExtractor(min_characters_per_page=10), provider)

    result = router.extract(uuid4(), source, "application/pdf")

    assert [page.page_number for page in result.pages] == [1, 2]
    assert len(provider.calls) == 2


def test_image_routes_to_gemini_without_local_ocr(tmp_path: Path):
    source = tmp_path / "contract.png"
    source.write_bytes(b"not inspected by the fake provider")
    provider = FakeVisionProvider()
    router = ExtractionRouter(DigitalPdfExtractor(min_characters_per_page=10), provider)

    result = router.extract(uuid4(), source, "image/png")

    assert result.method is ExtractionMethod.OCR
    assert provider.calls == [(source, "image/png")]


def test_uncertainty_span_must_be_within_block():
    with pytest.raises(ValidationError):
        ExtractedBlock(
            text="abc",
            uncertainty_spans=[
                UncertaintySpan(start_offset=0, end_offset=4, kind=UncertaintyKind.AMBIGUOUS)
            ],
        )


def test_gemini_provider_retries_transient_failures_without_sdk(tmp_path: Path, monkeypatch):
    source = tmp_path / "page.png"
    source.write_bytes(b"page")
    delays: list[float] = []
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="secret", model="configured-model", max_attempts=2),
        sleep=delays.append,
        random_value=lambda: 0.5,
    )
    response = SimpleNamespace(text='{"blocks":[{"text":"Bản sao", "uncertainty_spans":[]}]}')
    attempts = iter([TimeoutError(), response])

    def generate(*_):
        value = next(attempts)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(provider, "_generate", generate)

    result = provider.extract_page(source, "image/png")

    assert result.attempts == 2
    assert result.candidate.blocks[0].text == "Bản sao"
    assert delays == [0.5]


def test_gemini_provider_does_not_retry_malformed_json(tmp_path: Path, monkeypatch):
    source = tmp_path / "page.png"
    source.write_bytes(b"page")
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="secret", model="configured-model"), sleep=lambda _: None
    )
    monkeypatch.setattr(provider, "_generate", lambda *_: SimpleNamespace(text="not json"))

    with pytest.raises(OcrProviderError, match="provider_invalid_response"):
        provider.extract_page(source, "image/png")


def test_gemini_provider_honors_retry_after(tmp_path: Path, monkeypatch):
    source = tmp_path / "page.png"
    source.write_bytes(b"page")
    delays: list[float] = []
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="secret", model="configured-model", max_attempts=2),
        sleep=delays.append,
    )
    rate_limited = SimpleNamespace(
        status_code=429,
        headers={"Retry-After": "3"},
    )
    response = SimpleNamespace(text='{"blocks":[{"text":"Nội dung", "uncertainty_spans":[]}]}')
    attempts = iter([rate_limited, response])

    def generate(*_):
        value = next(attempts)
        if value is rate_limited:
            error = RuntimeError("rate limited")
            error.response = rate_limited
            raise error
        return value

    monkeypatch.setattr(provider, "_generate", generate)

    assert provider.extract_page(source, "image/png").attempts == 2
    assert delays == [3]


def extraction_result(contract_id):
    return ContractExtractionResult(
        contract_id=contract_id,
        method=ExtractionMethod.OCR,
        input_quality=InputQuality.ACCEPTABLE,
        pages=[ExtractedPage(page_number=1, blocks=[ExtractedBlock(text="Nội dung")])],
        metadata=ExtractionMetadata(provider="gemini", model="configured-model", attempts=1, latency_ms=1),
    )


class FakeRepository:
    def __init__(self, *, reject_second_check: bool = False, fail_create: bool = False) -> None:
        self.calls = 0
        self.reject_second_check = reject_second_check
        self.fail_create = fail_create
        self.created: list[dict] = []

    def require_ready_active(self, contract_id: str, owner_id: str) -> dict:
        self.calls += 1
        if self.reject_second_check and self.calls > 1:
            raise DocumentExtractionError("contract_not_accessible")
        return {"storage_path": "owner/contract/source.png", "detected_content_type": "image/png"}

    def create_extraction(self, metadata: dict) -> dict:
        if self.fail_create:
            raise RuntimeError("database unavailable")
        self.created.append(metadata)
        return metadata


class FakeStorage:
    def __init__(self) -> None:
        self.uploads: list[str] = []
        self.removed: list[str] = []

    def download(self, storage_path: str) -> bytes:
        return b"private source"

    def upload(self, storage_path: str, local_path: Path, content_type: str) -> None:
        self.uploads.append(storage_path)
        assert content_type == "application/json"
        assert "Nội dung" in local_path.read_text(encoding="utf-8")

    def remove(self, storage_path: str) -> None:
        self.removed.append(storage_path)


class FakeExtractor:
    def extract(self, contract_id, source_path, content_type):
        assert content_type == "image/png"
        return extraction_result(contract_id)


class FailingExtractor:
    def extract(self, contract_id, source_path, content_type):
        raise OcrProviderError("provider_unavailable", retryable=True)


def test_persistence_rechecks_deletion_before_writing_result():
    repository = FakeRepository(reject_second_check=True)
    storage = FakeStorage()
    service = ContractExtractionService(repository, storage, FakeExtractor())

    with pytest.raises(DocumentExtractionError, match="contract_not_accessible"):
        service.extract_and_persist(uuid4(), uuid4())

    assert storage.uploads == []


def test_persistence_removes_private_derived_file_if_database_insert_fails():
    repository = FakeRepository(fail_create=True)
    storage = FakeStorage()
    service = ContractExtractionService(repository, storage, FakeExtractor())

    with pytest.raises(RuntimeError, match="database unavailable"):
        service.extract_and_persist(uuid4(), uuid4())

    assert len(storage.uploads) == 1
    assert storage.removed == storage.uploads


def test_partial_provider_failure_does_not_persist_any_result():
    repository = FakeRepository()
    storage = FakeStorage()
    service = ContractExtractionService(repository, storage, FailingExtractor())

    with pytest.raises(OcrProviderError, match="provider_unavailable"):
        service.extract_and_persist(uuid4(), uuid4())

    assert storage.uploads == []
    assert repository.created == []
