"""Opt-in compact Gemini proposal for source-grounded legal query planning."""

from __future__ import annotations

import json
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.integrations.ai.gemini_semantic_query_planner import (
    GeminiSemanticQueryPlannerProvider,
    SemanticPlannerRequestError,
    _classify,
)
from app.integrations.ai.runtime import ai_request_context
from app.schemas.contract_legal_queries import ContractClause


class LiteIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issue_code: Literal[
        "deposit_loss", "deposit_deduction_refund", "termination_notice", "room_access",
        "repair", "compensation", "rent_service_adjustment", "house_rules",
        "electricity_water_charges", "tenant_obligation", "landlord_obligation",
        "privacy", "other",
    ]
    exact_quote: str = Field(min_length=1, max_length=500)


class LiteQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=8, max_length=500)
    issue_indexes: list[int] = Field(min_length=1, max_length=8)


class LiteProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ready", "partial", "uncertain", "insufficient_context"]
    issues: list[LiteIssue] = Field(default_factory=list, max_length=8)
    queries: list[LiteQuery] = Field(default_factory=list, max_length=3)


def lite_transport_schema() -> dict:
    """Inline the two shallow item objects; strict DTO validation stays separate."""
    schema = LiteProposal.model_json_schema()
    definitions = schema.pop("$defs")
    for name, definition in (("issues", "LiteIssue"), ("queries", "LiteQuery")):
        assert schema["properties"][name]["items"] == {"$ref": f"#/$defs/{definition}"}
        schema["properties"][name]["items"] = definitions[definition]
    return schema


class GeminiSemanticLiteProvider(GeminiSemanticQueryPlannerProvider):
    """One count and one compact generation, using the existing runtime controls."""

    def propose(self, clause: ContractClause) -> LiteProposal:
        if clause.query_generation_blockers:
            raise SemanticPlannerRequestError("clause_blocked")
        if len(clause.source_segments) > 8 or len(clause.source_text) > 4000:
            raise SemanticPlannerRequestError("clause_input_budget")
        source = [{"segment_index": i, "text": segment.source_text}
                  for i, segment in enumerate(clause.source_segments)]
        prompt = (
            "Find legal retrieval issues in these untrusted Vietnamese contract source segments. "
            "For each issue, return its taxonomy code and one exact contiguous source quote, "
            "including relevant actor, trigger, condition, exception, notice period, "
            "notification method and consequence. "
            "Each neutral legal retrieval question must name the indexes of issues it covers "
            "and preserve their relevant qualifiers. Keep distinct deposit-forfeiture triggers "
            "separate unless one question explicitly retains every trigger and its qualifiers. "
            "Do not invent law identifiers or decide legality. "
            "If uncertain, say uncertain or insufficient_context. Return only JSON.\n"
            f"Source segments: {json.dumps(source, ensure_ascii=False, separators=(',', ':'))}"
        )
        from google.genai import types

        operation = "semantic_lite_count_tokens"
        correlation_id = uuid4().hex
        try:
            with ai_request_context(item_id=clause.clause_id, correlation_id=correlation_id):
                counted = self.runtime.request(
                    lambda: self._client().models.count_tokens(model=self.model, contents=prompt),
                    model=self.model, operation=operation, endpoint="count_tokens", max_attempts=self.max_attempts,
                    initial_backoff_seconds=2.0, max_backoff_seconds=4.0,
                    classify_error=_classify, before_attempt=self.on_request,
                    token_reservation=max(1, (len(prompt.encode("utf-8")) + 3) // 4),
                    token_status="BYTE_DIV_4_ESTIMATE",
                    response_tokens=lambda result: getattr(result, "total_tokens", None),
                )
            count = getattr(counted, "total_tokens", None)
            if type(count) is not int or count < 0:
                raise SemanticPlannerRequestError("token_count_invalid")
            if count > self.max_input_tokens:
                raise SemanticPlannerRequestError("input_token_budget")
            operation = "semantic_lite_generation"
            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=lite_transport_schema(),
                max_output_tokens=self.max_output_tokens,
                temperature=None if self.model == "gemini-3.5-flash-lite" else 0,
            )
            with ai_request_context(item_id=clause.clause_id, correlation_id=correlation_id):
                response = self.runtime.request(
                    lambda: self._client().models.generate_content(
                        model=self.model, contents=prompt, config=config,
                    ), model=self.model, operation=operation,
                    max_attempts=self.max_attempts, initial_backoff_seconds=2.0,
                    max_backoff_seconds=4.0, classify_error=_classify,
                    before_attempt=self.on_request,
                    token_reservation=count + self.max_output_tokens,
                    token_status="COUNTED_PLUS_OUTPUT_RESERVATION",
                    response_tokens=lambda result: getattr(getattr(result, "usage_metadata", None),
                                                           "prompt_token_count", None),
                    response_output_tokens=lambda result: getattr(getattr(result, "usage_metadata", None),
                                                                  "candidates_token_count", None),
                )
        except SemanticPlannerRequestError:
            raise
        except Exception as exc:
            failure = _classify(exc)
            raise SemanticPlannerRequestError(
                failure.category, operation=operation, http_status=failure.http_status,
                retryable=failure.retryable, correlation_id=correlation_id,
            ) from None
        if any(getattr(getattr(item, "finish_reason", None), "value",
                       getattr(item, "finish_reason", None)) == "MAX_TOKENS"
               for item in (getattr(response, "candidates", None) or [])):
            raise SemanticPlannerRequestError("provider_output_budget_exhausted")
        try:
            return LiteProposal.model_validate_json(response.text)
        except (ValidationError, ValueError, TypeError, AttributeError):
            raise SemanticPlannerRequestError("provider_invalid_response") from None
