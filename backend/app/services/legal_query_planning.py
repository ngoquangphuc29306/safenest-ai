"""Deterministic, source-grounded issue extraction and retrieval query planning."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID

from app.schemas.contract_legal_queries import (
    ContractClause,
    LegalIssueAttribute,
    LegalIssueEvidence,
    LegalIssueSourceSpan,
    LegalQueryPlan,
    PlannedLegalQuery,
)

PLANNER_VERSION = "legal-query-planner-v1"


@dataclass(frozen=True)
class LegalQueryPlanningBudget:
    """Configurable diagnostic defaults; callers can tune without changing code."""

    max_issues_per_clause: int = 8
    max_queries_per_clause: int = 3
    max_planner_calls_per_contract: int = 8
    max_queries_per_contract: int = 12
    max_input_tokens_per_call: int = 1024
    max_output_tokens_per_call: int = 384
    max_input_tokens_per_contract: int = 8192
    max_output_tokens_per_contract: int = 3072

    def __post_init__(self) -> None:
        if min(
            self.max_issues_per_clause,
            self.max_queries_per_clause,
            self.max_planner_calls_per_contract,
            self.max_queries_per_contract,
            self.max_input_tokens_per_call,
            self.max_output_tokens_per_call,
            self.max_input_tokens_per_contract,
            self.max_output_tokens_per_contract,
        ) <= 0:
            raise ValueError("query planning budgets must be positive")


# Specific patterns precede broad ones. Each issue remains a retrieval topic,
# not a legal conclusion.
_ISSUE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("deposit_loss", (r"mất\s+(?:toàn bộ\s+)?(?:tiền\s+)?cọc", r"không\s+hoàn\s+(?:trả\s+)?(?:tiền\s+)?cọc")),
    ("deposit_deduction_refund", (
        r"khấu\s+trừ[^.\n;]*cọc",
        r"(?:hoàn\s+(?:trả\s+)?|trả\s+lại)[^.\n;]*(?:tiền\s+)?cọc",
        r"hoàn\s+trả[^.\n;]*phần\s+còn\s+lại",
    )),
    ("termination_notice", (r"(?:thông\s+báo|báo\s+trước)[^.\n;]*(?:chấm\s+dứt|trả\s+phòng|hợp\s+đồng)?", r"chấm\s+dứt(?:\s+hợp\s+đồng)?")),
    ("room_access", (r"(?:vào\s+phòng|quyền\s+vào\s+phòng|phá\s+khóa|mở\s+khóa)[^.\n;]*",)),
    ("repair", (r"(?:sửa\s+chữa|bảo\s+trì|hư\s+hỏng)[^.\n;]*",)),
    ("compensation", (r"(?:bồi\s+thường|thiệt\s+hại)[^.\n;]*",)),
    ("rent_service_adjustment", (r"(?:tăng|điều\s+chỉnh)[^.\n;]*(?:giá\s+thuê|tiền\s+thuê|phí|dịch\s+vụ)[^.\n;]*", r"(?:phí\s+dịch\s+vụ|giá\s+thuê)[^.\n;]*")),
    ("house_rules", (r"(?:nội\s+quy|quy\s+định\s+(?:nhà\s+trọ|khu\s+trọ))[^.\n;]*",)),
    ("electricity_water_charges", (r"(?:tiền\s+điện|giá\s+điện|tiền\s+nước|giá\s+nước)[^.\n;]*",)),
    ("tenant_obligation", (r"(?:bên\s+thuê|người\s+thuê)[^.\n;]*(?:phải|có\s+trách\s+nhiệm|không\s+được)[^.\n;]*",)),
    ("landlord_obligation", (r"(?:bên\s+cho\s+thuê|chủ\s+nhà)[^.\n;]*(?:phải|có\s+trách\s+nhiệm|cam\s+kết)[^.\n;]*",)),
)
_ACTOR = re.compile(r"\b(?:bên\s+thuê|người\s+thuê|bên\s+cho\s+thuê|chủ\s+nhà)\b", re.IGNORECASE)
_MODALITY = re.compile(r"\b(?:phải|được|có\s+quyền|có\s+trách\s+nhiệm|không\s+được|cam\s+kết|chịu)\b", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:nếu|khi|trong\s+trường\s+hợp|với\s+điều\s+kiện)\b[^.;\n]*", re.IGNORECASE)
_EXCEPTION = re.compile(r"\b(?:trừ|ngoại\s+trừ|trừ\s+trường\s+hợp|ngoại\s+lệ)\b[^.;\n]*", re.IGNORECASE)
_AMOUNT = re.compile(r"(?:\d[\d.,]*(?:\s*(?:đồng|vnđ|vnd|%|kwh|m³))?|một\s+tháng\s+tiền\s+thuê)", re.IGNORECASE)
_TIME = re.compile(r"(?:\d+\s*(?:ngày|tháng|năm|giờ)|\b(?:hằng\s+tháng|mỗi\s+tháng|trước\s+ngày)\b[^.;\n]*)", re.IGNORECASE)
_CONSEQUENCE = re.compile(r"\b(?:mất|khấu\s+trừ|hoàn\s+trả|bồi\s+thường|chấm\s+dứt|phạt|trả\s+lại)\b[^.;\n]*", re.IGNORECASE)
_IDENTIFIER = re.compile(
    r"(?i:\b(?:điều|khoản)\s*\d+|\bđiểm\s*[a-zđ](?=\s|$)|\b\d+/\d{4}/[\w-]+"
    r"|\b(?:nghị\s+định|thông\s+tư|quyết\s+định)\s+(?:số|\d))"
    r"|\b(?:Bộ\s+luật|Luật)\s+[A-ZÀ-Ỹ][a-zà-ỹ]+"
)
_QUERY_TEXT = {
    "deposit_loss": "Pháp luật quy định những điều kiện, trường hợp ngoại lệ và hậu quả nào liên quan đến việc mất tiền đặt cọc khi chấm dứt thuê phòng?",
    "deposit_deduction_refund": "Pháp luật quy định căn cứ khấu trừ, thời hạn và nghĩa vụ hoàn trả tiền đặt cọc trong quan hệ thuê phòng như thế nào?",
    "termination_notice": "Pháp luật quy định quyền, nghĩa vụ, thời hạn thông báo và các điều kiện chấm dứt hợp đồng thuê phòng như thế nào?",
    "room_access": "Pháp luật quy định điều kiện, giới hạn và trường hợp khẩn cấp đối với việc bên cho thuê vào phòng thuê hoặc xử lý khóa cửa như thế nào?",
    "repair": "Pháp luật phân định nghĩa vụ sửa chữa, bảo trì và các ngoại lệ trong quan hệ thuê phòng như thế nào?",
    "compensation": "Pháp luật quy định căn cứ, phạm vi và điều kiện bồi thường thiệt hại trong quan hệ thuê phòng như thế nào?",
    "rent_service_adjustment": "Pháp luật quy định điều kiện, cách thông báo và giới hạn đối với việc điều chỉnh tiền thuê hoặc phí dịch vụ như thế nào?",
    "house_rules": "Pháp luật quy định việc ban hành, thay đổi và áp dụng nội quy nhà trọ cùng quyền, nghĩa vụ của các bên như thế nào?",
    "electricity_water_charges": "Pháp luật quy định cách xác định, thông báo và thu tiền điện, tiền nước trong quan hệ thuê phòng như thế nào?",
    "tenant_obligation": "Pháp luật quy định nghĩa vụ của bên thuê và các điều kiện, ngoại lệ liên quan trong tình huống này như thế nào?",
    "landlord_obligation": "Pháp luật quy định nghĩa vụ của bên cho thuê và các điều kiện, ngoại lệ liên quan trong tình huống này như thế nào?",
}


def _source_identity(clause: ContractClause) -> str:
    value = "\n".join(
        f"{segment.page_number}:{segment.block_index}:{segment.start_offset}:{segment.end_offset}:"
        f"{segment.source_sha256 or hashlib.sha256(segment.source_text.encode()).hexdigest()}"
        for segment in clause.source_segments
    )
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _span_refs(clause: ContractClause, start: int, end: int) -> list[LegalIssueSourceSpan]:
    refs: list[LegalIssueSourceSpan] = []
    base = 0
    for index, segment in enumerate(clause.source_segments):
        seg_start, seg_end = base, base + len(segment.source_text)
        overlap_start, overlap_end = max(start, seg_start), min(end, seg_end)
        if overlap_start < overlap_end:
            local_start, local_end = overlap_start - seg_start, overlap_end - seg_start
            text = segment.source_text[local_start:local_end]
            refs.append(LegalIssueSourceSpan(
                page_number=segment.page_number, block_index=segment.block_index,
                start_offset=segment.start_offset + local_start,
                end_offset=segment.start_offset + local_end, source_text=text,
                source_sha256=segment.source_sha256, segment_index=index,
            ))
        base = seg_end + (1 if index + 1 < len(clause.source_segments) else 0)
    return refs


def validate_issue_spans(clause: ContractClause, issue: LegalIssueEvidence) -> bool:
    if issue.contract_id != clause.contract_id or issue.clause_id != clause.clause_id:
        return False
    for span in [*issue.source_spans, *(ref for field in (
        issue.actors, issue.actions, issue.modalities, issue.conditions, issue.exceptions,
        issue.amounts, issue.time_periods, issue.consequences,
    ) for item in field for ref in item.source_spans)]:
        if span.segment_index >= len(clause.source_segments):
            return False
        segment = clause.source_segments[span.segment_index]
        if (segment.page_number != span.page_number or segment.block_index != span.block_index
                or segment.source_sha256 != span.source_sha256):
            return False
        start = span.start_offset - segment.start_offset
        end = span.end_offset - segment.start_offset
        if start < 0 or end > len(segment.source_text) or segment.source_text[start:end] != span.source_text:
            return False
    return True


def _context_range(text: str, start: int, end: int) -> tuple[int, int]:
    left = max(text.rfind(mark, 0, start) for mark in (".", ";", "\n")) + 1
    # A quote may already include its terminal delimiter. Do not pull in the next sentence.
    if end > start and text[end - 1] in ".;\n" and (
        text[end - 1] != "." or end == len(text) or text[end].isspace()
    ):
        return left, end - 1
    following = [position for mark in (".", ";", "\n")
                 if (position := text.find(mark, end)) >= 0]
    right = min(following) if following else len(text)
    return left, right


def _attributes(clause: ContractClause, pattern: re.Pattern[str],
                ranges: list[tuple[int, int]]) -> list[LegalIssueAttribute]:
    output = []
    for start, end in ranges:
        for match in pattern.finditer(clause.source_text, start, end):
            refs = _span_refs(clause, match.start(), match.end())
            if refs:
                output.append(LegalIssueAttribute(value=match.group(), source_spans=refs))
    return output[:8]


class LegalIssueExtractor:
    """Extracts only recognizable issue phrases and attributes with exact source spans."""

    def extract(self, clause: ContractClause, *, ocr_run_id: UUID | None = None) -> list[LegalIssueEvidence]:
        blockers = clause.query_generation_blockers
        issues = []
        for issue_code, patterns in _ISSUE_PATTERNS:
            matches = []
            for raw in patterns:
                matches.extend(re.finditer(raw, clause.source_text, re.IGNORECASE))
            matches.sort(key=lambda item: (item.start(), item.end()))
            if not matches:
                continue
            # One issue record per distinct source-grounded topic. Keep all occurrence spans.
            raw_spans = []
            for match in matches[:16]:
                refs = _span_refs(clause, match.start(), match.end())
                if refs:
                    raw_spans.extend(refs)
            if not raw_spans:
                continue
            contexts = list(dict.fromkeys(_context_range(clause.source_text, match.start(), match.end())
                                          for match in matches[:16]))
            identity = hashlib.sha256((clause.clause_id + issue_code + "|".join(
                f"{item.page_number}:{item.block_index}:{item.start_offset}:{item.end_offset}"
                for item in raw_spans
            )).encode()).hexdigest()
            issue = LegalIssueEvidence(
                issue_id=identity, contract_id=clause.contract_id, ocr_run_id=ocr_run_id,
                clause_id=clause.clause_id, issue_code=issue_code, source_spans=raw_spans[:16],
                actors=_attributes(clause, _ACTOR, contexts), actions=[LegalIssueAttribute(
                    value=span.source_text, source_spans=[span],
                ) for span in raw_spans[:8]], modalities=_attributes(clause, _MODALITY, contexts),
                conditions=_attributes(clause, _CONDITION, contexts),
                exceptions=_attributes(clause, _EXCEPTION, contexts),
                amounts=_attributes(clause, _AMOUNT, contexts), time_periods=_attributes(clause, _TIME, contexts),
                consequences=_attributes(clause, _CONSEQUENCE, contexts),
                status="uncertain" if blockers else "ready",
                review_flags=blockers.copy(),
            )
            if validate_issue_spans(clause, issue):
                issues.append(issue)
        return issues


def _query_id(clause: ContractClause, issue: LegalIssueEvidence) -> str:
    return hashlib.sha256(f"{clause.clause_id}:{issue.issue_id}:{PLANNER_VERSION}".encode()).hexdigest()


def _issue_qualifiers(issue: LegalIssueEvidence) -> list[str]:
    return list(dict.fromkeys(
        attr.value for group in (issue.conditions, issue.exceptions, issue.amounts, issue.time_periods)
        for attr in group
    ))


def _has_distinct_binding(left: PlannedLegalQuery, right: PlannedLegalQuery) -> bool:
    return (left.covers_issue_ids != right.covers_issue_ids or left.source_spans != right.source_spans)


class LegalQueryPlanner:
    def __init__(self, budget: LegalQueryPlanningBudget | None = None,
                 extractor: LegalIssueExtractor | None = None) -> None:
        self.budget = budget or LegalQueryPlanningBudget()
        self.extractor = extractor or LegalIssueExtractor()

    def plan_contract(self, clauses: list[ContractClause], *,
                      ocr_run_id: UUID | None = None) -> list[LegalQueryPlan]:
        if len({clause.contract_id for clause in clauses}) > 1:
            raise ValueError("contract query planning cannot mix contract identities")
        plans = [self.plan_clause(clause, ocr_run_id=ocr_run_id) for clause in clauses]
        seen: dict[str, list[tuple[int, int]]] = {}
        total = 0
        revised = []
        for plan in plans:
            queries = []
            flags = set(plan.review_flags)
            for query in plan.planned_queries:
                key = unicodedata.normalize("NFC", " ".join(query.text.casefold().split()))
                prior = seen.get(key, [])
                if prior:
                    # Keep distinct clause provenance; surface the duplicate for review.
                    flags.add("CROSS_CLAUSE_DUPLICATE_QUERY_RETAINED")
                    query = query.model_copy(update={
                        "validation_flags": sorted(set(query.validation_flags) | {
                            "CROSS_CLAUSE_DUPLICATE_QUERY_RETAINED",
                        }),
                    })
                if total >= self.budget.max_queries_per_contract:
                    flags.add("CONTRACT_QUERY_BUDGET_EXCEEDED")
                    break
                total += 1
                queries.append(query)
                seen.setdefault(key, []).append((len(revised), len(queries) - 1))
            covered = {issue_id for item in queries for issue_id in item.covers_issue_ids}
            uncovered = sorted(set(plan.uncovered_issue_ids) | {
                issue.issue_id for issue in plan.issues if issue.issue_id not in covered
            })
            status = "blocked" if plan.status == "blocked" else (
                "partial" if plan.status == "partial" or uncovered
                or "CONTRACT_QUERY_BUDGET_EXCEEDED" in flags else "ready"
            )
            revised.append(plan.model_copy(update={
                "planned_queries": queries, "uncovered_issue_ids": uncovered,
                "status": status, "review_flags": sorted(flags),
            }))
        return revised

    def plan_clause(self, clause: ContractClause, *,
                    ocr_run_id: UUID | None = None) -> LegalQueryPlan:
        issues = self.extractor.extract(clause, ocr_run_id=ocr_run_id)
        blockers = clause.query_generation_blockers
        if not issues:
            blockers = sorted(set(blockers) | {"NO_SOURCE_GROUNDED_LEGAL_ISSUE"})
        if blockers or any(issue.status != "ready" for issue in issues):
            return LegalQueryPlan(
                contract_id=clause.contract_id, ocr_run_id=ocr_run_id, clause_id=clause.clause_id,
                source_identity_sha256=_source_identity(clause), status="blocked", issues=issues,
                uncovered_issue_ids=[issue.issue_id for issue in issues], review_flags=blockers,
            )
        eligible = issues[:self.budget.max_issues_per_clause]
        omitted = issues[self.budget.max_issues_per_clause:]
        selected = eligible[:self.budget.max_queries_per_clause]
        queries: list[PlannedLegalQuery] = []
        seen: dict[str, PlannedLegalQuery] = {}
        flags: set[str] = set()
        for issue in selected:
            query_text = _QUERY_TEXT.get(issue.issue_code)
            if not query_text or _IDENTIFIER.search(query_text):
                flags.add("QUERY_TEMPLATE_INVALID_OR_IDENTIFIER_UNVERIFIED")
                continue
            query = PlannedLegalQuery(
                query_id=_query_id(clause, issue), clause_id=clause.clause_id, text=query_text,
                covers_issue_ids=[issue.issue_id], source_spans=issue.source_spans,
                preserved_qualifiers=_issue_qualifiers(issue),
            )
            key = unicodedata.normalize("NFC", " ".join(query.text.casefold().split()))
            previous = seen.get(key)
            if previous:
                # Same clause and exact same template: merge only while keeping all issue bindings.
                merged = previous.model_copy(update={
                    "covers_issue_ids": list(dict.fromkeys([*previous.covers_issue_ids, issue.issue_id])),
                    "source_spans": list(dict.fromkeys([*previous.source_spans, *issue.source_spans]))[:16],
                    "preserved_qualifiers": list(dict.fromkeys([
                        *previous.preserved_qualifiers, *_issue_qualifiers(issue),
                    ]))[:16],
                })
                queries[queries.index(previous)] = merged
                seen[key] = merged
            else:
                seen[key] = query
                queries.append(query)
        covered = {issue_id for query in queries for issue_id in query.covers_issue_ids}
        uncovered = sorted({issue.issue_id for issue in [*omitted, *eligible] if issue.issue_id not in covered})
        if omitted:
            flags.add("ISSUE_BUDGET_EXCEEDED")
        if uncovered:
            flags.add("QUERY_BUDGET_OR_VALIDATION_LEFT_ISSUES_UNCOVERED")
        # Any unsupported premise in a deterministic template is an implementation error; fail closed.
        if any(_IDENTIFIER.search(query.text) for query in queries):
            flags.add("UNVERIFIED_LEGAL_IDENTIFIER")
        status = "partial" if uncovered or flags else "ready"
        if len(queries) > self.budget.max_queries_per_contract:
            queries = queries[:self.budget.max_queries_per_contract]
            flags.add("CONTRACT_QUERY_BUDGET_EXCEEDED")
            status = "partial"
        return LegalQueryPlan(
            contract_id=clause.contract_id, ocr_run_id=ocr_run_id, clause_id=clause.clause_id,
            source_identity_sha256=_source_identity(clause), status=status, issues=issues,
            planned_queries=queries, uncovered_issue_ids=uncovered, review_flags=sorted(flags),
        )
