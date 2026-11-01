"""Deterministic validation and Self-Correction-compatible contracts for Gemini plans."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from uuid import UUID

from app.integrations.ai.gemini_semantic_query_planner import (
    GeminiSemanticQueryPlannerProvider,
    SemanticPlannerRequestError,
    SemanticPlanProposal,
    SemanticSourceQuote,
)
from app.schemas.contract_legal_queries import (
    ContractClause,
    LegalIssueAttribute,
    LegalIssueEvidence,
    LegalIssueSourceSpan,
    LegalQueryPlan,
    PlannedLegalQuery,
    QueryRewriteProposal,
    SelfCorrectionBudget,
)
from app.services.legal_query_planning import _IDENTIFIER, _query_id, _source_identity

SEMANTIC_PLANNER_VERSION = "gemini-semantic-query-planner-v2"
_PRESUPPOSITION = re.compile(r"(?i)\b(?:được phép|hợp pháp|trái pháp luật|có quyền đương nhiên)\b")


def _stable_id(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def _span(clause: ContractClause, quote: SemanticSourceQuote) -> LegalIssueSourceSpan:
    if quote.segment_index >= len(clause.source_segments):
        raise ValueError("source_segment_invalid")
    segment = clause.source_segments[quote.segment_index]
    if quote.end_offset <= quote.start_offset or quote.end_offset > len(segment.source_text):
        raise ValueError("source_offsets_invalid")
    exact = segment.source_text[quote.start_offset:quote.end_offset]
    if exact != quote.exact_quote or not segment.source_sha256:
        raise ValueError("source_quote_or_hash_invalid")
    return LegalIssueSourceSpan(
        page_number=segment.page_number, block_index=segment.block_index,
        start_offset=segment.start_offset + quote.start_offset,
        end_offset=segment.start_offset + quote.end_offset, source_text=exact,
        source_sha256=segment.source_sha256, segment_index=quote.segment_index,
    )


def _attributes(clause: ContractClause, proposals) -> list[LegalIssueAttribute]:
    result = []
    for item in proposals:
        source = _span(clause, item.source)
        # Attribute text must itself be an exact OCR substring.
        if item.value != source.source_text:
            raise ValueError("attribute_not_exact_source_quote")
        result.append(LegalIssueAttribute(value=item.value, source_spans=[source]))
    return result


def _normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[\wÀ-ỹ]+", _normalized(value)))


def validate_rewrite(
    *, original: PlannedLegalQuery, proposal: QueryRewriteProposal,
    plan: LegalQueryPlan, history: list[str], budget: SelfCorrectionBudget,
) -> tuple[bool, str | None]:
    """Validate a proposed rewrite before any future re-embedding/retrieval."""
    if (proposal.root_query_id != (original.root_query_id or original.query_id)
            or proposal.parent_query_id != original.query_id
            or proposal.contract_id != plan.contract_id or proposal.ocr_run_id != plan.ocr_run_id
            or proposal.clause_id != plan.clause_id
            or proposal.issue_ids != original.covers_issue_ids
            or proposal.source_identity_sha256 != plan.source_identity_sha256
            or proposal.source_spans != original.source_spans
            or proposal.rewrite_depth != original.rewrite_depth + 1):
        return False, "QUERY_LINEAGE_MISMATCH"
    if proposal.rewrite_depth > budget.max_rewrites_per_root:
        return False, "REWRITE_BUDGET_EXCEEDED"
    if _IDENTIFIER.search(proposal.text) or _PRESUPPOSITION.search(proposal.text):
        return False, "REWRITE_UNSUPPORTED_IDENTIFIER_OR_PREMISE"
    text_tokens, original_tokens = _tokens(proposal.text), _tokens(original.text)
    if not text_tokens or not original_tokens:
        return False, "REWRITE_SIMILARITY_INVALID"
    if any(_normalized(proposal.text) == _normalized(item) for item in history):
        return False, "REWRITE_LOOP_DETECTED"
    similarity = len(text_tokens & original_tokens) / len(text_tokens | original_tokens)
    if not budget.minimum_similarity <= similarity <= budget.maximum_similarity:
        return False, "REWRITE_SIMILARITY_OUT_OF_RANGE"
    qualifiers = original.preserved_qualifiers
    if any(_normalized(value) not in _normalized(proposal.text) for value in qualifiers):
        return False, "REWRITE_QUALIFIER_DROPPED"
    return True, None


class SelfCorrectionQueryGuard:
    """In-memory bounded guard for a future caller; no retrieval loop is performed."""

    def __init__(self, budget: SelfCorrectionBudget | None = None):
        self.budget = budget or SelfCorrectionBudget()
        self._accepted = 0
        self._history: dict[str, list[str]] = {}

    def validate(self, original: PlannedLegalQuery, proposal: QueryRewriteProposal,
                 plan: LegalQueryPlan) -> tuple[bool, str | None]:
        if self._accepted >= self.budget.max_rewrites_per_contract:
            return False, "CONTRACT_REWRITE_BUDGET_EXCEEDED"
        root_id = original.root_query_id or original.query_id
        history = [original.text, *self._history.get(root_id, [])]
        accepted, reason = validate_rewrite(
            original=original, proposal=proposal, plan=plan, history=history, budget=self.budget,
        )
        if accepted:
            self._accepted += 1
            self._history.setdefault(root_id, []).append(proposal.text)
        return accepted, reason


class GeminiSemanticLegalQueryPlanner:
    """Opt-in semantic planner; deterministic v1 remains the production default."""

    def __init__(self, provider: GeminiSemanticQueryPlannerProvider,
                 *, max_queries_per_clause: int = 3,
                 max_queries_per_contract: int = 12,
                 max_planner_calls_per_contract: int = 8,
                 max_input_token_reservation_per_contract: int = 8192):
        if min(max_queries_per_clause, max_queries_per_contract, max_planner_calls_per_contract,
               max_input_token_reservation_per_contract) <= 0:
            raise ValueError("semantic planner budgets must be positive")
        self.provider = provider
        self.max_queries_per_clause = max_queries_per_clause
        self.max_queries_per_contract = max_queries_per_contract
        self.max_planner_calls_per_contract = max_planner_calls_per_contract
        self.max_input_token_reservation_per_contract = max_input_token_reservation_per_contract

    def plan_contract(self, clauses: list[ContractClause], *,
                      ocr_run_id: UUID | None = None) -> list[LegalQueryPlan]:
        if len({clause.contract_id for clause in clauses}) > 1:
            raise ValueError("contract query planning cannot mix contract identities")
        plans = []
        total = 0
        calls = 0
        input_reservation = 0
        for clause in clauses:
            estimate = (len(clause.source_text.encode("utf-8")) + 3) // 4 + 256
            if clause.query_generation_blockers:
                plan = self.plan_clause(clause, ocr_run_id=ocr_run_id)
            elif calls >= self.max_planner_calls_per_contract:
                plan = self._blocked(clause, ocr_run_id, [], ["CONTRACT_PLANNER_CALL_BUDGET_EXCEEDED"])
            elif input_reservation + estimate > self.max_input_token_reservation_per_contract:
                plan = self._blocked(clause, ocr_run_id, [], ["CONTRACT_INPUT_TOKEN_BUDGET_EXCEEDED"])
            else:
                calls += 1
                input_reservation += estimate
                plan = self.plan_clause(clause, ocr_run_id=ocr_run_id)
            if total + len(plan.planned_queries) > self.max_queries_per_contract:
                allowed = max(0, self.max_queries_per_contract - total)
                retained = plan.planned_queries[:allowed]
                covered = {issue for query in retained for issue in query.covers_issue_ids}
                uncovered = sorted({issue.issue_id for issue in plan.issues} - covered)
                plan = plan.model_copy(update={
                    "planned_queries": retained, "uncovered_issue_ids": uncovered,
                    "status": "partial" if plan.status != "blocked" else "blocked",
                    "review_flags": sorted(set(plan.review_flags) | {"CONTRACT_QUERY_BUDGET_EXCEEDED"}),
                })
            total += len(plan.planned_queries)
            plans.append(plan)
        return plans

    def plan_clause(self, clause: ContractClause, *,
                    ocr_run_id: UUID | None = None) -> LegalQueryPlan:
        blockers = clause.query_generation_blockers
        if blockers or any(segment.source_sha256 is None for segment in clause.source_segments):
            flags = sorted(set(blockers) | ({"SOURCE_HASH_MISSING"} if not blockers else set()))
            return self._blocked(clause, ocr_run_id, [], flags)
        try:
            proposal = self.provider.propose(clause)
        except SemanticPlannerRequestError as exc:
            return self._blocked(clause, ocr_run_id, [], [f"SEMANTIC_PLANNER_{exc.category.upper()}"])
        return self.validate_proposal(clause, proposal, ocr_run_id=ocr_run_id)

    def validate_proposal(self, clause: ContractClause, proposal: SemanticPlanProposal, *,
                          ocr_run_id: UUID | None = None) -> LegalQueryPlan:
        issues: list[LegalIssueEvidence] = []
        proposal_indexes: list[int | None] = []
        flags: set[str] = set(proposal.uncertainty_codes)
        try:
            for index, item in enumerate(proposal.issues):
                spans = list(dict.fromkeys(_span(clause, quote) for quote in item.evidence))
                attrs = {name: _attributes(clause, getattr(item, name)) for name in (
                    "actors", "actions", "modalities", "conditions", "exceptions", "amounts",
                    "time_periods", "consequences",
                )}
                issue_id = _stable_id(str(clause.contract_id), clause.clause_id, item.issue_code,
                                      *(f"{s.page_number}:{s.block_index}:{s.start_offset}:{s.end_offset}"
                                        for s in spans))
                issues.append(LegalIssueEvidence(
                    issue_id=issue_id, contract_id=clause.contract_id, ocr_run_id=ocr_run_id,
                    clause_id=clause.clause_id, issue_code=item.issue_code, source_spans=spans,
                    status="uncertain" if item.uncertain or item.issue_code == "other" else "ready",
                    review_flags=["SEMANTIC_ISSUE_UNCERTAIN"] if item.uncertain or item.issue_code == "other" else [],
                    **attrs,
                ))
                proposal_indexes.append(index)
        except (ValueError, IndexError):
            return self._blocked(clause, ocr_run_id, issues, ["SEMANTIC_SOURCE_VALIDATION_FAILED"])

        if len(issues) != len(proposal.issues):
            return self._blocked(clause, ocr_run_id, issues, ["SEMANTIC_ISSUE_VALIDATION_FAILED"])
        queries: list[PlannedLegalQuery] = []
        used: set[int] = set()
        for candidate in proposal.queries[:self.max_queries_per_clause]:
            if (not candidate.issue_indexes or any(i < 0 or i >= len(issues) for i in candidate.issue_indexes)
                    or _IDENTIFIER.search(candidate.text) or _PRESUPPOSITION.search(candidate.text)):
                flags.add("SEMANTIC_QUERY_REJECTED")
                continue
            covered_issues = [issues[i] for i in candidate.issue_indexes]
            if any(issue.status != "ready" for issue in covered_issues):
                flags.add("SEMANTIC_QUERY_COVERS_UNCERTAIN_ISSUE")
                continue
            qualifiers = list(dict.fromkeys(
                attr.value for issue in covered_issues
                for field in (issue.actors, issue.actions, issue.modalities, issue.conditions,
                              issue.exceptions, issue.amounts, issue.time_periods)
                for attr in field
            ))
            if any(_normalized(value) not in _normalized(candidate.text) for value in qualifiers):
                flags.add("SEMANTIC_QUERY_QUALIFIER_DROPPED")
                continue
            if any(_normalized(candidate.text) == _normalized(query.text) for query in queries):
                flags.add("SEMANTIC_QUERY_DUPLICATE")
                continue
            refs = list(dict.fromkeys(span for issue in covered_issues for span in issue.source_spans))
            qid = _query_id(clause, covered_issues[0])
            qid = _stable_id(qid, candidate.text, *(issue.issue_id for issue in covered_issues))
            queries.append(PlannedLegalQuery(
                query_id=qid, root_query_id=qid, clause_id=clause.clause_id, text=candidate.text.strip(),
                covers_issue_ids=[issue.issue_id for issue in covered_issues], source_spans=refs[:16],
                preserved_qualifiers=qualifiers,
            ))
            used.update(candidate.issue_indexes)
        # Uncertain model issues are retained in the plan, never silently considered covered.
        uncovered = sorted(issue.issue_id for index, issue in enumerate(issues)
                           if index not in used or issue.status != "ready")
        if len(proposal.queries) > self.max_queries_per_clause:
            flags.add("CLAUSE_QUERY_BUDGET_EXCEEDED")
        if uncovered:
            flags.add("ISSUES_UNCOVERED_OR_UNCERTAIN")
        if proposal.status in {"uncertain", "insufficient_context"}:
            flags.add("SEMANTIC_PLAN_UNCERTAIN")
        status = "blocked" if proposal.status in {"uncertain", "insufficient_context"} else (
            "partial" if flags or uncovered or proposal.status == "partial" else "ready")
        if status == "ready" and not issues:
            status, flags = "blocked", flags | {"NO_SOURCE_GROUNDED_LEGAL_ISSUE"}
        return LegalQueryPlan(
            contract_id=clause.contract_id, ocr_run_id=ocr_run_id, clause_id=clause.clause_id,
            source_identity_sha256=_source_identity(clause), planner_version=SEMANTIC_PLANNER_VERSION,
            status=status, issues=issues, planned_queries=queries if status != "blocked" else [],
            uncovered_issue_ids=uncovered if status != "blocked" else [issue.issue_id for issue in issues],
            review_flags=sorted(flags),
        )

    @staticmethod
    def _blocked(clause: ContractClause, ocr_run_id: UUID | None, issues: list[LegalIssueEvidence],
                 flags: list[str]) -> LegalQueryPlan:
        return LegalQueryPlan(
            contract_id=clause.contract_id, ocr_run_id=ocr_run_id, clause_id=clause.clause_id,
            source_identity_sha256=_source_identity(clause), planner_version=SEMANTIC_PLANNER_VERSION,
            status="blocked", issues=issues,
            uncovered_issue_ids=[issue.issue_id for issue in issues], review_flags=flags,
        )
