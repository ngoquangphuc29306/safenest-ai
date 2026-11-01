"""Deterministic grounding adapter for the opt-in compact Gemini proposal."""

from __future__ import annotations

import re

from app.integrations.ai.gemini_semantic_query_planner import (
    SemanticAttributeProposal,
    SemanticIssueProposal,
    SemanticPlanProposal,
    SemanticQueryProposal,
    SemanticSourceQuote,
)
from app.integrations.ai.gemini_semantic_query_planner_lite import LiteProposal
from app.schemas.contract_legal_queries import ContractClause, LegalQueryPlan
from app.services.legal_query_planning import (
    _ACTOR,
    _AMOUNT,
    _CONDITION,
    _CONSEQUENCE,
    _EXCEPTION,
    _MODALITY,
    _TIME,
    _context_range,
)
from app.services.semantic_legal_query_planning import (
    GeminiSemanticLegalQueryPlanner,
    _normalized,
)

LITE_PLANNER_VERSION = "gemini-semantic-query-planner-v2-lite"
_ATTRIBUTE_PATTERNS = {
    "actors": _ACTOR, "modalities": _MODALITY, "conditions": _CONDITION,
    "exceptions": _EXCEPTION, "amounts": _AMOUNT,
    "time_periods": _TIME, "consequences": _CONSEQUENCE,
}
_NOTICE = re.compile(r"\b(?:thông\s*báo|báo\s*trước|báo\s+cho)\b", re.IGNORECASE)
_NOTIFICATION_METHODS = {
    "message": re.compile(r"\b(?:tin\s*nhắn|sms)\b", re.IGNORECASE),
    "phone_call": re.compile(r"\b(?:gọi\s*điện(?:\s*thoại)?|(?:qua|bằng)\s*điện\s*thoại)\b",
                             re.IGNORECASE),
    "email": re.compile(r"\b(?:email|e-mail|thư\s*điện\s*tử)\b", re.IGNORECASE),
    "zalo": re.compile(r"\bzalo\b", re.IGNORECASE),
    "written": re.compile(r"\bvăn\s*bản\b", re.IGNORECASE),
}


def _notification_methods(text: str) -> set[str]:
    found = {name for name, pattern in _NOTIFICATION_METHODS.items() if pattern.search(text)}
    # "tin nhắn điện thoại" is a message, not a voice call.
    if "message" in found and "phone_call" in found and "gọi" not in text.casefold():
        found.discard("phone_call")
    return found


def _bind_quote(clause: ContractClause, text: str) -> tuple[SemanticSourceQuote, dict]:
    """Resolve one exact occurrence in one verified OCR segment, or fail closed."""
    found = [(index, offset) for index, segment in enumerate(clause.source_segments)
             for offset in _occurrences(segment.source_text, text)]
    if len(found) != 1:
        raise ValueError("quote_unmatched_or_ambiguous")
    index, offset = found[0]
    segment = clause.source_segments[index]
    if not segment.source_sha256:
        raise ValueError("quote_source_hash_missing")
    quote = SemanticSourceQuote(segment_index=index, start_offset=offset,
                                end_offset=offset + len(text), exact_quote=text)
    attributes = {name: [] for name in (*_ATTRIBUTE_PATTERNS, "actions")}
    context_start, context_end = _context_range(segment.source_text, offset, offset + len(text))
    for name, pattern in _ATTRIBUTE_PATTERNS.items():
        for match in pattern.finditer(segment.source_text, context_start, context_end):
            if match.start() < offset or match.end() > offset + len(text):
                raise ValueError("quote_omits_source_qualifier")
            local = match.start() - offset
            source = SemanticSourceQuote(
                segment_index=index, start_offset=match.start(), end_offset=match.end(),
                exact_quote=text[local:local + len(match.group())],
            )
            attributes[name].append(SemanticAttributeProposal(value=match.group(), source=source))
    return quote, attributes


def _occurrences(source: str, quote: str):
    offset = source.find(quote)
    while offset >= 0:
        yield offset
        offset = source.find(quote, offset + 1)


class GeminiSemanticLiteLegalQueryPlanner(GeminiSemanticLegalQueryPlanner):
    """Convert compact output into the existing strict evidence and query validator."""

    def validate_proposal(self, clause: ContractClause, proposal: LiteProposal, *,
                          ocr_run_id=None) -> LegalQueryPlan:
        if clause.query_generation_blockers or any(
            segment.source_sha256 is None for segment in clause.source_segments
        ):
            return self._blocked(clause, ocr_run_id, [], ["LITE_SOURCE_BLOCKED"])
        issues = []
        original_to_valid: dict[int, int] = {}
        rejected: list[int] = []
        for index, item in enumerate(proposal.issues):
            try:
                source, attributes = _bind_quote(clause, item.exact_quote)
                issues.append(SemanticIssueProposal(
                    issue_code=item.issue_code, evidence=[source], **attributes,
                ))
                original_to_valid[index] = len(issues) - 1
            except ValueError:
                rejected.append(index)
        flags = {f"LITE_ISSUE_{index}_QUOTE_GROUNDING_FAILED" for index in rejected}
        if rejected:
            flags.update({"LITE_QUOTE_GROUNDING_FAILED", "LITE_REJECTED_ISSUES_REQUIRE_REVIEW"})
        if not issues:
            return self._blocked(clause, ocr_run_id, [], sorted(flags | {
                "NO_SOURCE_GROUNDED_LEGAL_ISSUE",
            }))
        eligible_queries = []
        for index, item in enumerate(proposal.queries):
            if not item.issue_indexes or any(i not in original_to_valid for i in item.issue_indexes):
                flags.add(f"LITE_QUERY_{index}_REFERENCES_REJECTED_ISSUE")
                continue
            eligible_queries.append(SemanticQueryProposal(
                text=item.text, issue_indexes=[original_to_valid[i] for i in item.issue_indexes],
            ))
        full = SemanticPlanProposal(
            status="partial" if rejected and proposal.status == "ready" else proposal.status,
            issues=issues, queries=eligible_queries,
        )
        plan = super().validate_proposal(clause, full, ocr_run_id=ocr_run_id)
        if plan.status == "blocked":
            return plan.model_copy(update={"planner_version": LITE_PLANNER_VERSION,
                                           "review_flags": sorted(set(plan.review_flags) | flags)})
        issue_map = {issue.issue_id: issue for issue in plan.issues}
        quote_by_issue_id = {
            plan.issues[new_index].issue_id: proposal.issues[old_index].exact_quote
            for old_index, new_index in original_to_valid.items()
        }
        retained = []
        for query in plan.planned_queries:
            covered = [issue_map[issue_id] for issue_id in query.covers_issue_ids]
            required_methods = set().union(*(
                _notification_methods(quote_by_issue_id[issue.issue_id])
                if _NOTICE.search(quote_by_issue_id[issue.issue_id]) else set()
                for issue in covered
            ))
            if not required_methods <= _notification_methods(query.text):
                flags.add("LITE_QUERY_NOTIFICATION_METHOD_DROPPED")
                continue
            if any(_normalized(attr.value) not in _normalized(query.text)
                   for issue in covered for attr in issue.consequences):
                flags.add("LITE_QUERY_CONSEQUENCE_DROPPED")
                continue
            method_phrases = [match.group() for name in sorted(required_methods)
                              if (match := _NOTIFICATION_METHODS[name].search(query.text))]
            preserved = list(dict.fromkeys([*query.preserved_qualifiers, *method_phrases]))
            if len(preserved) > 16:
                flags.add("LITE_QUERY_QUALIFIER_BUDGET_EXCEEDED")
                continue
            retained.append(query.model_copy(update={"preserved_qualifiers": preserved}))
        covered_ids = {issue_id for query in retained for issue_id in query.covers_issue_ids}
        uncovered = sorted(issue.issue_id for issue in plan.issues if issue.issue_id not in covered_ids)
        all_flags = sorted(set(plan.review_flags) | flags)
        status = "partial" if all_flags or uncovered or plan.status == "partial" else "ready"
        return LegalQueryPlan.model_validate({
            **plan.model_dump(mode="python"), "planner_version": LITE_PLANNER_VERSION,
            "planned_queries": retained, "uncovered_issue_ids": uncovered,
            "review_flags": all_flags, "status": status,
        })

    @staticmethod
    def _blocked(clause, ocr_run_id, issues, flags):
        plan = GeminiSemanticLegalQueryPlanner._blocked(clause, ocr_run_id, issues, flags)
        return plan.model_copy(update={"planner_version": LITE_PLANNER_VERSION})
