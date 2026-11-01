"""Internal contracts for sensitive contract text extraction.

These schemas are deliberately not HTTP response models. Raw extracted text remains private.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExtractionMethod(StrEnum):
    PDF_TEXT = "pdf_text"
    OCR = "ocr"


class InputQuality(StrEnum):
    ACCEPTABLE = "acceptable"
    DEGRADED = "degraded"
    UNREADABLE = "unreadable"


class UncertaintyKind(StrEnum):
    ILLEGIBLE = "illegible"
    AMBIGUOUS = "ambiguous"


class UncertaintySpan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    kind: UncertaintyKind


class ExtractedBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(max_length=20_000)
    uncertainty_spans: list[UncertaintySpan] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_uncertainty_spans(self) -> ExtractedBlock:
        for span in self.uncertainty_spans:
            if span.end_offset > len(self.text) or span.start_offset >= span.end_offset:
                raise ValueError("Uncertainty span is outside the extracted block")
        return self


class ProviderUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class PageSourceProvenance(BaseModel):
    """Private source identity and provider metadata for one logical page."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    image_reference: str | None = Field(default=None, min_length=1, max_length=500)
    source_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    content_type: Literal["application/pdf", "image/jpeg", "image/png"] | None = None
    provider: Literal["pymupdf", "gemini"] | None = None
    model: str | None = None
    prompt_version: str | None = None
    attempts: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    usage: ProviderUsage | None = None


class ExtractedPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    blocks: list[ExtractedBlock] = Field(min_length=1, max_length=200)
    provenance: PageSourceProvenance | None = None


class ExtractionMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["pymupdf", "gemini"]
    model: str | None = None
    prompt_version: str | None = None
    attempts: int = Field(ge=0)
    latency_ms: int = Field(ge=0)
    usage: ProviderUsage | None = None


class ContractExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_id: UUID
    ocr_run_id: UUID = Field(default_factory=uuid4)
    method: ExtractionMethod
    input_quality: InputQuality
    pages: list[ExtractedPage] = Field(min_length=1, max_length=500)
    metadata: ExtractionMetadata
    assembly_review_flags: list[str] = Field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(
            "\n".join(block.text for block in page.blocks) for page in self.pages
        )


class ContractImagePageInput(BaseModel):
    """One already-stored, explicitly ordered image belonging to a contract batch."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_id: UUID
    page_number: int = Field(ge=1, le=500)
    source_path: Path
    image_reference: str = Field(min_length=1, max_length=500)
    content_type: Literal["image/jpeg", "image/png"]
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ContractImageBatch(BaseModel):
    """Explicit same-contract page manifest; filenames never determine page order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_id: UUID
    order_confirmed: bool
    expected_page_count: int | None = Field(default=None, ge=1, le=500)
    pages: list[ContractImagePageInput] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_batch_identity(self) -> ContractImageBatch:
        if any(page.contract_id != self.contract_id for page in self.pages):
            raise ValueError("all image pages must belong to the batch contract")
        if self.expected_page_count is not None and any(
            page.page_number > self.expected_page_count for page in self.pages
        ):
            raise ValueError("image page number exceeds expected page count")
        return self


class GeminiPageCandidate(BaseModel):
    """Untrusted structured output returned by Gemini for one document page."""

    model_config = ConfigDict(extra="forbid")

    blocks: list[ExtractedBlock] = Field(min_length=1, max_length=200)
