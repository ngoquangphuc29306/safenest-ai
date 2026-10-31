"""Private contract extraction orchestration for future review workers.

No HTTP endpoint should call this module directly: Gemini OCR can be slow and billable.
"""

from __future__ import annotations

import logging
import os
import time
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol
from uuid import UUID, uuid4

from app.core.config import GeminiOcrSettings
from app.integrations.ai.gemini_ocr import OcrPageResponse, VisionOcrProvider
from app.integrations.ai.provenance import ComponentMetadata, operation
from app.integrations.supabase.contract_storage import ContractStorage
from app.repositories.contracts import ContractRepository
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    InputQuality,
    ProviderUsage,
)

logger = logging.getLogger(__name__)


class DocumentExtractionError(RuntimeError):
    """A safe extraction category suitable for worker state mapping."""

    def __init__(self, category: str) -> None:
        self.category = category
        super().__init__(category)


class TextExtractor(Protocol):
    def extract(self, contract_id: UUID, source_path: Path) -> ContractExtractionResult: ...


def _merge_usage(values: list[ProviderUsage | None]) -> ProviderUsage | None:
    usable = [value for value in values if value is not None]
    if not usable:
        return None
    return ProviderUsage(
        input_tokens=sum(value.input_tokens or 0 for value in usable),
        output_tokens=sum(value.output_tokens or 0 for value in usable),
        total_tokens=sum(value.total_tokens or 0 for value in usable),
    )


class DigitalPdfExtractor:
    """Extract selectable PDF text and render pages safely for OCR fallback."""

    def __init__(self, min_characters_per_page: int) -> None:
        self.min_characters_per_page = min_characters_per_page

    def extract(self, contract_id: UUID, source_path: Path) -> ContractExtractionResult | None:
        with operation(ComponentMetadata(stage="pdf_extraction", provider="pymupdf",
            pipeline_version="pdf-text-v1", software_version=version("pymupdf")), shared=True):
            return self._extract(contract_id, source_path)

    def _extract(self, contract_id: UUID, source_path: Path) -> ContractExtractionResult | None:
        started = time.monotonic()
        try:
            import fitz

            with fitz.open(source_path) as document:
                if document.page_count < 1:
                    raise DocumentExtractionError("document_unreadable")
                pages = [
                    ExtractedPage(
                        page_number=page_number,
                        blocks=[ExtractedBlock(text=document[page_number - 1].get_text("text").strip())],
                    )
                    for page_number in range(1, document.page_count + 1)
                ]
        except DocumentExtractionError:
            raise
        except Exception as exc:
            logger.warning("pdf_text_extraction_failed error=%s", type(exc).__name__)
            raise DocumentExtractionError("document_unreadable") from None
        if any(len(page.blocks[0].text) < self.min_characters_per_page for page in pages):
            return None
        return ContractExtractionResult(
            contract_id=contract_id,
            method=ExtractionMethod.PDF_TEXT,
            input_quality=InputQuality.ACCEPTABLE,
            pages=pages,
            metadata=ExtractionMetadata(
                provider="pymupdf",
                attempts=0,
                latency_ms=int((time.monotonic() - started) * 1000),
            ),
        )

    def render_pages(self, source_path: Path, target_directory: Path) -> list[Path]:
        try:
            import fitz

            paths: list[Path] = []
            with fitz.open(source_path) as document:
                if document.page_count < 1:
                    raise DocumentExtractionError("document_unreadable")
                for index, page in enumerate(document, start=1):
                    destination = target_directory / f"page-{index}.png"
                    page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).save(destination)
                    paths.append(destination)
            return paths
        except DocumentExtractionError:
            raise
        except Exception as exc:
            logger.warning("pdf_page_render_failed error=%s", type(exc).__name__)
            raise DocumentExtractionError("document_unreadable") from None


class ExtractionRouter:
    def __init__(self, pdf_extractor: DigitalPdfExtractor, vision_provider: VisionOcrProvider) -> None:
        self.pdf_extractor = pdf_extractor
        self.vision_provider = vision_provider

    def extract(self, contract_id: UUID, source_path: Path, content_type: str) -> ContractExtractionResult:
        if content_type == "application/pdf":
            embedded = self.pdf_extractor.extract(contract_id, source_path)
            if embedded is not None:
                return embedded
            with TemporaryDirectory(prefix="safenest-ocr-pages-") as directory:
                paths = self.pdf_extractor.render_pages(source_path, Path(directory))
                return self._extract_ocr_pages(contract_id, [(path, "image/png") for path in paths])
        if content_type in {"image/jpeg", "image/png"}:
            return self._extract_ocr_pages(contract_id, [(source_path, content_type)])
        raise DocumentExtractionError("unsupported_document")

    def _extract_ocr_pages(
        self, contract_id: UUID, pages: list[tuple[Path, str]]
    ) -> ContractExtractionResult:
        started = time.monotonic()
        extracted_pages: list[ExtractedPage] = []
        provider_results: list[OcrPageResponse] = []
        for page_number, (path, mime_type) in enumerate(pages, start=1):
            result = self.vision_provider.extract_page(path, mime_type)
            provider_results.append(result)
            extracted_pages.append(ExtractedPage(page_number=page_number, blocks=result.candidate.blocks))
        has_text = any(block.text.strip() for page in extracted_pages for block in page.blocks)
        has_uncertainty = any(
            block.uncertainty_spans for page in extracted_pages for block in page.blocks
        )
        quality = (
            InputQuality.UNREADABLE
            if not has_text
            else InputQuality.DEGRADED
            if has_uncertainty
            else InputQuality.ACCEPTABLE
        )
        return ContractExtractionResult(
            contract_id=contract_id,
            method=ExtractionMethod.OCR,
            input_quality=quality,
            pages=extracted_pages,
            metadata=ExtractionMetadata(
                provider="gemini",
                model=getattr(self.vision_provider, "settings", None).model
                if getattr(self.vision_provider, "settings", None)
                else None,
                prompt_version="gemini-ocr-v1",
                attempts=sum(result.attempts for result in provider_results),
                latency_ms=int((time.monotonic() - started) * 1000),
                usage=_merge_usage([result.usage for result in provider_results]),
            ),
        )


class ExtractionOrchestrator:
    """Worker-facing entry point. Persistence is intentionally separate from OCR routing."""

    def __init__(self, router: ExtractionRouter) -> None:
        self.router = router

    def extract(self, contract_id: UUID, source_path: Path, content_type: str) -> ContractExtractionResult:
        return self.router.extract(contract_id, source_path, content_type)


class ContractExtractionService:
    """Loads an authorized private source and durably persists its extraction result."""

    def __init__(
        self,
        repository: ContractRepository,
        storage: ContractStorage,
        extractor: TextExtractor,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.extractor = extractor

    def extract_and_persist(self, owner_id: UUID, contract_id: UUID) -> ContractExtractionResult:
        # Preserve the legacy entry point while preventing unfenced writes alongside new jobs.
        # OCR algorithms/orchestrator remain unchanged; review workers use the pure adapter.
        if os.getenv("MVP_REVIEW_API_ENABLED", "false").lower() != "false":
            raise RuntimeError("Legacy persistence is disabled in review-job mode; use the pure OCR adapter")
        contract = self.repository.require_ready_active(str(contract_id), str(owner_id))
        with TemporaryDirectory(prefix="safenest-contract-extraction-") as directory:
            workdir = Path(directory)
            source_path = workdir / "source"
            source_path.write_bytes(self.storage.download(contract["storage_path"]))
            result = self.extractor.extract(
                contract_id, source_path, contract["detected_content_type"]
            )
            self.repository.require_ready_active(str(contract_id), str(owner_id))
            extraction_id = str(uuid4())
            extraction_path = f"{owner_id}/{contract_id}/extractions/{extraction_id}.json"
            payload_path = workdir / "extraction.json"
            payload_path.write_text(result.model_dump_json(), encoding="utf-8")
            self.storage.upload(extraction_path, payload_path, "application/json")
            try:
                self.repository.require_ready_active(str(contract_id), str(owner_id))
                self.repository.create_extraction(
                    {
                        "id": extraction_id,
                        "contract_id": str(contract_id),
                        "extractor_type": result.method.value,
                        "status": "completed",
                        "page_count": len(result.pages),
                        "extracted_text_path": extraction_path,
                    }
                )
            except Exception:
                try:
                    self.storage.remove(extraction_path)
                except Exception:
                    logger.error("contract_extraction_cleanup_required contract_id=%s", contract_id)
                raise
            return result


def build_extraction_orchestrator(
    settings: GeminiOcrSettings, provider: VisionOcrProvider
) -> ExtractionOrchestrator:
    return ExtractionOrchestrator(
        ExtractionRouter(
            DigitalPdfExtractor(settings.min_pdf_text_characters_per_page),
            provider,
        )
    )
