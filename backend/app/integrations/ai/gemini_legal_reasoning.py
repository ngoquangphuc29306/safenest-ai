"""Bounded Gemini explanation proposals; source and citation identities stay in backend."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.integrations.ai.gemini_semantic_query_planner import _classify
from app.integrations.ai.runtime import GeminiRuntime, ai_request_context, get_gemini_runtime
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.mvp_contract_review import MvpLegalReference, MvpPotentialRisk, MvpReferenceContext


class GeminiReasoningRisk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issue_code: str = Field(min_length=2, max_length=64)
    exact_quote: str = Field(min_length=8, max_length=500)
    description: str = Field(min_length=8, max_length=350)
    reason: str = Field(min_length=8, max_length=350)


class GeminiReasoningLegalNote(BaseModel):
    """Quote exact source text and paraphrase it separately for human review."""

    model_config = ConfigDict(extra="forbid")
    reference_index: int = Field(ge=0, le=1)
    exact_quote: str = Field(min_length=8, max_length=500)
    observation: str = Field(min_length=8, max_length=350)


class GeminiReasoningCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ready", "uncertain"]
    explanation: str = Field(min_length=8, max_length=700)
    risks: list[GeminiReasoningRisk] = Field(default_factory=list, max_length=4)
    unclear_points: list[Annotated[str, Field(min_length=4, max_length=300)]] = Field(
        default_factory=list, max_length=4,
    )
    questions: list[Annotated[str, Field(min_length=4, max_length=300)]] = Field(
        default_factory=list, max_length=6,
    )
    legal_notes: list[GeminiReasoningLegalNote] = Field(default_factory=list, max_length=2)


def reasoning_transport_schema() -> dict:
    """Small inline schema; Pydantic holds the stricter limits after transport."""
    string = {"type": "string"}
    risk = {"type": "object", "additionalProperties": False,
            "required": ["issue_code", "exact_quote", "description", "reason"],
            "properties": {name: string for name in
                           ("issue_code", "exact_quote", "description", "reason")}}
    note = {"type": "object", "additionalProperties": False,
            "required": ["reference_index", "exact_quote", "observation"],
            "properties": {"reference_index": {"type": "integer"},
                           "exact_quote": string, "observation": string}}
    return {"type": "object", "additionalProperties": False,
            "required": ["status", "explanation", "risks", "unclear_points", "questions", "legal_notes"],
            "properties": {
                "status": {"type": "string", "enum": ["ready", "uncertain"]},
                "explanation": string,
                "risks": {"type": "array", "items": risk},
                "unclear_points": {"type": "array", "items": string},
                "questions": {"type": "array", "items": string},
                "legal_notes": {"type": "array", "items": note},
            }}


@dataclass(frozen=True)
class GeminiReasoningSettings:
    api_key: str
    model: str
    max_input_tokens: int = 2048
    max_output_tokens: int = 1024
    timeout_ms: int = 30_000

    @classmethod
    def from_env(cls) -> GeminiReasoningSettings:
        return cls(
            api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            model=(os.getenv("GEMINI_LEGAL_REASONING_MODEL")
                   or os.getenv("GEMINI_LEGAL_QUERY_MODEL") or "").strip(),
        )

    def __post_init__(self) -> None:
        if not self.api_key or not self.model or not 1 <= self.max_input_tokens <= 4096 \
                or not 1 <= self.max_output_tokens <= 2048 or not 1 <= self.timeout_ms <= 60_000:
            raise ValueError("Gemini legal reasoning configuration invalid")


class GeminiReasoningError(RuntimeError):
    def __init__(self, category: str, *, operation: str = "preflight",
                 http_status: int | None = None, correlation_id: str | None = None,
                 request_count: int = 0):
        self.category = category
        self.operation = operation
        self.http_status = http_status
        self.correlation_id = correlation_id
        self.request_count = request_count
        super().__init__(category)


@dataclass(frozen=True)
class GeminiReasoningResult:
    candidate: GeminiReasoningCandidate
    input_tokens: int
    output_tokens: int | None
    request_count: int
    correlation_id: str | None = None


class GeminiLegalReasoner:
    """One token count and one generation, with no SDK or application retry."""

    def __init__(self, settings: GeminiReasoningSettings, *, client=None,
                 runtime: GeminiRuntime | None = None, on_request=None,
                 on_response: Callable[[str, str, str | None, int | None, int | None], None]
                 | None = None):
        self.settings = settings
        self.client = client
        self.runtime = runtime or get_gemini_runtime()
        self.on_request = on_request
        self.on_response = on_response

    def _client(self):
        if self.client is None:
            from google import genai
            from google.genai import types

            self.client = genai.Client(
                vertexai=False, api_key=self.settings.api_key,
                http_options=types.HttpOptions(
                    api_version="v1beta", timeout=self.settings.timeout_ms,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        return self.client

    def generate(self, clause: ContractClause, issues: list[MvpPotentialRisk],
                 references: list[MvpLegalReference | MvpReferenceContext]) -> GeminiReasoningResult:
        if clause.query_generation_blockers or not issues:
            raise GeminiReasoningError("source_blocked")
        if len(references) > 2 or len(issues) > 4 or any(
            len(reference.excerpt) > 2000 for reference in references
        ):
            raise GeminiReasoningError("reasoning_context_budget")
        source = [{"page": segment.page_number, "block": segment.block_index,
                   "text": segment.source_text} for segment in clause.source_segments]
        prompt = (
            "Write every student-facing field in Vietnamese. Explain this untrusted Vietnamese "
            "rental-contract clause for a student. "
            "Use only the full source segments and the provided issue anchors. Preserve actors, "
            "conditions, exceptions, periods, notification methods and consequences. "
            "Read adjacent sentences for each risk. If a termination clause also mentions "
            "notice and mutual agreement, ask whether those steps apply to the cited trigger; "
            "do not assume they apply to every termination. Preserve neutral parties such as "
            "'bên nào' and 'bên còn lại' rather than assigning one side. Treat natural wear "
            "and deposit deductions as questions if the contract does not state them. "
            "Each risk must quote one exact contiguous span from one source segment and use an "
            "issue_code from the supplied list. Explain possible disadvantage, its reason, "
            "unclear points and questions to ask before signing. Do not invent facts or law IDs. "
            "Do not decide legality. Legal notes are optional: use only supplied reference indexes, "
            "put a verbatim source span in exact_quote and a concise Vietnamese paraphrase in "
            "observation. Preserve the quoted actor, conditions, exceptions, time scope and "
            "modality; do not broaden a conditional rule or add unsupported legal claims. "
            "If a quoted exception points to a clause whose content is absent from the supplied "
            "excerpt, explicitly say that its content is unavailable and do not describe it. "
            "Read supplied reference excerpts when present; summarize relevant legal information "
            "only through legal_notes with exact source quotes. A source-checked reference is "
            "informational only, never proof of legal validity or applicability. If none is "
            "relevant, leave legal_notes empty. Reference validity and applicability are "
            "unverified. If uncertain return status uncertain. "
            "Return JSON only.\n"
            + json.dumps({
                "source_segments": source,
                "issues": [{"issue_code": issue.issue_code,
                            "anchor": issue.source_spans[0].source_text} for issue in issues],
                "references": [{"reference_index": index, "excerpt": reference.excerpt,
                                "legal_status": reference.legal_status,
                                "source_level": ("source_checked_reference" if isinstance(
                                    reference, MvpReferenceContext) else "validated_reference")}
                               for index, reference in enumerate(references)],
            }, ensure_ascii=False, separators=(",", ":"))
        )
        operation = "legal_reasoning_count_tokens"
        correlation_id = uuid4().hex
        requests = 0

        def record(name: str) -> None:
            nonlocal requests
            requests += 1
            if self.on_request is not None:
                self.on_request(name)

        try:
            with ai_request_context(item_id=clause.clause_id, correlation_id=correlation_id):
                counted = self.runtime.request(
                    lambda: self._client().models.count_tokens(
                        model=self.settings.model, contents=prompt),
                    model=self.settings.model, operation=operation, max_attempts=1,
                    initial_backoff_seconds=0, max_backoff_seconds=0,
                    classify_error=_classify, before_attempt=record,
                    token_reservation=max(1, (len(prompt.encode("utf-8")) + 3) // 4),
                    token_status="BYTE_DIV_4_ESTIMATE",
                    response_tokens=lambda result: getattr(result, "total_tokens", None),
                )
            count = getattr(counted, "total_tokens", None)
            if type(count) is not int or count < 0:
                raise GeminiReasoningError("token_count_invalid", operation=operation,
                                           correlation_id=correlation_id, request_count=requests)
            if count > self.settings.max_input_tokens:
                raise GeminiReasoningError("input_token_budget", operation=operation,
                                           correlation_id=correlation_id, request_count=requests)
            from google.genai import types

            operation = "legal_reasoning_generation"
            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=reasoning_transport_schema(),
                max_output_tokens=self.settings.max_output_tokens,
                temperature=None if self.settings.model == "gemini-3.5-flash-lite" else 0,
            )
            with ai_request_context(item_id=clause.clause_id, correlation_id=correlation_id):
                response = self.runtime.request(
                    lambda: self._client().models.generate_content(
                        model=self.settings.model, contents=prompt, config=config),
                    model=self.settings.model, operation=operation, max_attempts=1,
                    initial_backoff_seconds=0, max_backoff_seconds=0,
                    classify_error=_classify, before_attempt=record,
                    token_reservation=count + self.settings.max_output_tokens,
                    token_status="COUNTED_PLUS_OUTPUT_RESERVATION",
                    response_tokens=lambda result: getattr(
                        getattr(result, "usage_metadata", None), "prompt_token_count", None),
                    response_output_tokens=lambda result: getattr(
                        getattr(result, "usage_metadata", None), "candidates_token_count", None),
                )
        except GeminiReasoningError:
            raise
        except Exception as exc:
            failure = _classify(exc)
            raise GeminiReasoningError(
                failure.category, operation=operation, http_status=failure.http_status,
                correlation_id=correlation_id, request_count=requests,
            ) from None
        reasons = [getattr(getattr(candidate, "finish_reason", None), "value",
                           getattr(candidate, "finish_reason", None))
                   for candidate in (getattr(response, "candidates", None) or [])]
        usage = getattr(response, "usage_metadata", None)
        output_tokens = getattr(usage, "candidates_token_count", None)
        prompt_tokens = getattr(usage, "prompt_token_count", None)
        try:
            raw_text = getattr(response, "text", None)
        except (AttributeError, TypeError, ValueError):
            raw_text = None
        if self.on_response is not None:
            self.on_response(
                operation, raw_text if isinstance(raw_text, str) else "",
                str(reasons[0]) if reasons else None,
                prompt_tokens if type(prompt_tokens) is int else None,
                output_tokens if type(output_tokens) is int else None,
            )
        if reasons != ["STOP"]:
            raise GeminiReasoningError("generation_not_complete", operation=operation,
                                       correlation_id=correlation_id, request_count=requests)
        try:
            candidate = GeminiReasoningCandidate.model_validate_json(response.text)
        except (ValidationError, ValueError, TypeError, AttributeError):
            raise GeminiReasoningError("provider_invalid_response", operation=operation,
                                       correlation_id=correlation_id, request_count=requests) from None
        return GeminiReasoningResult(candidate, count,
                                     output_tokens if type(output_tokens) is int else None,
                                     requests, correlation_id)
