"""Worker-facing clause preparation and query-to-evidence orchestration."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Protocol

from app.schemas.contract_legal_queries import (
    ClauseRetrievalResult,
    ClauseSourceSegment,
    ContractClause,
    LegalQuery,
    LegalQueryGeneration,
    QueryRetrievalResult,
)
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    InputQuality,
    UncertaintySpan,
)
from app.services.legal_query_planning import (
    _IDENTIFIER,
    LegalQueryPlanner,
    _source_identity,
    validate_issue_spans,
)
from app.services.legal_retrieval import HybridRetrievalService, validate_expanded_evidence
from app.services.semantic_legal_query_planning import _PRESUPPOSITION, _normalized
from app.services.semantic_legal_query_planning_lite import LITE_PLANNER_VERSION

MAX_CLAUSES = 20
# Guards the cost of splitting only. The 20-clause product limit is applied to the ASSEMBLED clauses (see extract_contract_clauses): OCR may
# return one block per printed line or bullet, so 20 fragments are not 20 clauses.
MAX_FRAGMENTS = 1000


class ContractClauseLimitExceeded(ValueError):
    """More clauses than the MVP reviews. Raised, never truncated: a review that skipped clauses
    must not be mistaken for a complete one. ``code`` is what a worker maps to a failed job."""

    code = "contract_clause_limit_exceeded"
    category = code

    def __init__(self, **counts: int) -> None:
        super().__init__("contract clause limit exceeded")
        # Counts only (for example clauses / fragments and the limit that fired), shown by workers/failure_diagnostics. Never text.
        self.facts = {name: value for name, value in counts.items() if type(value) is int}
MAX_QUERIES_TOTAL = 30
# A literal, not an import of schemas.coverage.MAX_SEGMENTS, so the held-out harness's import closure is unchanged; a test ties the two together.
MAX_SEGMENTS = 50
MAX_EXPANDED_PER_QUERY = 5
_ISSUES = (
    ("deposit", ("đặt cọc", "tiền cọc", "mất cọc")),
    ("termination", ("chấm dứt", "lấy lại phòng", "thu hồi phòng")),
    ("repair", ("sửa chữa", "hư hỏng", "bảo trì")),
    ("compensation", ("bồi thường", "thiệt hại")),
    ("privacy", ("riêng tư", "căn cước", "thư tín", "điện thoại")),
    ("electricity", ("tiền điện", "giá điện", "kwh")),
    ("water", ("tiền nước", "giá nước", "m³")),
    ("tenant_obligation", ("cho thuê lại", "trả tiền thuê", "sử dụng phòng")),
)
_ARTICLE_HEADING = re.compile(
    r"^[ \t]*(?P<marker>Điều[ \t]+(?P<number>[0-9]{1,3})"
    r"(?:[ \t]*[.:\-](?![0-9])|(?=[ \t]*\r?$)))", re.IGNORECASE | re.MULTILINE,
)
_ARTICLE_LIKE = re.compile(r"^[ \t]*Điều\b", re.IGNORECASE | re.MULTILINE)
_NUMBERED_LINE = re.compile(r"^[ \t]*[0-9]{1,3}[.)][ \t]+", re.MULTILINE)
_PARAGRAPH = re.compile(r"[^\r\n]+(?:\r?\n(?!\s*\r?\n)[^\r\n]+)*")
_CONTINUATION = re.compile(r"^(?:trừ|ngoại trừ|ngoại lệ|và|hoặc|nhưng|tuy nhiên|tiếp theo)\b", re.IGNORECASE)
_ARTICLE_HEADING_ONLY = re.compile(
    r"^[ \t]*Điều[ \t]+[0-9]{1,3}[ \t]*[.:\-][ \t]*[^\r\n]{2,100}[ \t]*$",
    re.IGNORECASE,
)
_ARTICLE_PREDICATE = re.compile(
    r"\b(?:phải|được|có quyền|có trách nhiệm|có nghĩa vụ|được phép|thanh toán|"
    r"trả tiền|bàn giao|chịu trách nhiệm|bồi thường|sửa chữa|thông báo|"
    r"chấm dứt|hoàn trả|khấu trừ|giữ lại|phạt vi phạm)\b",
    re.IGNORECASE,
)


def _block_ranges(text: str) -> list[tuple[int, int, str]]:
    headings = list(_ARTICLE_HEADING.finditer(text))
    prefix_end = headings[0].start() if headings else len(text)
    ranges = [(m.start(), m.end(), "paragraph") for m in _PARAGRAPH.finditer(text, 0, prefix_end)]
    ranges.extend(
        (heading.start(), headings[index + 1].start() if index + 1 < len(headings) else len(text),
         "article_heading")
        for index, heading in enumerate(headings)
    )
    # Keep wrapped lines and exceptions inside their explicit article, including blank lines.
    return [(start + len(text[start:end]) - len(text[start:end].lstrip()),
             start + len(text[start:end].rstrip()), method)
            for start, end, method in ranges if text[start:end].strip()]


def _overlaps(block: ExtractedBlock, start: int, end: int) -> bool:
    return any(span.start_offset < end and span.end_offset > start for span in block.uncertainty_spans)


def _flag(clause: ContractClause, flag: str) -> ContractClause:
    return clause.model_copy(update={"review_flags": sorted(set(clause.review_flags) | {flag})})


def _clause_identity(contract_id, segments: list[ClauseSourceSegment]) -> str:
    identity = {
        "contract_id": str(contract_id),
        "segments": [
            [segment.page_number, segment.block_index, segment.start_offset, segment.end_offset,
             segment.source_sha256 or segment.source_text]
            for segment in segments
        ],
    }
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _begins_structural_heading(text: str) -> bool:
    return bool(re.match(r"^[ \t]*Điều\s+[0-9]{1,3}\b", text, re.IGNORECASE))


def _is_heading_only_clause(text: str) -> bool:
    """A single short heading at a page edge can be continued by body text on page two."""
    return ("\n" not in text and bool(_ARTICLE_HEADING_ONLY.fullmatch(text.strip()))
            and not _ARTICLE_PREDICATE.search(text))


def _is_boundary_uncertain(clause: ContractClause, *, trailing: bool) -> bool:
    segment = clause.source_segments[-1] if trailing else clause.source_segments[0]
    text = segment.source_text.rstrip() if trailing else segment.source_text.lstrip()
    if not text:
        return True
    edge = len(segment.source_text.rstrip()) if trailing else len(segment.source_text) - len(segment.source_text.lstrip())
    return any(
        span.end_offset >= edge if trailing else span.start_offset <= edge < span.end_offset
        for span in segment.uncertainty_spans
    )


def _can_join_across_page(left: ContractClause, right: ContractClause,
                          extraction: ContractExtractionResult) -> bool:
    left_segment = left.source_segments[-1]
    right_segment = right.source_segments[0]
    if right_segment.page_number != left_segment.page_number + 1:
        return False
    if "PAGE_COVERAGE_INCOMPLETE" in extraction.assembly_review_flags:
        return False
    if _begins_structural_heading(right.source_text):
        return False
    left_text = left.source_text.rstrip()
    right_text = right.source_text.lstrip()
    if not left_text or not right_text or _is_boundary_uncertain(left, trailing=True) \
            or _is_boundary_uncertain(right, trailing=False):
        return False
    if len(left_text) + len(right_text) + 1 > 20_000:
        return False
    if _is_heading_only_clause(left_text):
        # A terminal article heading with no body is a strong structural continuation cue.
        return True
    if left_text[-1] not in ",;:([{—–-":
        return False
    continuation_item = re.match(
        r"^(?:[a-zđ][.)]|\d{1,3}[.)]|(?:khoản\s+\d+|điểm\s+(?:\d+|[a-zđ]))\b)",
        right_text, re.IGNORECASE,
    )
    return right_text[0].islower() or bool(continuation_item) or bool(_CONTINUATION.match(right_text))


def _join_clauses(left: ContractClause, right: ContractClause) -> ContractClause:
    segments = [*left.source_segments, *right.source_segments]
    source_text = "\n".join(segment.source_text for segment in segments)
    spans = []
    base = 0
    for index, segment in enumerate(segments):
        spans.extend(UncertaintySpan(
            start_offset=base + span.start_offset, end_offset=base + span.end_offset, kind=span.kind,
        ) for span in segment.uncertainty_spans)
        base += len(segment.source_text) + (1 if index + 1 < len(segments) else 0)
    issues = list(dict.fromkeys([*left.legal_issues, *right.legal_issues]))
    return ContractClause(
        clause_id=_clause_identity(left.contract_id, segments), contract_id=left.contract_id,
        source_text=source_text, page_number=segments[0].page_number,
        block_index=segments[0].block_index, start_offset=segments[0].start_offset,
        end_offset=segments[0].end_offset,
        clause_type=left.clause_type if left.clause_type != "unclassified" else right.clause_type,
        legal_issues=issues, review_flags=sorted(set(left.review_flags + right.review_flags)),
        segmentation_method=left.segmentation_method, uncertainty_spans=spans,
        source_segments=segments,
    )


def _can_join_within_page(left: ContractClause, right: ContractClause) -> bool:
    """A fragment with no article heading, after the first article, continues the article before it.

    The splitter already keeps everything between two headings inside ONE block together (blank lines included); this applies the same rule when
    OCR returned the lines or bullets of an article as separate blocks. Refused (so the fragments stay separate, as before) when the right
    fragment itself starts like an article heading or with a connective/exception word, when either edge is OCR-uncertain, or when the result would exceed the clause size limit.
    """
    left_segment, right_segment = left.source_segments[-1], right.source_segments[0]
    if left_segment.page_number != right_segment.page_number:
        return False
    if _begins_structural_heading(right.source_text) or _ARTICLE_HEADING.match(right.source_text):
        return False
    if _CONTINUATION.match(right.source_text.lstrip()):
        return False        # an exception or connective ("Trừ…", "và…") in its own block stays flagged as an unresolved continuation
    if _is_boundary_uncertain(left, trailing=True) or _is_boundary_uncertain(right, trailing=False):
        return False
    return len(left.source_text.rstrip()) + len(right.source_text.lstrip()) + 1 <= 20_000


def _after_same_page_join(clause: ContractClause) -> ContractClause:
    """Give a clause assembled from several blocks the type and issue flag it would have had as a single block."""
    flags = set(clause.review_flags)
    if clause.legal_issues:
        flags.discard("ISSUE_UNCLASSIFIED")
        flags.add("HEURISTIC_ISSUE_TAG")
    priority = [name for name, _ in _ISSUES]          # the order a single block's tags would have had
    issues = sorted(clause.legal_issues, key=lambda name: priority.index(name) if name in priority else len(priority))
    return clause.model_copy(update={
        "clause_type": issues[0] if len(issues) == 1 else "unclassified",
        "legal_issues": issues,
        "review_flags": sorted(flags),
    })


def _assemble_page_continuations(
    clauses: list[ContractClause], extraction: ContractExtractionResult, *, join_within_page: bool = False,
) -> list[ContractClause]:
    assembled = []
    index = 0
    while index < len(clauses):
        current = clauses[index]
        index += 1
        joined_in_page = False
        # A single legal clause can span more than two pages. Keep consuming only
        # adjacent fragments whose page boundary independently passes the same
        # conservative continuation check.
        while index < len(clauses):
            across = _can_join_across_page(current, clauses[index], extraction)
            within = not across and join_within_page and _can_join_within_page(current, clauses[index])
            if not (across or within):
                break
            if len(current.source_segments) + len(clauses[index].source_segments) > MAX_SEGMENTS:
                # One Coverage Ledger entry lists at most MAX_SEGMENTS source segments. The rest is NOT dropped and NOT silently glued on: it
                # stays a separate clause, and both pieces are flagged so the existing fail-closed rule keeps them out of screening.
                current = _flag(current, "CLAUSE_CONTINUATION_UNRESOLVED")
                clauses[index] = _flag(clauses[index], "CLAUSE_CONTINUATION_UNRESOLVED")
                break
            current = _join_clauses(current, clauses[index])
            joined_in_page = joined_in_page or within
            index += 1
        assembled.append(_after_same_page_join(current) if joined_in_page else current)
    return assembled


def extract_contract_clauses(extraction: ContractExtractionResult) -> list[ContractClause]:
    """Split clauses; exclude text before the first explicit article heading."""
    if extraction.input_quality == InputQuality.UNREADABLE:
        return []
    clauses: list[ContractClause] = []
    page_numbers = [page.page_number for page in extraction.pages]
    if any(right <= left for left, right in zip(page_numbers, page_numbers[1:], strict=False)):
        raise ValueError("extraction page order invalid")
    unlocated_degradation = extraction.input_quality == InputQuality.DEGRADED and not any(
        block.uncertainty_spans for page in extraction.pages for block in page.blocks
    )
    first_article = next((
        (page_index, block_index, heading.start())
        for page_index, page in enumerate(extraction.pages)
        for block_index, block in enumerate(page.blocks)
        if (heading := _ARTICLE_HEADING.search(block.text)) is not None
    ), None)
    for page_index, page in enumerate(extraction.pages):
        for block_index, block in enumerate(page.blocks):
            location = (page_index, block_index)
            if first_article is not None and location < first_article[:2]:
                continue
            block_clauses = []
            for start, end, method in _block_ranges(block.text):
                if first_article is not None and location == first_article[:2] and end <= first_article[2]:
                    continue
                source = block.text[start:end]
                issue_tags = [name for name, terms in _ISSUES if any(term in source.lower() for term in terms)]
                flags = ["HEURISTIC_ISSUE_TAG"] if issue_tags else ["ISSUE_UNCLASSIFIED"]
                spans = [UncertaintySpan(
                    start_offset=max(span.start_offset, start) - start,
                    end_offset=min(span.end_offset, end) - start, kind=span.kind,
                ) for span in block.uncertainty_spans if span.start_offset < end and span.end_offset > start]
                if spans:
                    flags.append("OCR_UNCERTAIN_SPAN")
                if extraction.input_quality == InputQuality.DEGRADED:
                    flags.append("EXTRACTION_DEGRADED")
                if "PAGE_COVERAGE_INCOMPLETE" in extraction.assembly_review_flags:
                    flags.append("PAGE_COVERAGE_INCOMPLETE")
                unlocated_marker = any(
                    not any(span.start_offset <= marker.start() and span.end_offset >= marker.end()
                            for span in spans)
                    for marker in re.finditer(r"\[illegible\]", source, re.IGNORECASE)
                )
                if unlocated_degradation or unlocated_marker:
                    flags.append("OCR_UNCERTAINTY_UNLOCATED")
                valid_starts = {match.start() for match in _ARTICLE_HEADING.finditer(source)}
                if (any(match.start() not in valid_starts for match in _ARTICLE_LIKE.finditer(source))
                        or method == "paragraph" and len(_NUMBERED_LINE.findall(source)) > 1):
                    flags.append("CLAUSE_BOUNDARY_UNCERTAIN")
                    method = "unresolved"
                page_provenance = page.provenance
                segment = ClauseSourceSegment(
                    page_number=page.page_number, block_index=block_index,
                    start_offset=start, end_offset=end, source_text=source,
                    source_sha256=page_provenance.source_sha256 if page_provenance else None,
                    image_reference=page_provenance.image_reference if page_provenance else None,
                    uncertainty_spans=spans,
                )
                block_clauses.append(ContractClause(
                    clause_id=_clause_identity(extraction.contract_id, [segment]),
                    contract_id=extraction.contract_id,
                    source_text=source,
                    page_number=page.page_number,
                    block_index=block_index,
                    start_offset=start,
                    end_offset=end,
                    clause_type=issue_tags[0] if len(issue_tags) == 1 else "unclassified",
                    legal_issues=issue_tags,
                    review_flags=flags,
                    segmentation_method=method,
                    uncertainty_spans=spans,
                    source_segments=[segment],
                ))
                if len(clauses) + len(block_clauses) > MAX_FRAGMENTS:
                    raise ContractClauseLimitExceeded(fragments=len(clauses) + len(block_clauses), limit=MAX_FRAGMENTS)
            for index, item in enumerate(block_clauses):
                heading = _ARTICLE_HEADING.match(item.source_text)
                boundary_end = item.start_offset + heading.end() if heading else item.start_offset
                boundary_start = block_clauses[index - 1].end_offset if index else (
                    item.start_offset if first_article is not None and location == first_article[:2]
                    else 0
                )
                if _overlaps(block, boundary_start, boundary_end):
                    block_clauses[index] = _flag(block_clauses[index], "CLAUSE_BOUNDARY_UNCERTAIN")
                    if index:
                        block_clauses[index - 1] = _flag(block_clauses[index - 1], "CLAUSE_BOUNDARY_UNCERTAIN")
                if _CONTINUATION.match(item.source_text):
                    block_clauses[index] = _flag(block_clauses[index], "CLAUSE_CONTINUATION_UNRESOLVED")
                    if index:
                        block_clauses[index - 1] = _flag(block_clauses[index - 1], "CLAUSE_CONTINUATION_UNRESOLVED")
            if block_clauses and _overlaps(block, block_clauses[-1].end_offset, len(block.text)):
                block_clauses[-1] = _flag(block_clauses[-1], "CLAUSE_BOUNDARY_UNCERTAIN")
            clauses.extend(block_clauses)
    # Heading-less blocks are attached to their article only when the contract has articles; a contract without any heading keeps one
    # clause per paragraph.
    fragments = len(clauses)
    clauses = _assemble_page_continuations(clauses, extraction, join_within_page=first_article is not None)
    if len(clauses) > MAX_CLAUSES:          # the product limit counts clauses after assembly, and is never a truncation
        raise ContractClauseLimitExceeded(clauses=len(clauses), fragments=fragments, limit=MAX_CLAUSES)
    for index in range(1, len(clauses)):
        previous, current = clauses[index - 1], clauses[index]
        left_heading = _ARTICLE_HEADING.match(previous.source_text)
        right_heading = _ARTICLE_HEADING.match(current.source_text)
        flag = None
        previous_page = previous.source_segments[-1].page_number
        current_page = current.source_segments[0].page_number
        if (previous_page == current_page
                and previous.source_segments[-1].block_index != current.source_segments[0].block_index
                and _CONTINUATION.match(current.source_text)):
            flag = "CLAUSE_CONTINUATION_UNRESOLVED"
        elif previous_page != current_page and right_heading is None:
            # Without a clear heading or a safe continuation marker, page continuity is uncertain.
            flag = "CLAUSE_CONTINUATION_UNRESOLVED"
        elif left_heading and right_heading and int(right_heading["number"]) != int(left_heading["number"]) + 1:
            flag = "CLAUSE_NUMBER_SEQUENCE_REVIEW"
        if flag:
            clauses[index - 1], clauses[index] = _flag(previous, flag), _flag(current, flag)
    for index, item in enumerate(clauses):
        if item.source_text.lower() == "[illegible]":
            for neighbor in range(max(0, index - 1), min(len(clauses), index + 2)):
                clauses[neighbor] = _flag(clauses[neighbor], "CLAUSE_BOUNDARY_UNCERTAIN")
    return clauses


class LegalQueryGenerator(Protocol):
    def generate(self, clause: ContractClause) -> LegalQueryGeneration: ...


class ContractLegalRetrievalPipeline:
    """Return separate internal states; never create a report or public citation."""

    def __init__(self, generator: LegalQueryGenerator | None, retrieval: HybridRetrievalService,
                 planner: LegalQueryPlanner | None = None, *,
                 use_legacy_generator: bool = False,
                 semantic_planner: object | None = None,
                 use_semantic_planner: bool = False) -> None:
        if use_legacy_generator and generator is None:
            raise ValueError("legacy query generator is required when legacy mode is selected")
        if use_legacy_generator and use_semantic_planner:
            raise ValueError("legacy and semantic planner modes cannot both be selected")
        if use_semantic_planner and semantic_planner is None:
            raise ValueError("semantic planner is required when semantic mode is selected")
        if use_semantic_planner and planner is not None:
            raise ValueError("select either deterministic or semantic planner")
        self.generator = generator
        self.retrieval = retrieval
        self.planner = (semantic_planner if use_semantic_planner else
                        None if use_legacy_generator else (planner or LegalQueryPlanner()))

    def run(self, extraction: ContractExtractionResult) -> list[ClauseRetrievalResult]:
        clauses = extract_contract_clauses(extraction)
        plans = self.planner.plan_contract(
            clauses, ocr_run_id=extraction.ocr_run_id,
        ) if self.planner is not None else None
        results = []
        query_count = 0
        for index, clause in enumerate(clauses):
            plan = plans[index] if plans is not None else None
            if plan is not None:
                partial_lite_queries = []
                if (plan.status == "partial" and plan.planner_version == LITE_PLANNER_VERSION
                        and not clause.query_generation_blockers
                        and plan.contract_id == clause.contract_id
                        and plan.clause_id == clause.clause_id
                        and plan.ocr_run_id == extraction.ocr_run_id
                        and plan.source_identity_sha256 == _source_identity(clause)):
                    grounded = {issue.issue_id for issue in plan.issues
                                if issue.status == "ready" and issue.source_spans
                                and all(span.source_sha256 for span in issue.source_spans)
                                and validate_issue_spans(clause, issue)}
                    partial_lite_queries = [query for query in plan.planned_queries
                                            if query.covers_issue_ids
                                            and set(query.covers_issue_ids) <= grounded
                                            and query.clause_id == clause.clause_id
                                            and query.root_query_id == query.query_id
                                            and query.parent_query_id is None
                                            and all(span.source_sha256 for span in query.source_spans)
                                            and not _IDENTIFIER.search(query.text)
                                            and not _PRESUPPOSITION.search(query.text)
                                            and all(_normalized(value) in _normalized(query.text)
                                                    for value in query.preserved_qualifiers)]
                eligible_queries = (plan.planned_queries if plan.status == "ready"
                                    else partial_lite_queries)
                generation = LegalQueryGeneration(
                    clause_id=clause.clause_id,
                    status="ready" if plan.status == "ready" else (
                        "partial" if partial_lite_queries else
                        "uncertain" if plan.status == "blocked" else "insufficient_context"
                    ),
                    legal_issues=list(dict.fromkeys(issue.issue_code for issue in plan.issues))[:8],
                    queries=[LegalQuery(text=query.text) for query in eligible_queries],
                    review_flags=(plan.review_flags
                                  + (["UNCOVERED_ISSUES"] if plan.uncovered_issue_ids else [])
                                  + (["LITE_PARTIAL_ELIGIBLE_QUERIES_ONLY"]
                                     if partial_lite_queries else [])),
                )
            else:
                generation = (LegalQueryGeneration(
                    clause_id=clause.clause_id, status="uncertain",
                    review_flags=clause.query_generation_blockers,
                ) if clause.query_generation_blockers else self.generator.generate(clause))
            if generation.clause_id != clause.clause_id:
                raise ValueError("generated query clause identity mismatch")
            query_count += len(generation.queries)
            if query_count > MAX_QUERIES_TOTAL:
                raise ValueError("contract query limit exceeded")
            query_runs = []
            planned_by_text = ({query.text: query for query in plan.planned_queries}
                               if plan is not None else {})
            for query in generation.queries:
                planned_query = planned_by_text.get(query.text)
                ranked = self.retrieval.retrieve(query.text)
                selected = ranked[:MAX_EXPANDED_PER_QUERY]
                contexts = self.retrieval.expand(selected)
                evidence = [item for context in contexts
                            if (item := validate_expanded_evidence(context)) is not None]
                query_runs.append(QueryRetrievalResult(
                    query=query, planned_query=planned_query, retrieved_candidates=selected,
                    context_expanded_candidates=contexts, validated_evidence=evidence,
                ))
            results.append(ClauseRetrievalResult(
                clause=clause, generation=generation, query_runs=query_runs, query_plan=plan,
            ))
        return results
