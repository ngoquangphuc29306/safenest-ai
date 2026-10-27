"""Internal contracts for sensitive contract text extraction.

These schemas are deliberately not HTTP response models. Raw extracted text remains private.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal
from uuid import UUID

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


class ExtractedPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    blocks: list[ExtractedBlock] = Field(min_length=1, max_length=200)


class ProviderUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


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
    method: ExtractionMethod
    input_quality: InputQuality
    pages: list[ExtractedPage] = Field(min_length=1, max_length=500)
    metadata: ExtractionMetadata

    @property
    def text(self) -> str:
        return "\n\n".join(
            "\n".join(block.text for block in page.blocks) for page in self.pages
        )


class GeminiPageCandidate(BaseModel):
    """Untrusted structured output returned by Gemini for one document page."""

    model_config = ConfigDict(extra="forbid")

    blocks: list[ExtractedBlock] = Field(min_length=1, max_length=200)
