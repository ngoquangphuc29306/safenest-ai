from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import fitz
import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.config import GeminiOcrSettings
from app.integrations.ai.gemini_ocr import (
    GeminiVisionOcrProvider,
    OcrPageResponse,
    OcrProviderError,
)
from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit
from app.schemas.extractions import (
    ContractExtractionResult,
    ContractImageBatch,
    ContractImagePageInput,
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


def image_page(contract_id, page_number, path, image_reference=None):
    return ContractImagePageInput(
        contract_id=contract_id, page_number=page_number, source_path=path,
        image_reference=image_reference or f"private-ref-{page_number}", content_type="image/png",
    )


def png(path: Path, color: str) -> None:
    Image.new("RGB", (20, 20), color).save(path, format="PNG")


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


def test_multi_image_batch_uses_confirmed_page_numbers_not_filenames(tmp_path: Path):
    contract_id = uuid4()
    paths = {}
    for page_number, filename in ((1, "z-last.png"), (2, "a-first.png"), (3, "m-middle.png")):
        path = tmp_path / filename
        png(path, ("red", "green", "blue")[page_number - 1])
        paths[page_number] = path
    provider = FakeVisionProvider()
    router = ExtractionRouter(DigitalPdfExtractor(10), provider)
    batch = ContractImageBatch(
        contract_id=contract_id, order_confirmed=True, expected_page_count=3,
        pages=[image_page(contract_id, number, paths[number]) for number in (3, 1, 2)],
    )

    result = router.extract_image_batch(batch)

    assert [page.page_number for page in result.pages] == [1, 2, 3]
    assert [call[0] for call in provider.calls] == [paths[number] for number in (1, 2, 3)]
    assert [page.provenance.image_reference for page in result.pages] == [
        "private-ref-1", "private-ref-2", "private-ref-3",
    ]
    assert all(len(page.provenance.source_sha256) == 64 for page in result.pages)
    assert all(page.provenance.provider == "gemini" for page in result.pages)
    assert all(page.provenance.prompt_version == "gemini-ocr-v1" for page in result.pages)
    assert result.assembly_review_flags == []


def test_missing_page_is_recorded_and_page_order_remains_explicit(tmp_path: Path):
    contract_id = uuid4()
    paths = [tmp_path / "second.png", tmp_path / "fourth.png"]
    png(paths[0], "red")
    png(paths[1], "blue")
    provider = FakeVisionProvider()
    router = ExtractionRouter(DigitalPdfExtractor(10), provider)
    batch = ContractImageBatch(
        contract_id=contract_id, order_confirmed=True, expected_page_count=4,
        pages=[image_page(contract_id, 4, paths[1]), image_page(contract_id, 2, paths[0])],
    )

    result = router.extract_image_batch(batch)

    assert [page.page_number for page in result.pages] == [2, 4]
    assert result.assembly_review_flags == ["PAGE_COVERAGE_INCOMPLETE"]


@pytest.mark.parametrize("problem", ["duplicate_number", "duplicate_image", "unconfirmed_order"])
def test_unsafe_image_batch_fails_before_any_ocr(tmp_path: Path, problem: str):
    contract_id = uuid4()
    first, second = tmp_path / "one.png", tmp_path / "two.png"
    png(first, "red")
    png(second, "red" if problem == "duplicate_image" else "blue")
    pages = [image_page(contract_id, 1, first), image_page(contract_id, 2, second)]
    if problem == "duplicate_number":
        pages[1] = image_page(contract_id, 1, second)
    batch = ContractImageBatch(
        contract_id=contract_id, order_confirmed=problem != "unconfirmed_order", pages=pages,
    )
    provider = FakeVisionProvider()
    router = ExtractionRouter(DigitalPdfExtractor(10), provider)
    expected = {
        "duplicate_number": "duplicate_page_number",
        "duplicate_image": "duplicate_page_image",
        "unconfirmed_order": "page_order_unconfirmed",
    }[problem]

    with pytest.raises(DocumentExtractionError, match=expected):
        router.extract_image_batch(batch)

    assert provider.calls == []


def test_mixed_contract_pages_are_rejected_by_batch_schema(tmp_path: Path):
    first_contract, other_contract = uuid4(), uuid4()
    one, two = tmp_path / "one.png", tmp_path / "two.png"
    png(one, "red")
    png(two, "blue")

    with pytest.raises(ValidationError, match="all image pages must belong to the batch contract"):
        ContractImageBatch(
            contract_id=first_contract, order_confirmed=True,
            pages=[image_page(first_contract, 1, one), image_page(other_contract, 2, two)],
        )


def test_mpo_source_is_rejected_as_a_non_single_page_image(tmp_path: Path):
    path = tmp_path / "synthetic.mpo"
    Image.new("RGB", (24, 24), "white").save(
        path, format="MPO", save_all=True,
        append_images=[Image.new("RGB", (24, 24), "black")],
    )
    with pytest.raises(ValueError, match="Invalid or unsupported file"):
        from app.integrations.contract_files import validate_file
        validate_file(path)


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


def test_gemini_ocr_request_keeps_structure_without_dto_only_constraints(tmp_path: Path):
    source = tmp_path / "page.jpg"
    source.write_bytes(b"synthetic jpeg bytes")
    calls = []
    response = SimpleNamespace(text='{"blocks":[{"text":"Nội dung"}]}')
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="synthetic-key", model="configured-model")
    )

    def generate_content(**kwargs):
        calls.append(kwargs)
        return response

    provider._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    result = provider.extract_page(source, "image/jpeg")

    assert result.candidate.blocks[0].text == "Nội dung"
    assert len(calls) == 1
    assert calls[0]["contents"][1].inline_data.mime_type == "image/jpeg"
    schema = calls[0]["config"].response_json_schema
    assert schema["properties"]["blocks"]["items"]["properties"]["text"] == {"type": "string"}
    spans = schema["properties"]["blocks"]["items"]["properties"]["uncertainty_spans"]
    assert set(spans["items"]["properties"]) == {"start_offset", "end_offset", "kind"}
    assert "$defs" not in schema and "additionalProperties" not in str(schema)
    assert "exclusiveMinimum" not in str(schema) and "maxLength" not in str(schema)


def test_gemini_provider_reports_http_400_as_invalid_request_without_retry(tmp_path: Path, monkeypatch):
    source = tmp_path / "page.jpg"
    source.write_bytes(b"synthetic image payload")
    delays: list[float] = []
    calls = 0
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="synthetic-key", model="configured-model", max_attempts=3),
        sleep=delays.append,
    )

    def rejected(*_):
        nonlocal calls
        calls += 1
        error = RuntimeError("private provider message must not escape")
        error.code = 400
        raise error

    monkeypatch.setattr(provider, "_generate", rejected)

    with pytest.raises(OcrProviderError, match="provider_request_invalid") as caught:
        provider.extract_page(source, "image/jpeg")
    assert not caught.value.retryable
    assert calls == 1
    assert delays == []
    assert "private provider message" not in str(caught.value)


def test_gemini_provider_reports_invalid_api_key_without_leaking_provider_message(
    tmp_path: Path, monkeypatch,
):
    source = tmp_path / "page.jpg"
    source.write_bytes(b"synthetic image payload")
    attempts = 0
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="synthetic-key", model="configured-model", max_attempts=3),
        sleep=lambda _: pytest.fail("invalid API key must not be retried"),
    )

    def rejected(*_):
        nonlocal attempts
        attempts += 1
        error = RuntimeError("provider details stay private")
        error.code = 400
        error.message = "API key not valid. Please pass a valid API key."
        raise error

    monkeypatch.setattr(provider, "_generate", rejected)
    with pytest.raises(OcrProviderError, match="provider_api_key_invalid") as caught:
        provider.extract_page(source, "image/jpeg")
    assert caught.value.retryable is False
    assert attempts == 1
    assert "API key" not in str(caught.value)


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


def test_ocr_runtime_records_verified_usage_without_page_content(tmp_path: Path, monkeypatch):
    source = tmp_path / "page.png"
    source.write_bytes(b"synthetic image payload")
    events = []
    runtime = GeminiRuntime(
        event_sink=events.append,
        default_limit=ModelRateLimit(100, 100_000),
    )
    provider = GeminiVisionOcrProvider(
        GeminiOcrSettings(api_key="synthetic-key", model="configured-model"),
        runtime=runtime,
    )
    response = SimpleNamespace(
        text='{"blocks":[{"text":"synthetic OCR result", "uncertainty_spans":[]}]}',
        usage_metadata=SimpleNamespace(
            prompt_token_count=18,
            candidates_token_count=7,
            total_token_count=25,
        ),
    )
    monkeypatch.setattr(provider, "_generate", lambda *_: response)

    result = provider.extract_page(source, "image/png")

    assert result.usage.input_tokens == 18
    assert result.usage.output_tokens == 7
    assert events[0].token_count == 25
    assert events[0].token_status == "API_VERIFIED"
    assert events[0].operation == "ocr"
    assert "synthetic OCR result" not in repr(events[0])
    assert "synthetic-key" not in repr(events[0])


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
        self.downloads: list[str] = []

    def download(self, storage_path: str) -> bytes:
        self.downloads.append(storage_path)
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

    def extract_image_batch(self, batch):
        assert len(batch.pages) == 2
        assert all(page.source_path.is_file() for page in batch.pages)
        return ContractExtractionResult(
            contract_id=batch.contract_id, method=ExtractionMethod.OCR,
            input_quality=InputQuality.ACCEPTABLE,
            pages=[
                ExtractedPage(page_number=page.page_number,
                              blocks=[ExtractedBlock(text="Nội dung")])
                for page in batch.pages
            ],
            metadata=ExtractionMetadata(provider="gemini", attempts=2, latency_ms=2),
        )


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


def test_image_batch_persistence_keeps_all_pages_under_one_authorized_contract():
    owner_id, contract_id = uuid4(), uuid4()
    prefix = f"{owner_id}/{contract_id}/pages"
    batch = ContractImageBatch(
        contract_id=contract_id, order_confirmed=True, expected_page_count=2,
        pages=[
            ContractImagePageInput(
                contract_id=contract_id, page_number=1, source_path=Path("unused-1.png"),
                image_reference=f"{prefix}/one.png", content_type="image/png",
            ),
            ContractImagePageInput(
                contract_id=contract_id, page_number=2, source_path=Path("unused-2.png"),
                image_reference=f"{prefix}/two.png", content_type="image/png",
            ),
        ],
    )
    repository, storage = FakeRepository(), FakeStorage()
    service = ContractExtractionService(repository, storage, FakeExtractor())

    result = service.extract_image_batch_and_persist(owner_id, batch)

    assert [page.page_number for page in result.pages] == [1, 2]
    assert storage.downloads == [f"{prefix}/one.png", f"{prefix}/two.png"]
    assert len(storage.uploads) == 1
    assert repository.created[0]["page_count"] == 2


def test_image_batch_ref_from_another_contract_is_rejected_before_download():
    owner_id, contract_id, other_id = uuid4(), uuid4(), uuid4()
    batch = ContractImageBatch(
        contract_id=contract_id, order_confirmed=True,
        pages=[ContractImagePageInput(
            contract_id=contract_id, page_number=1, source_path=Path("unused.png"),
            image_reference=f"{owner_id}/{other_id}/pages/one.png", content_type="image/png",
        )],
    )
    storage = FakeStorage()
    service = ContractExtractionService(FakeRepository(), storage, FakeExtractor())

    with pytest.raises(DocumentExtractionError, match="page_source_outside_contract"):
        service.extract_image_batch_and_persist(owner_id, batch)

    assert storage.downloads == []
    assert storage.uploads == []
