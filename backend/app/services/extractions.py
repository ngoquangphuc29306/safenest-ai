"""Private contract extraction orchestration for future review workers.

No HTTP endpoint should call this module directly: Gemini OCR can be slow and billable.
"""

from __future__ import annotations

import hashlib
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
from app.integrations.contract_files import MAX_FILE_BYTES, validate_file
from app.integrations.supabase.contract_storage import ContractStorage
from app.repositories.contracts import ContractRepository
from app.schemas.extractions import (
    ContractExtractionResult,
    ContractImageBatch,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    InputQuality,
    PageSourceProvenance,
    ProviderUsage,
)

logger = logging.getLogger(__name__)
MAX_IMAGE_BATCH_BYTES = 100 * 1024 * 1024
# Review-specific OCR budget, applied to the PDF structure BEFORE any page is rasterized or sent to Gemini (W1-T1). Upload validation accepts
# 500 pages of any size because it never renders; a review OCRs every page at 2x, one paid call per page, on a 512 MiB / 0.1 CPU instance.
# PROPOSED defaults awaiting owner confirmation. Plain constants, not environment variables, so the parent/child configuration is unchanged.
REVIEW_MAX_OCR_PAGES = 5
# Per page, as rendered (2x): an A4 page is 2.0 Mpx, A3 is 4.0 Mpx. Measured in a 512 MiB / 0.1 CPU container: rendering one 12 Mpx page adds about
# 115 MiB to the AI child (2 x A4: +17 MiB, A3: +46 MiB), which is too much next to the ~410 MiB a whole review already peaks at, so 6 Mpx.
REVIEW_MAX_PAGE_PIXELS = 6_000_000
RENDER_SCALE = 2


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

    @staticmethod
    def _require_within_review_budget(document) -> None:
        """Reject from the PDF structure alone (page count, page rectangles): nothing is rendered and nothing is sent to Gemini."""
        if document.page_count > REVIEW_MAX_OCR_PAGES:
            logger.warning("review_document_rejected reason=page_count pages=%d limit=%d", document.page_count, REVIEW_MAX_OCR_PAGES)
            raise DocumentExtractionError("document_exceeds_review_limits")
        for index in range(document.page_count):
            rect = document[index].rect                      # as displayed: rotation applied
            pixels = (rect.width * RENDER_SCALE) * (rect.height * RENDER_SCALE)
            if not 0 < pixels <= REVIEW_MAX_PAGE_PIXELS:
                logger.warning("review_document_rejected reason=page_pixels page=%d pixels=%d limit=%d",
                               index + 1, min(int(pixels), 10**12), REVIEW_MAX_PAGE_PIXELS)
                raise DocumentExtractionError("document_exceeds_review_limits")

    def render_pages(self, source_path: Path, target_directory: Path) -> list[Path]:
        try:
            import fitz

            paths: list[Path] = []
            with fitz.open(source_path) as document:
                if document.page_count < 1:
                    raise DocumentExtractionError("document_unreadable")
                self._require_within_review_budget(document)
                for index, page in enumerate(document, start=1):
                    destination = target_directory / f"page-{index}.png"
                    page.get_pixmap(matrix=fitz.Matrix(RENDER_SCALE, RENDER_SCALE), alpha=False).save(destination)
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
                source_hash = _file_sha256(source_path)
                return self._extract_ocr_pages(contract_id, [
                    (path, "image/png", index, None, source_hash, "application/pdf")
                    for index, path in enumerate(paths, start=1)
                ])
        if content_type in {"image/jpeg", "image/png"}:
            return self._extract_ocr_pages(contract_id, [(
                source_path, content_type, 1, "source-image", _file_sha256(source_path), content_type,
            )])
        raise DocumentExtractionError("unsupported_document")

    def extract_image_batch(self, batch: ContractImageBatch) -> ContractExtractionResult:
        """OCR an explicitly ordered image batch belonging to one contract."""
        if not batch.order_confirmed:
            raise DocumentExtractionError("page_order_unconfirmed")
        if len({page.page_number for page in batch.pages}) != len(batch.pages):
            raise DocumentExtractionError("duplicate_page_number")

        sources = []
        seen_hashes = set()
        seen_references = set()
        total_bytes = 0
        for page in batch.pages:
            try:
                actual_type, _ = validate_file(page.source_path)
            except Exception:
                raise DocumentExtractionError("invalid_page_image") from None
            if actual_type != page.content_type:
                raise DocumentExtractionError("page_content_type_mismatch")
            size = page.source_path.stat().st_size
            total_bytes += size
            if size > MAX_FILE_BYTES or total_bytes > MAX_IMAGE_BATCH_BYTES:
                raise DocumentExtractionError("image_batch_size_limit")
            source_hash = _file_sha256(page.source_path)
            if page.expected_sha256 and page.expected_sha256 != source_hash:
                raise DocumentExtractionError("page_hash_mismatch")
            if source_hash in seen_hashes or page.image_reference in seen_references:
                raise DocumentExtractionError("duplicate_page_image")
            seen_hashes.add(source_hash)
            seen_references.add(page.image_reference)
            sources.append((page, source_hash))

        sources.sort(key=lambda value: value[0].page_number)
        expected_numbers = list(range(1, batch.expected_page_count + 1)) \
            if batch.expected_page_count is not None else None
        actual_numbers = [page.page_number for page, _ in sources]
        review_flags = []
        if expected_numbers is not None and actual_numbers != expected_numbers:
            review_flags.append("PAGE_COVERAGE_INCOMPLETE")
        elif expected_numbers is None and actual_numbers != list(range(1, len(actual_numbers) + 1)):
            review_flags.append("PAGE_COVERAGE_INCOMPLETE")
        return self._extract_ocr_pages(
            batch.contract_id,
            [(page.source_path, page.content_type, page.page_number, page.image_reference,
              source_hash, page.content_type) for page, source_hash in sources],
            assembly_review_flags=review_flags,
        )

    def _extract_ocr_pages(
        self, contract_id: UUID,
        pages: list[tuple[Path, str, int, str | None, str | None, str | None]],
        *, assembly_review_flags: list[str] | None = None,
    ) -> ContractExtractionResult:
        started = time.monotonic()
        extracted_pages: list[ExtractedPage] = []
        provider_results: list[OcrPageResponse] = []
        page_latencies: list[int] = []
        for path, mime_type, page_number, image_reference, source_hash, source_type in pages:
            page_started = time.monotonic()
            result = self.vision_provider.extract_page(path, mime_type)
            page_latencies.append(int((time.monotonic() - page_started) * 1000))
            if source_type != "application/pdf" and source_hash and _file_sha256(path) != source_hash:
                raise DocumentExtractionError("page_source_changed")
            provider_results.append(result)
            settings = getattr(self.vision_provider, "settings", None)
            extracted_pages.append(ExtractedPage(
                page_number=page_number,
                blocks=result.candidate.blocks,
                provenance=PageSourceProvenance(
                    image_reference=image_reference, source_sha256=source_hash,
                    content_type=source_type, provider="gemini",
                    model=settings.model if settings else None, prompt_version="gemini-ocr-v1",
                    attempts=result.attempts, latency_ms=page_latencies[-1], usage=result.usage,
                ),
            ))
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
            assembly_review_flags=assembly_review_flags or [],
        )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ExtractionOrchestrator:
    """Worker-facing entry point. Persistence is intentionally separate from OCR routing."""

    def __init__(self, router: ExtractionRouter) -> None:
        self.router = router

    def extract(self, contract_id: UUID, source_path: Path, content_type: str) -> ContractExtractionResult:
        return self.router.extract(contract_id, source_path, content_type)

    def extract_image_batch(self, batch: ContractImageBatch) -> ContractExtractionResult:
        return self.router.extract_image_batch(batch)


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
            return self._persist_result(owner_id, contract_id, workdir, result)

    def extract_image_batch_and_persist(
        self, owner_id: UUID, batch: ContractImageBatch,
    ) -> ContractExtractionResult:
        if batch.contract_id != batch.pages[0].contract_id:
            raise DocumentExtractionError("contract_batch_identity_mismatch")
        self.repository.require_ready_active(str(batch.contract_id), str(owner_id))
        prefix = f"{owner_id}/{batch.contract_id}/"
        with TemporaryDirectory(prefix="safenest-contract-pages-") as directory:
            workdir = Path(directory)
            pages = []
            for index, page in enumerate(batch.pages, start=1):
                if not page.image_reference.startswith(prefix):
                    raise DocumentExtractionError("page_source_outside_contract")
                local_path = workdir / f"page-{index}{'.jpg' if page.content_type == 'image/jpeg' else '.png'}"
                local_path.write_bytes(self.storage.download(page.image_reference))
                pages.append(page.model_copy(update={"source_path": local_path}))
            local_batch = batch.model_copy(update={"pages": pages})
            result = self.extractor.extract_image_batch(local_batch)
            return self._persist_result(owner_id, batch.contract_id, workdir, result)

    def _persist_result(
        self, owner_id: UUID, contract_id: UUID, workdir: Path,
        result: ContractExtractionResult,
    ) -> ContractExtractionResult:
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
