"""Small MVP coordinator for private contract screening and legal retrieval."""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import re
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from uuid import UUID

import httpx

from app.integrations.ai import telemetry
from app.integrations.ai.gemini_embedding import GeminiEmbeddingError, GeminiEmbeddingProvider
from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    QueryGenerationError,
)
from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningSettings,
)
from app.integrations.ai.runtime import ai_request_context
from app.integrations.supabase.client import get_supabase_client
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from app.schemas.contract_legal_queries import (
    ContractClause,
    LegalQuery,
    LegalQueryGeneration,
)
from app.schemas.extractions import ContractExtractionResult
from app.schemas.gemini_embedding import GenerationContextFragment
from app.schemas.legal_ingestion import VectorNamespace
from app.schemas.legal_retrieval import (
    ContextExpandedCandidate,
    SourceCheckedReferenceContext,
    ValidatedEvidence,
)
from app.schemas.mvp_contract_review import (
    LEGAL_STATUS_UNVERIFIED,
    MvpContractRiskItem,
    MvpContractRiskReport,
    MvpLegalObservation,
    MvpLegalReference,
    MvpPotentialRisk,
    MvpQueryLineage,
    MvpReferenceContext,
    MvpRetrievalAttempt,
    MvpScreeningCoverage,
)
from app.services.clause_screening import ClauseScreening, screen_clause
from app.services.contract_legal_retrieval import (
    MAX_CLAUSES,
    MAX_EXPANDED_PER_QUERY,
    MAX_QUERIES_TOTAL,
    ContractClauseLimitExceeded,
    extract_contract_clauses,
)
from app.services.contract_risk_presentation import (
    DroppedRisk,
    RiskPick,
    RiskTrace,
    has_selectable_text,
    render_clause,
)
from app.services.legal_lexical_query import LegalLexicalQueryBuilder, lexical_builder_from_env
from app.services.legal_query_planning import _IDENTIFIER, _source_identity
from app.services.legal_reasoning_mvp import (
    keyword_picks,
    legal_context_explanation,
    reason_from_contract,
    title_only_topics,
)
from app.services.legal_retrieval import (
    HybridRetrievalService,
    validate_expanded_evidence,
    validate_reference_context,
)
from app.services.screening_budget import ScreeningBudget, ScreeningLimits
from app.services.semantic_legal_query_planning import _PRESUPPOSITION, _normalized

logger = logging.getLogger(__name__)

MAX_RETRIEVAL_REWRITES_PER_QUERY = 1
MAX_QUERY_GENERATION_CONCURRENCY = 2
MAX_QUERIES_PER_GENERATION = 3          # LegalQueryGeneration.queries has max_length=3
# Clause k is always generated (its query budget cannot be spent yet) while k * 3 < MAX_QUERIES_TOTAL: the first 10 clauses.
GUARANTEED_GENERATION_CLAUSES = -(-MAX_QUERIES_TOTAL // MAX_QUERIES_PER_GENERATION)
MAX_CONSECUTIVE_SERVICE_FAILURES = 2
# Expected retrieval failures only. A programming error (AttributeError, ...) must still surface.
_SERVICE_ERRORS = (GeminiEmbeddingError, LegalVectorStoreError, httpx.HTTPError)
_DATA_ERRORS = (ValueError, KeyError, TypeError)     # includes pydantic.ValidationError
MIN_GRADE_TERMS = 2
MIN_GRADE_COVERAGE = 0.20
_TOKEN = re.compile(r"[\wÀ-ỹ]+", re.IGNORECASE)
_STOPWORDS = frozenset({
    "như", "thế", "nào", "là", "gì", "các", "những", "được", "có", "cho",
    "và", "hoặc", "khi", "nếu", "theo", "quy", "định", "pháp", "luật",
    "điều", "khoản", "điểm", "này", "đó", "trong", "với", "của", "bên",
    "thuê", "chủ", "nhà", "hợp", "đồng", "liên", "quan", "đến", "việc",
})
_ANCHORS = {
    "deposit": ("tiền đặt cọc", "mất tiền cọc", "mất cọc", "hoàn trả tiền cọc", "khấu trừ tiền cọc"),
    "termination": ("chấm dứt hợp đồng", "thông báo trước", "trả phòng", "thu hồi phòng"),
    "repair": ("sửa chữa", "hư hỏng", "bảo trì"),
    "compensation": ("bồi thường", "thiệt hại"),
    "privacy": ("vào phòng", "phá khóa", "phá khoá", "quyền riêng tư"),
    "electricity": ("tiền điện", "giá điện", "thiết bị điện"),
    "water": ("tiền nước", "giá nước", "nước sinh hoạt"),
    "tenant_obligation": ("nghĩa vụ bên thuê", "bên thuê phải", "bên thuê có nghĩa vụ"),
    "landlord_obligation": ("nghĩa vụ chủ nhà", "bên cho thuê phải"),
    # Always scanned by keyword: the query generator has no price topic. Each anchor pairs a
    # change verb with a price object, so a bare "phí dịch vụ" or "tiền thuê" never matches.
    "price_change": ("tăng giá thuê", "điều chỉnh giá thuê", "tăng tiền thuê", "điều chỉnh tiền thuê",
                     "tăng phí dịch vụ", "điều chỉnh phí dịch vụ"),
}
_QUERY_TOPICS = {
    "deposit": re.compile(r"cọc", re.IGNORECASE),
    "termination": re.compile(r"chấm\s*dứt|báo\s*trước|trả\s*phòng|thu\s*hồi\s*phòng", re.IGNORECASE),
    "repair": re.compile(r"sửa\s*chữa|hư\s*hỏng|bảo\s*trì", re.IGNORECASE),
    "compensation": re.compile(r"bồi\s*thường|thiệt\s*hại", re.IGNORECASE),
    "privacy": re.compile(r"vào\s*phòng|phá\s*khóa|phá\s*khoá|riêng\s*tư", re.IGNORECASE),
    "electricity": re.compile(r"tiền\s*điện|giá\s*điện|điện\s*năng", re.IGNORECASE),
    "water": re.compile(r"tiền\s*nước|giá\s*nước|nước\s*sinh\s*hoạt", re.IGNORECASE),
    "tenant_obligation": re.compile(r"nghĩa\s*vụ[^?.]{0,30}(?:bên\s*thuê|người\s*thuê)", re.IGNORECASE),
    "landlord_obligation": re.compile(r"nghĩa\s*vụ[^?.]{0,30}(?:chủ\s*nhà|bên\s*cho\s*thuê)", re.IGNORECASE),
}
_QUERY_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_STRUCTURAL_REFERENCE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:chương|mục|phần)\s+[\w.-]+(?:\s+.*)?\s*$",
    re.IGNORECASE,
)
_ARTICLE_REFERENCE_HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:điều|khoản|điểm)\s+\d{1,3}\b[^\r\n]{0,160}\s*$",
    re.IGNORECASE,
)
_ISSUE_COPY = {
    "deposit": (
        "Điều khoản đề cập tiền đặt cọc. Cần làm rõ điều kiện hoàn trả, khoản khấu trừ "
        "và căn cứ giữ hoặc mất tiền cọc.",
        ("Trong trường hợp nào tiền cọc được hoàn lại?", "Khoản khấu trừ cần có chứng từ hay xác nhận nào?"),
    ),
    "termination": (
        "Điều khoản đề cập việc chấm dứt hoặc thông báo. Cần làm rõ thời hạn, cách gửi "
        "thông báo và hệ quả khi chấm dứt.",
        ("Cần báo trước bao lâu và bằng cách nào?", "Điều gì xảy ra nếu một bên chấm dứt hợp đồng?"),
    ),
    "repair": (
        "Điều khoản đề cập sửa chữa hoặc hư hỏng. Cần làm rõ trách nhiệm báo hỏng, "
        "thực hiện sửa chữa và chi phí.",
        ("Ai xử lý và thanh toán từng loại sửa chữa?", "Cần thông báo và lưu bằng chứng hư hỏng như thế nào?"),
    ),
    "compensation": (
        "Điều khoản đề cập bồi thường hoặc thiệt hại. Cần làm rõ cách xác định thiệt hại "
        "và căn cứ tính khoản bồi thường.",
        ("Thiệt hại được ghi nhận và tính chi phí bằng cách nào?", "Hai bên xử lý bất đồng về mức bồi thường ra sao?"),
    ),
    "privacy": (
        "Điều khoản đề cập việc vào phòng hoặc quyền riêng tư. Cần làm rõ trường hợp, "
        "thời điểm và cách thông báo.",
        ("Trường hợp nào chủ nhà được vào phòng?", "Có cần báo trước và có ngoại lệ khẩn cấp nào?"),
    ),
    "electricity": (
        "Điều khoản đề cập tiền điện hoặc thiết bị điện. Cần xác nhận cách tính, mức giá "
        "và cách đối chiếu chỉ số.",
        ("Tiền điện được tính theo chỉ số và đơn giá nào?", "Người thuê có thể kiểm tra hóa đơn ra sao?"),
    ),
    "water": (
        "Điều khoản đề cập tiền nước. Cần xác nhận cách tính và cách phân bổ chi phí.",
        ("Tiền nước được tính theo đồng hồ hay đầu người?", "Có hóa đơn hoặc chỉ số để đối chiếu không?"),
    ),
    "tenant_obligation": (
        "Điều khoản đề cập nghĩa vụ của người thuê. Cần yêu cầu ghi rõ phạm vi và cách "
        "thông báo khi có vấn đề.",
        ("Nghĩa vụ này áp dụng trong trường hợp cụ thể nào?", "Hai bên xác nhận việc thực hiện bằng cách nào?"),
    ),
    "landlord_obligation": (
        "Điều khoản đề cập trách nhiệm của chủ nhà. Cần làm rõ thời hạn và cách xử lý "
        "khi trách nhiệm chưa được thực hiện.",
        ("Chủ nhà thực hiện trách nhiệm này trong thời hạn nào?", "Người thuê cần báo hoặc lưu bằng chứng ở đâu?"),
    ),
    # Not displayed: reports are worded from contract_risk_presentation.RISK_CATALOG. The entry only
    # lets reason_from_contract ground the topic in the source text.
    "price_change": (
        "Điều khoản đề cập việc tăng hoặc điều chỉnh giá thuê, phí.",
        ("Có giới hạn mức điều chỉnh không?", "Việc điều chỉnh có được báo trước không?"),
    ),
}


def _query_terms(value: str) -> set[str]:
    return {token for token in _TOKEN.findall(_normalized(value))
            if len(token) > 1 and token not in _STOPWORDS}


def _grade_documents(query: str, contexts: list[ContextExpandedCandidate]) -> str:
    terms = _query_terms(query)
    if len(terms) < MIN_GRADE_TERMS:
        return "insufficient"
    best_matches = 0
    best_coverage = 0.0
    for context in contexts:
        evidence_terms = _query_terms(" ".join(
            fragment.get("text", "") for fragment in context.fragments
            if isinstance(fragment, dict) and isinstance(fragment.get("text"), str)
        ))
        matches = len(terms & evidence_terms)
        best_matches = max(best_matches, matches)
        best_coverage = max(best_coverage, matches / len(terms))
    if best_matches >= MIN_GRADE_TERMS and best_coverage >= MIN_GRADE_COVERAGE:
        return "relevant"
    return "irrelevant" if contexts else "insufficient"


def _source_anchor(clause: ContractClause, issue_tags: list[str], query: str) -> str | None:
    normalized_query = _normalized(query)
    query_terms = _query_terms(query)
    candidates = []
    for tag in issue_tags:
        for phrase in _ANCHORS.get(tag, ()):
            if _normalized(phrase) in normalized_query:
                continue
            match = re.search(re.escape(phrase), clause.source_text, re.IGNORECASE)
            if match:
                overlap = len(query_terms & _query_terms(phrase))
                if overlap:
                    candidates.append((overlap, len(phrase), match.group()))
    return max(candidates, default=(0, 0, None))[2]


def _rewrite_once(clause: ContractClause, issue_tags: list[str], query: LegalQuery) -> LegalQuery | None:
    anchor = _source_anchor(clause, issue_tags, query.text)
    if anchor is None:
        return None
    rewritten = f"{query.text.rstrip(' ?')} {anchor}?"
    if (len(rewritten) > 500 or _IDENTIFIER.search(rewritten)
            or _PRESUPPOSITION.search(rewritten)
            or _normalized(rewritten) == _normalized(query.text)):
        return None
    return LegalQuery(text=rewritten)


def _query_id(clause: ContractClause, text: str) -> str:
    material = "\0".join((str(clause.contract_id), clause.clause_id, _source_identity(clause), text))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _bind_legacy_query(clause: ContractClause, query: LegalQuery,
                       source_tags: list[str]) -> list[str]:
    """Permit topic-only retrieval when every query topic exists in verified clause source."""
    mentioned = [tag for tag, pattern in _QUERY_TOPICS.items() if pattern.search(query.text)]
    if (not mentioned or not set(mentioned) <= set(source_tags)
            or _IDENTIFIER.search(query.text) or _PRESUPPOSITION.search(query.text)
            or not set(_QUERY_NUMBER.findall(query.text)) <= set(_QUERY_NUMBER.findall(clause.source_text))):
        return []
    return mentioned


def _lineage(clause: ContractClause, ocr_run_id: UUID, text: str, *,
             root_query_id: str | None = None, parent_query_id: str | None = None,
             rewrite_depth: int = 0, bound_issue_codes: list[str] | None = None) -> MvpQueryLineage:
    query_id = _query_id(clause, text)
    return MvpQueryLineage(
        query_id=query_id, root_query_id=root_query_id or query_id,
        parent_query_id=parent_query_id, rewrite_depth=rewrite_depth,
        contract_id=clause.contract_id, ocr_run_id=ocr_run_id, clause_id=clause.clause_id,
        source_identity_sha256=_source_identity(clause), source_segments=clause.source_segments,
        issue_binding="source_topic_matched" if bound_issue_codes else "clause_level_only",
        bound_issue_codes=bound_issue_codes or [],
    )


def _references(evidence: list[ValidatedEvidence]) -> list[MvpLegalReference]:
    found = {}
    for item in evidence:
        for raw in item.expanded.fragments:
            try:
                fragment = GenerationContextFragment.model_validate(raw)
            except (TypeError, ValueError):
                continue
            reference = MvpLegalReference(
                document_id=fragment.document_id, source_sha256=fragment.source_sha256,
                scope_id=fragment.scope_id, excerpt=fragment.text,
                source_span=fragment.source_span, legal_status=LEGAL_STATUS_UNVERIFIED,
            )
            identity = (reference.document_id, reference.source_sha256, reference.scope_id,
                        reference.source_span.block_index, reference.source_span.start,
                        reference.source_span.end)
            found.setdefault(identity, reference)
    return list(found.values())[:24]


def _reference_contexts(contexts: list[SourceCheckedReferenceContext]) -> list[MvpReferenceContext]:
    found = {}
    for context in contexts:
        candidate = context.expanded.candidate
        for raw in context.expanded.fragments:
            fragment = GenerationContextFragment.model_validate(raw)
            reference = MvpReferenceContext(
                namespace_id=candidate.namespace_id, chunk_id=candidate.chunk_id,
                document_id=fragment.document_id, source_sha256=fragment.source_sha256,
                scope_id=fragment.scope_id, source_span=fragment.source_span,
                excerpt=fragment.text,
            )
            identity = (reference.namespace_id, reference.chunk_id, reference.document_id,
                        reference.scope_id, reference.source_span.block_index,
                        reference.source_span.start, reference.source_span.end)
            found.setdefault(identity, reference)
    return list(found.values())     # no cap here: the cap is applied after ranking (see below)


def _is_structural_reference_excerpt(excerpt: str) -> bool:
    value = excerpt.strip()
    if _STRUCTURAL_REFERENCE.fullmatch(value):
        return True
    return bool(
        _ARTICLE_REFERENCE_HEADING.fullmatch(value)
        and not re.search(r"[.!?;:]\s*$", value)
    )


def _ranked_reasoning_references(
    candidates: list[tuple[str, MvpLegalReference | MvpReferenceContext]],
) -> list[MvpLegalReference | MvpReferenceContext]:
    """Every eligible excerpt, best first (relevant to the accepted retrieval query)."""
    ranked = []
    seen = set()
    for query, reference in candidates:
        excerpt = reference.excerpt.strip()
        if not excerpt or _is_structural_reference_excerpt(excerpt):
            continue
        query_terms = _query_terms(query)
        excerpt_terms = _query_terms(excerpt)
        if len(query_terms) < MIN_GRADE_TERMS:
            continue
        matches = len(query_terms & excerpt_terms)
        coverage = matches / len(query_terms)
        if matches < MIN_GRADE_TERMS or coverage < MIN_GRADE_COVERAGE:
            continue
        identity = (
            reference.document_id, reference.source_sha256, reference.scope_id,
            reference.source_span.block_index, reference.source_span.start,
            reference.source_span.end,
        )
        if identity in seen:
            continue
        seen.add(identity)
        ranked.append((matches, coverage, reference))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [reference for _, _, reference in ranked]


def _rank_reasoning_references(
    candidates: list[tuple[str, MvpLegalReference | MvpReferenceContext]],
) -> list[MvpLegalReference | MvpReferenceContext]:
    """The two best excerpts on their own (kept for the scripts that read saved reports)."""
    return _ranked_reasoning_references(candidates)[:2]


# ---- list items and their lead-in ------------------------------------------------------------
MAX_REASONING_REFERENCES = 2        # the model reads at most two excerpts ...
MAX_REASONING_EXCERPT_CHARS = 2000  # ... of at most this many characters (limits unchanged)
_POINT_LETTERS = "abcdđeghiklmnopqrstuvxy"      # Vietnamese list letters, in order
_POINT_ITEM = re.compile(r"^([a-zđ])\)\s")


def _point_letter(excerpt: str) -> str | None:
    """The list letter of an item such as ``d) …`` (a format check, not a reading of the text)."""
    match = _POINT_ITEM.match(excerpt.strip())
    return match.group(1) if match and match.group(1) in _POINT_LETTERS else None


def _context_key(reference: MvpReferenceContext) -> tuple:
    return (reference.namespace_id, reference.chunk_id, reference.document_id,
            reference.source_sha256, reference.scope_id)


def _find_lead_in(point: MvpReferenceContext,
                  pool: dict[tuple, dict[int, MvpReferenceContext]]) -> MvpReferenceContext | None:
    """The block that introduces the list ``point`` belongs to, or None when that cannot be proven.

    Walks back through the source one block at a time. Every step must be the very next block
    before (``block_index - 1``, so nothing can hide in a gap), in the same context, document, hash
    and scope, and every list item passed must be the letter right before the one after it. The
    first block that is not a list item is the lead-in only if the walk reached ``a)``, it is not a
    heading, ends with a colon and is within the excerpt limit. Anything else (a gap, a paragraph
    in between, a missing or repeated letter, a heading) means the item is an orphan.
    """
    letter = _point_letter(point.excerpt)
    blocks = pool.get(_context_key(point))
    if letter is None or blocks is None:
        return None
    index = point.source_span.block_index
    while True:
        previous = blocks.get(index - 1)
        if previous is None or _context_key(previous) != _context_key(point):
            return None
        previous_letter = _point_letter(previous.excerpt)
        if previous_letter is not None:
            if _POINT_LETTERS.index(previous_letter) != _POINT_LETTERS.index(letter) - 1:
                return None
            index, letter = index - 1, previous_letter
            continue
        text = previous.excerpt.strip()
        if (letter != "a" or text.startswith("#") or _is_structural_reference_excerpt(text)
                or not text.endswith(":") or len(previous.excerpt) > MAX_REASONING_EXCERPT_CHARS):
            return None
        return previous


def _select_reasoning_references(
    candidates: list[tuple[str, MvpLegalReference | MvpReferenceContext]],
    pool_references: Sequence[MvpReferenceContext],
) -> list[MvpLegalReference | MvpReferenceContext]:
    """What the model reads: the best excerpts, a list item always together with its lead-in.

    Candidates are taken in the existing ranking order. A list item becomes the pair
    ``[lead-in, item]`` (two separate verbatim excerpts, never joined) or, when its lead-in cannot
    be proven, is skipped and the next candidate is tried. Anything else is one excerpt, as before.
    At most two excerpts are returned. ``pool_references`` is every source-checked block of the
    clause, not only the ranked ones, so a lead-in need not rank at all.
    """
    pool: dict[tuple, dict[int, MvpReferenceContext]] = {}
    for reference in pool_references:
        pool.setdefault(_context_key(reference), {}).setdefault(reference.source_span.block_index, reference)
    chosen: list[MvpLegalReference | MvpReferenceContext] = []
    seen: set[tuple] = set()
    for reference in _ranked_reasoning_references(candidates):
        if len(chosen) >= MAX_REASONING_REFERENCES:
            break
        unit = [reference]
        if isinstance(reference, MvpReferenceContext) and _point_letter(reference.excerpt) is not None:
            lead_in = _find_lead_in(reference, pool)
            if lead_in is None:
                continue                      # an orphan list item is never sent (fail closed)
            unit = [lead_in, reference]
        unit = [item for item in unit if _reference_identity(item) not in seen]
        if not unit or len(chosen) + len(unit) > MAX_REASONING_REFERENCES:
            continue
        chosen.extend(unit)
        seen.update(_reference_identity(item) for item in unit)
    return chosen


MAX_REFERENCE_CONTEXTS = 24     # DTO limit of reference_contexts; unchanged


def _reference_identity(reference: MvpLegalReference | MvpReferenceContext) -> tuple:
    return (reference.document_id, reference.source_sha256, reference.scope_id,
            reference.source_span.block_index, reference.source_span.start, reference.source_span.end)


def _select_reference_contexts(
    candidates: list[tuple[str | None, MvpReferenceContext]], keep: Sequence = (),
    limit: int = MAX_REFERENCE_CONTEXTS,
) -> tuple[list[MvpReferenceContext], bool]:
    """Rank every passage first, keep at most ``limit``, and say whether any was left out.

    ``candidates`` are (retrieval query, passage) in retrieval order. Within the limit nothing changes.
    Over it, passages are ranked by content before structure, then by overlap with their own query,
    then by original position (so ties are deterministic). Passages in ``keep`` (what the model reads)
    are always kept. The survivors are returned in their original order.
    """
    if len(candidates) <= limit:
        return [reference for _, reference in candidates], False
    pinned = {_reference_identity(reference) for reference in keep}

    def rank(index: int) -> tuple:
        query, reference = candidates[index]
        excerpt = reference.excerpt.strip()
        terms = _query_terms(query) if query else set()
        matches = len(terms & _query_terms(excerpt)) if terms else 0
        structural = not excerpt or _is_structural_reference_excerpt(excerpt)
        return (_reference_identity(reference) not in pinned, structural, -matches,
                -(matches / len(terms) if terms else 0.0), index)

    kept = sorted(sorted(range(len(candidates)), key=rank)[:limit])
    return [candidates[index][1] for index in kept], True


@dataclass
class RetrievalHealth:
    """Service failures in a row within one contract. A completed query (even an empty one)
    resets it; a data error neither counts nor resets. At the limit, retrieval stops."""

    consecutive_failures: int = 0

    @property
    def open(self) -> bool:
        return self.consecutive_failures >= MAX_CONSECUTIVE_SERVICE_FAILURES

    def record(self, failure: str | None) -> None:
        if failure == "service":
            self.consecutive_failures += 1
        elif failure is None:
            self.consecutive_failures = 0


@dataclass
class PreparedClause:
    """Everything pass one (query generation, keyword grounding, retrieval) learned about a clause."""

    clause: ContractClause
    generation: LegalQueryGeneration
    grounded: list[MvpPotentialRisk]
    source_tags: list[str]
    flags: list[str]
    attempts: list[MvpRetrievalAttempt]
    legal_references: list[MvpLegalReference]
    reference_contexts: list[MvpReferenceContext]
    reasoning_references: list[MvpLegalReference | MvpReferenceContext]
    legal_context_status: str
    legal_context_text: str
    retrieval_status: str
    retrieved_count: int
    query_count: int
    unmatched_v1_count: int
    candidate_topics: list[str]
    order: int


@dataclass(frozen=True)
class ClauseTrace:
    """Internal evaluation record of one clause; never stored and never part of the API."""

    clause_id: str
    risks: list[RiskTrace]
    dropped: list[DroppedRisk]


def screening_queue(prepared: Sequence[PreparedClause]) -> list[PreparedClause]:
    """Every clause the model may read, in the order it is read.

    Only a source blocker removes a clause. Prompt size and the lack of a candidate topic never
    do: the order (suggested topics without evidence first, then more topics, then report order)
    decides who is screened first, not who is screened.
    """
    readable = [item for item in prepared if not item.clause.query_generation_blockers]
    return sorted(readable, key=lambda p: (-p.unmatched_v1_count, -len(p.candidate_topics), p.order))


@dataclass(frozen=True)
class ScreeningUsage:
    """Observed (uncapped) screening usage of one report, for diagnostics and evaluation.

    The public DTO carries only charged values capped at the limits; this keeps what was seen.
    """

    requests: int
    input_tokens: int
    output_tokens: int
    violations: tuple[str, ...]


class MvpContractReviewService:
    """Orchestrate v1 query generation, bounded retrieval and a cautious report."""

    def __init__(self, generator, retrieval: HybridRetrievalService, *,
                 reasoner=None, max_rewrites_per_query: int = 1,
                 max_reasoning_clauses: int = 20,
                 max_retrieval_queries_per_clause: int = 3,
                 reasoning_input_token_limit: int = 2048,
                 screening_limits: ScreeningLimits | None = None,
                 lexical_query_builder: LegalLexicalQueryBuilder | None = None,
                 query_generation_concurrency: int = 2):
        if max_rewrites_per_query != MAX_RETRIEVAL_REWRITES_PER_QUERY:
            raise ValueError("MVP retrieval allows at most one rewrite per query")
        if max_reasoning_clauses < 0:
            raise ValueError("MVP reasoning clause budget invalid")
        if not 1 <= max_retrieval_queries_per_clause <= 3:
            raise ValueError("MVP retrieval query budget invalid")
        if not 1 <= reasoning_input_token_limit <= 4096:
            raise ValueError("MVP reasoning input token budget invalid")
        if type(query_generation_concurrency) is not int or not 1 <= query_generation_concurrency <= MAX_QUERY_GENERATION_CONCURRENCY:
            raise ValueError("query generation concurrency must be 1 or 2")
        if reasoner is not None and not callable(getattr(reasoner, "generate_selection", None)):
            # A reasoner with another API would be swallowed as a silent fallback at review time.
            raise ValueError("reasoner must provide generate_selection")
        self.generator = generator
        self.retrieval = retrieval
        self.reasoner = reasoner
        self.max_reasoning_clauses = max_reasoning_clauses
        self.max_retrieval_queries_per_clause = max_retrieval_queries_per_clause
        self.reasoning_input_token_limit = reasoning_input_token_limit
        self.screening_limits = screening_limits or ScreeningLimits.from_environ()
        self.lexical_query_builder = lexical_query_builder     # None (default) = one query for both branches
        self.query_generation_concurrency = query_generation_concurrency

    def review_saved_contract(self, owner_id: UUID, contract_id: UUID, extraction_service) -> MvpContractRiskReport:
        """Load an owned private contract, persist OCR using the existing service, then review it."""
        extraction = extraction_service.extract_and_persist(owner_id, contract_id)
        if extraction.contract_id != contract_id:
            raise ValueError("extraction contract identity mismatch")
        return self.review_extraction(extraction)

    def review_extraction(self, extraction: ContractExtractionResult) -> MvpContractRiskReport:
        return self.review_clauses(
            extract_contract_clauses(extraction),
            contract_id=extraction.contract_id,
            ocr_run_id=extraction.ocr_run_id,
        )

    def review_clauses(self, clauses: list[ContractClause], *, contract_id: UUID,
                       ocr_run_id: UUID) -> MvpContractRiskReport:
        report, _ = self.review_clauses_traced(clauses, contract_id=contract_id, ocr_run_id=ocr_run_id)
        return report

    def review_clauses_traced(self, clauses: list[ContractClause], *, contract_id: UUID,
                              ocr_run_id: UUID) -> tuple[MvpContractRiskReport, list[ClauseTrace]]:
        report, traces, _ = self.review_clauses_diagnosed(
            clauses, contract_id=contract_id, ocr_run_id=ocr_run_id)
        return report, traces

    def review_clauses_diagnosed(self, clauses: list[ContractClause], *, contract_id: UUID,
                                 ocr_run_id: UUID
                                 ) -> tuple[MvpContractRiskReport, list[ClauseTrace], ScreeningUsage]:
        """Two passes: ground every clause, then let the model screen every readable clause in
        queue order within the report budget. ``max_reasoning_clauses=0`` switches screening off
        (it is not a cap). The trace is for evaluation only."""
        if len(clauses) > MAX_CLAUSES:      # before anything runs: no partial or "complete" report
            raise ContractClauseLimitExceeded(clauses=len(clauses), limit=MAX_CLAUSES)
        if any(clause.contract_id != contract_id for clause in clauses):
            raise ValueError("MVP review clause identity or budget mismatch")
        if len({clause.clause_id for clause in clauses}) != len(clauses):
            raise ValueError("duplicate clause identity in MVP review")
        prepared: list[PreparedClause] = []
        remaining_queries = MAX_QUERIES_TOTAL
        health = RetrievalHealth()
        pregenerated = self._pregenerate_queries(clauses)
        for order, clause in enumerate(clauses):
            started = time.monotonic()
            item = self._prepare_clause(clause, ocr_run_id, max_queries=remaining_queries, order=order,
                                        health=health, pregenerated=pregenerated.get(clause.clause_id))
            telemetry.record("clause_prepare", clause_id=clause.clause_id, queries=item.query_count,
                             retrieved=item.retrieved_count, elapsed_ms=round((time.monotonic() - started) * 1000))
            prepared.append(item)
            remaining_queries = max(0, remaining_queries - item.query_count)
        budget = ScreeningBudget(self.screening_limits,
                                 input_reserve_per_request=self.reasoning_input_token_limit)
        attempts = self._screen(prepared, budget)
        items, traces = [], []
        for item in prepared:
            risk_item, trace = self._finalize_clause(item, clauses, attempts.get(item.clause.clause_id))
            items.append(risk_item)
            traces.append(trace)
        if any(item.legal_references or item.reference_contexts for item in items):
            status = "ready_for_human_review"
        elif any(item.source_matched_issue_suggestions or item.potential_risks for item in items):
            status = "needs_review"
        else:
            status = "insufficient_information"
        flags = {flag for item in items for flag in item.review_flags}
        if budget.violations:
            flags.add("SCREENING_BUDGET_OVERRUN")
        report = MvpContractRiskReport(
            contract_id=contract_id, ocr_run_id=ocr_run_id,
            status=status, legal_status=LEGAL_STATUS_UNVERIFIED, items=items,
            review_flags=sorted(flags),
            screening_status=(
                "complete" if items and all(i.screening_status == "complete" for i in items)
                else "incomplete"
            ),
            screening_coverage=self._coverage(items, budget),
        )
        usage = ScreeningUsage(budget.requests_used, budget.input_tokens_used,
                               budget.output_tokens_used, tuple(budget.violations))
        return report, traces, usage

    def _screen(self, prepared: Sequence[PreparedClause], budget: ScreeningBudget
                ) -> dict[str, ClauseScreening]:
        """Screen each readable clause in queue order, one at a time, window by window, until the
        budget cannot cover another call. A clause the budget never reaches is never called, but
        its windows are still planned so the report says how much was left."""
        screenings: dict[str, ClauseScreening] = {}
        if self.reasoner is None or self.max_reasoning_clauses == 0:
            return screenings
        for item in screening_queue(prepared):
            started = time.monotonic()
            screenings[item.clause.clause_id] = screen_clause(
                item.clause, item.candidate_topics, item.reasoning_references,
                reasoner=self.reasoner, budget=budget, input_limit=self.reasoning_input_token_limit,
            )
            telemetry.record("clause_screen", clause_id=item.clause.clause_id,
                             requests=screenings[item.clause.clause_id].item_requests,
                             elapsed_ms=round((time.monotonic() - started) * 1000))
        return screenings

    @staticmethod
    def _coverage(items: Sequence[MvpContractRiskItem], budget: ScreeningBudget
                  ) -> MvpScreeningCoverage:
        by_reason: dict[str, int] = {}
        for item in items:
            for reason in set(item.screening_incomplete_reasons):
                by_reason[reason] = by_reason.get(reason, 0) + 1
        complete = sum(item.screening_status == "complete" for item in items)
        limits = budget.limits
        return MvpScreeningCoverage(
            total_clauses=len(items),
            eligible_clauses=sum("source_blocked" not in item.screening_incomplete_reasons
                                 for item in items),
            complete_clauses=complete, incomplete_clauses=len(items) - complete,
            incomplete_by_reason=by_reason,
            # Charged values, capped at the limits (the DTO cannot show usage above a limit).
            # What was really observed is kept in ScreeningUsage and the per-clause usage fields.
            requests_used=min(budget.requests_used, limits.max_requests),
            input_tokens_used=min(budget.input_tokens_used, limits.max_input_tokens),
            output_tokens_used=min(budget.output_tokens_used, limits.max_output_tokens),
            requests_limit=limits.max_requests, input_tokens_limit=limits.max_input_tokens,
            output_tokens_limit=limits.max_output_tokens,
        )

    def _pregenerate_queries(self, clauses: Sequence[ContractClause]) -> dict[str, tuple[str, object]]:
        """Run the independent query generations of the first clauses with at most ``query_generation_concurrency`` threads.

        Only clauses whose generation the sequential flow would run ANYWAY are generated here: a generation yields at most
        MAX_QUERIES_PER_GENERATION queries, so clause k always still has query budget while k * 3 < MAX_QUERIES_TOTAL (the first 10).
        Retrieval, binding, the query budget and the report stay in clause order, so the request count equals the sequential one.
        A failure is kept per clause and raised at that clause's turn, exactly where the sequential flow would have raised it."""
        if self.query_generation_concurrency <= 1:
            return {}
        todo = [clause for clause in clauses[:GUARANTEED_GENERATION_CLAUSES] if not clause.query_generation_blockers]
        if len(todo) < 2:
            return {}
        started = time.monotonic()

        def generate(clause: ContractClause) -> tuple[str, tuple[str, object]]:
            begun = time.monotonic()
            try:
                outcome: tuple[str, object] = ("ok", self.generator.generate(clause))
            except Exception as exc:  # noqa: BLE001 - re-raised, unchanged, when this clause's turn comes
                outcome = ("error", exc)
            telemetry.record("clause_generate", clause_id=clause.clause_id, outcome=outcome[0],
                             elapsed_ms=round((time.monotonic() - begun) * 1000))
            return clause.clause_id, outcome

        results: dict[str, tuple[str, object]] = {}
        with ThreadPoolExecutor(max_workers=self.query_generation_concurrency, thread_name_prefix="query-gen") as pool:
            futures = [pool.submit(contextvars.copy_context().run, generate, clause) for clause in todo]
            for future in futures:                       # collected in clause order, whatever order they finish in
                clause_id, outcome = future.result()
                results[clause_id] = outcome
        telemetry.record("query_generation_parallel", clauses=len(todo), max_concurrency=self.query_generation_concurrency,
                         elapsed_ms=round((time.monotonic() - started) * 1000))
        return results

    def _prepare_clause(self, clause: ContractClause, ocr_run_id: UUID, *, max_queries: int,
                        order: int, health: RetrievalHealth,
                        pregenerated: tuple[str, object] | None = None) -> PreparedClause:
        if clause.query_generation_blockers:
            generation = LegalQueryGeneration(
                clause_id=clause.clause_id, status="uncertain",
                review_flags=clause.query_generation_blockers,
            )
        elif max_queries <= 0:
            generation = LegalQueryGeneration(
                clause_id=clause.clause_id, status="insufficient_context",
                review_flags=["MVP_CONTRACT_QUERY_BUDGET_EXCEEDED"],
            )
        else:
            try:
                if pregenerated is None:
                    generation = self.generator.generate(clause)
                elif pregenerated[0] == "ok":
                    generation = pregenerated[1]
                else:
                    raise pregenerated[1]
            except QueryGenerationError as exc:
                category = exc.category if exc.category in {
                    "provider_response_invalid", "issue_type_invalid",
                    "unverified_legal_identifier", "duplicate_generated_query",
                    "provider_timeout", "provider_unavailable", "provider_rate_limited",
                    "provider_request_rejected", "token_count_response_invalid",
                } else "other"
                generation = LegalQueryGeneration(
                    clause_id=clause.clause_id, status="uncertain",
                    review_flags=["QUERY_GENERATION_FAILED", f"QUERY_GENERATION_{category.upper()}"],
                )
        if generation.clause_id != clause.clause_id:
            generation = LegalQueryGeneration(
                clause_id=clause.clause_id, status="uncertain",
                review_flags=["QUERY_CLAUSE_IDENTITY_MISMATCH"],
            )
        grounded, _, _ = reason_from_contract(
            clause, [*generation.legal_issues, "price_change"], _ANCHORS, _ISSUE_COPY,
        )
        suggested = set(generation.legal_issues)
        source_tags = [risk.issue_code for risk in grounded if risk.issue_code in suggested]
        flags = [*generation.review_flags]
        if title_only_topics(clause, [*generation.legal_issues, "price_change"], _ANCHORS):
            # The phrase is in the article title only; the body gives no evidence for the topic.
            flags.append("ISSUE_ANCHOR_ONLY_IN_TITLE")
        source_binding_incomplete = bool(set(generation.legal_issues) - set(source_tags))
        if source_binding_incomplete:
            flags.append("ISSUE_SUGGESTION_NOT_SOURCE_MATCHED")
            flags.append("QUERY_ISSUE_BINDING_UNRESOLVED")

        attempts: list[MvpRetrievalAttempt] = []
        references: list[MvpLegalReference] = []
        checked_references: list[tuple[str | None, MvpReferenceContext]] = []
        reasoning_reference_candidates: list[
            tuple[str, MvpLegalReference | MvpReferenceContext]
        ] = []
        over_budget = len(generation.queries) > max_queries
        if over_budget:
            flags.append("MVP_CONTRACT_QUERY_BUDGET_EXCEEDED")
        bound_queries = [(query, _bind_legacy_query(clause, query, source_tags))
                         for query in generation.queries]
        selected_queries = ([] if over_budget else
                            [(query, codes) for query, codes in bound_queries if codes]
                            [:self.max_retrieval_queries_per_clause])
        if over_budget:
            for query in generation.queries:
                lineage = _lineage(clause, ocr_run_id, query.text)
                attempts.append(MvpRetrievalAttempt(
                    query_text=query.text, lineage=lineage, relevance_grade="insufficient",
                    retrieved_candidate_count=0, expanded_candidate_count=0,
                    validated_evidence_count=0, outcome="budget_blocked",
                ))
        if not over_budget:
            for query, codes in bound_queries:
                if codes:
                    continue
                attempts.append(MvpRetrievalAttempt(
                    query_text=query.text, lineage=_lineage(clause, ocr_run_id, query.text),
                    relevance_grade="insufficient", retrieved_candidate_count=0,
                    expanded_candidate_count=0, validated_evidence_count=0,
                    outcome="source_blocked",
                ))
                flags.append("QUERY_SOURCE_TOPIC_UNRESOLVED")
            eligible = [(query, codes) for query, codes in bound_queries if codes]
            for query, codes in eligible[self.max_retrieval_queries_per_clause:]:
                flags.append("MVP_RETRIEVAL_QUERY_CAP_PARTIAL")
                attempts.append(MvpRetrievalAttempt(
                    query_text=query.text,
                    lineage=_lineage(clause, ocr_run_id, query.text, bound_issue_codes=codes),
                    relevance_grade="insufficient", retrieved_candidate_count=0,
                    expanded_candidate_count=0, validated_evidence_count=0,
                    outcome="budget_blocked",
                ))
        for original, bound_codes in selected_queries:
            if health.open:      # the service failed twice in a row: stop calling it for this contract
                attempts.append(MvpRetrievalAttempt(
                    query_text=original.text,
                    lineage=_lineage(clause, ocr_run_id, original.text, bound_issue_codes=bound_codes),
                    relevance_grade="insufficient", retrieved_candidate_count=0,
                    expanded_candidate_count=0, validated_evidence_count=0,
                    outcome="budget_blocked",
                ))
                flags.append("RETRIEVAL_CIRCUIT_OPEN")
                continue
            query_attempts, accepted, checked, failure = self._retrieve_query(
                clause, ocr_run_id, original, bound_codes,
            )
            health.record(failure)
            attempts.extend(query_attempts)
            references.extend(_references(accepted))
            checked_query = next(
                (attempt.query_text for attempt in reversed(query_attempts)
                 if attempt.outcome == "accepted_reference"),
                None,
            )
            checked_items = _reference_contexts(checked)
            rank_query = checked_query or (query_attempts[-1].query_text if query_attempts else original.text)
            checked_references.extend((rank_query, item) for item in checked_items)
            if checked_query is not None:
                reasoning_reference_candidates.extend(
                    (checked_query, reference) for reference in checked_items
                )
                reasoning_reference_candidates.extend(
                    (checked_query, reference) for reference in _references(accepted)
                )
            if failure == "service":
                flags.append("RETRIEVAL_SERVICE_UNAVAILABLE")
            elif failure == "data":
                flags.append("RETRIEVAL_DATA_INVALID")

        unique_references = {(item.document_id, item.source_sha256, item.scope_id,
                              item.source_span.block_index, item.source_span.start,
                              item.source_span.end): item for item in references}
        unique_checked: dict[tuple, tuple[str | None, MvpReferenceContext]] = {}
        for rank_query, item in checked_references:
            unique_checked.setdefault((
                item.namespace_id, item.chunk_id, item.document_id, item.scope_id,
                item.source_span.block_index, item.source_span.start, item.source_span.end,
            ), (rank_query, item))
        if len(unique_references) > 24:
            flags.append("MVP_REFERENCE_BUDGET_EXCEEDED")
        retrieved_count = sum(attempt.retrieved_candidate_count for attempt in attempts)
        legal_context_status, legal_context_text = legal_context_explanation(
            bool(unique_references), bool(unique_checked),
        )
        legal_references = list(unique_references.values())[:24]
        # What the model reads is chosen from EVERY passage (2 excerpts, <= 2,000 characters: unchanged);
        # what the report shows is the best 24 of them, and the report says when some were left out.
        reasoning_references = _select_reasoning_references(
            [(query, reference) for query, reference in reasoning_reference_candidates
             if len(reference.excerpt) <= MAX_REASONING_EXCERPT_CHARS],
            [reference for _, reference in unique_checked.values()],
        )
        reference_contexts, truncated = _select_reference_contexts(
            list(unique_checked.values()), keep=reasoning_references)
        if truncated:
            flags.append("MVP_REFERENCE_CONTEXT_TRUNCATED")
        if reference_contexts and not reasoning_references:
            flags.append("REFERENCE_CONTEXT_NOT_RELEVANT")
        if (legal_references or reference_contexts) and not reasoning_references:
            flags.append("REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET")
        v1_topics = [topic for topic in dict.fromkeys(generation.legal_issues) if topic != "other"]
        return PreparedClause(
            clause=clause, generation=generation, grounded=grounded, source_tags=source_tags,
            flags=flags, attempts=attempts, legal_references=legal_references,
            reference_contexts=reference_contexts, reasoning_references=reasoning_references,
            legal_context_status=legal_context_status, legal_context_text=legal_context_text,
            retrieval_status=(
                "references_found" if unique_references or unique_checked else (
                    "blocked" if clause.query_generation_blockers or (
                        generation.queries and not selected_queries and source_binding_incomplete
                    ) else
                    "candidates_not_validated" if retrieved_count else "insufficient_information"
                )
            ),
            retrieved_count=retrieved_count, query_count=len(generation.queries),
            unmatched_v1_count=len(set(v1_topics) - set(source_tags)),
            candidate_topics=list(dict.fromkeys([*v1_topics, *(risk.issue_code for risk in grounded)])),
            order=order,
        )

    def _finalize_clause(self, prepared: PreparedClause, report_clauses: Sequence[ContractClause],
                         screening: ClauseScreening | None
                         ) -> tuple[MvpContractRiskItem, ClauseTrace]:
        """Pass two: the model's choices (if any) plus keyword picks, worded only by the catalog."""
        clause, flags = prepared.clause, list(prepared.flags)
        ai_picks: list[RiskPick] = []
        observations: list[MvpLegalObservation] = []
        reasoning_status = "deterministic_only"
        reasoning_error_code = None
        reasoning_input_tokens = None
        reasoning_output_tokens = None
        reasoning_request_count = 0
        # Screening status comes only from what really happened, leaf window by leaf window.
        reasons: list[str] = []
        windows_total = windows_completed = 0
        if clause.query_generation_blockers:
            reasons.append("source_blocked")
        if screening is None:
            if self.reasoner is None or self.max_reasoning_clauses == 0:
                reasons.append("no_reasoner")   # no reasoner, or screening switched off
        else:
            leaves = screening.leaves
            ok = [leaf for leaf in leaves if leaf.status == "ok"]
            windows_total, windows_completed = len(leaves), len(ok)
            ai_picks = [pick for leaf in ok for pick in leaf.picks]
            observations = [obs for leaf in ok for obs in leaf.observations]
            statuses = {leaf.status for leaf in leaves}
            if "error" in statuses:
                reasons.append("provider_error")
                flags.append("LEGAL_REASONING_FALLBACK")
            if "unit_too_long" in statuses:
                reasons.append("unit_too_long")
            if "unprocessed" in statuses:
                reasons.append("budget_exhausted")
                flags.append("LEGAL_REASONING_BUDGET_EXCEEDED")
            if any(leaf.overrun for leaf in ok):
                # The result is kept, but a call that broke the budget is never a complete screening.
                reasons.append("budget_exhausted")
                flags.append("SCREENING_BUDGET_OVERRUN")
            rejected_items = sum(leaf.rejected_items for leaf in ok)
            rejected_notes = sum(leaf.rejected_notes for leaf in ok)
            if rejected_items:
                reasons.append("items_rejected")   # a rejected legal note only flags
                flags.append("AI_RISK_ITEM_REJECTED")
            if rejected_notes:
                flags.append("LEGAL_NOTE_REJECTED")
            dropped = any(leaf.references_dropped for leaf in ok)
            reference_unused = any(
                leaf.references_sent and not leaf.observations for leaf in ok)
            if dropped:   # contract-only screening stands; the optional legal context was left out
                flags.append("REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET")
            if observations:
                flags.append("LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW")
            if reference_unused:
                flags.append("REFERENCE_CONTEXT_UNUSED")
            if len(leaves) > 1:
                flags.append("LONG_CLAUSE_WINDOWED")
            reasoning_request_count = screening.item_requests
            failed = [leaf for leaf in leaves if leaf.status in ("error", "unit_too_long")]
            if failed:
                reasoning_error_code = failed[0].error_code
            if ok:
                reasoning_input_tokens = sum(leaf.input_tokens for leaf in ok)
                outputs = [leaf.output_tokens for leaf in ok if leaf.output_tokens is not None]
                reasoning_output_tokens = sum(outputs) if outputs else None
                reasoning_status = (
                    "gemini_partial_source_checked"
                    if rejected_items or rejected_notes or reference_unused or dropped
                    or len(ok) < len(leaves) else "gemini_source_checked"
                )
            elif screening.item_requests or failed:
                reasoning_status = "deterministic_fallback"
            if leaves and not reasons and not screening.covers_all_units():
                reasons.append("provider_error")   # defensive: never complete without full coverage
        keyword = keyword_picks(clause, prepared.grounded)
        if len(keyword) < len(prepared.grounded):
            flags.append("RISK_ANCHOR_OUTSIDE_SUPPORTED_SEGMENTS")
        covered = {pick.issue_code for pick in ai_picks}
        if not has_selectable_text(clause.source_text):
            reasons.append("no_selectable_text")
        screening_complete = not reasons
        picks = [*ai_picks, *(pick for pick in keyword if pick.issue_code not in covered)]
        rendered = render_clause(clause, picks, report_clauses, screening_complete=screening_complete)
        if screening_complete and rendered.dropped:      # reasons today: "spans_exceeded", "risk_cap" (MAX_RISKS); any drop is a lost risk
            # A risk that was found but cannot be shown (its source needs more spans than a risk can list, or more than MAX_RISKS were
            # found) must not leave the clause "complete": it is reported like any rejected item (existing reason, no new vocabulary) (W1-T3).
            reasons.append("items_rejected")
            screening_complete = False
            rendered = render_clause(clause, picks, report_clauses, screening_complete=False)
        telemetry.record(
            "clause_outcome", clause_id=clause.clause_id, screening_status="complete" if screening_complete else "incomplete",
            reasoning_status=reasoning_status, reasons=sorted(set(reasons)), error_code=reasoning_error_code,
            windows_total=windows_total, windows_completed=windows_completed, requests=reasoning_request_count,
            rejected_items=sum(leaf.rejected_items for leaf in screening.leaves if leaf.status == "ok")
            if screening is not None else 0)
        if any(trace.origin == "ai" for trace in rendered.traces):
            flags.append("AI_RISK_SELECTION_UNVERIFIED")
        flags.extend(sorted(rendered.flags))
        risks = rendered.potential_risks
        item = MvpContractRiskItem(
            clause_id=clause.clause_id, source_text=clause.source_text,
            source_segments=clause.source_segments,
            source_identity_sha256=_source_identity(clause),
            ai_issue_suggestions=prepared.generation.legal_issues,
            source_matched_issue_suggestions=prepared.source_tags,
            issue_explanation=rendered.issue_explanation,
            potential_risks=risks,
            unclear_points=rendered.unclear_points,
            legal_observations=observations,
            reasoning_status=reasoning_status,
            reasoning_error_code=reasoning_error_code,
            reasoning_input_tokens=reasoning_input_tokens,
            reasoning_output_tokens=reasoning_output_tokens,
            reasoning_request_count=reasoning_request_count,
            screening_status="complete" if screening_complete else "incomplete",
            screening_incomplete_reasons=list(dict.fromkeys(reasons)),
            screening_windows_total=windows_total,
            screening_windows_completed=windows_completed,
            legal_context_status=prepared.legal_context_status,
            legal_context_explanation=prepared.legal_context_text,
            attention_level="clarify_before_signing" if risks else "human_review_needed",
            attention_basis=(
                "Có chủ đề đã được đối chiếu với cụm từ trong nguyên văn; mức lưu ý là ưu tiên hỏi rõ, "
                "không phải mức độ vi phạm pháp luật."
                if risks else
                "Không có issue suggestion nào được đối chiếu với cụm từ trong nguyên văn."
            ),
            student_questions=rendered.student_questions,
            query_attempts=prepared.attempts,
            retrieved_candidate_count=prepared.retrieved_count,
            legal_references=prepared.legal_references,
            reference_contexts=prepared.reference_contexts,
            retrieval_status=prepared.retrieval_status,
            review_flags=sorted(set(flags)),
        )
        return item, ClauseTrace(clause.clause_id, rendered.traces, rendered.dropped)

    def _lexical_arguments(self, clause: ContractClause, semantic_query: str) -> dict[str, str]:
        """A short lexical phrase from the clause's own text, or nothing (old behaviour). Only reached for
        queries that already passed the source gate."""
        if self.lexical_query_builder is None:
            return {}
        concept = self.lexical_query_builder.build(clause.source_text, semantic_query)
        return {"lexical_query": concept.phrase} if concept is not None else {}

    def _retrieve_query(self, clause: ContractClause, ocr_run_id: UUID,
                        original: LegalQuery, issue_tags: list[str]
                        ) -> tuple[list[MvpRetrievalAttempt], list[ValidatedEvidence],
                                   list[SourceCheckedReferenceContext], str | None]:
        """Last element: ``None`` when the query ran to the end, else ``"service"`` or ``"data"``."""
        root = _lineage(clause, ocr_run_id, original.text, bound_issue_codes=issue_tags)
        current = original
        parent = None
        records: list[MvpRetrievalAttempt] = []
        accepted: list[ValidatedEvidence] = []
        accepted_checked: list[SourceCheckedReferenceContext] = []
        for depth in range(MAX_RETRIEVAL_REWRITES_PER_QUERY + 1):
            lineage = root if depth == 0 else _lineage(
                clause, ocr_run_id, current.text, root_query_id=root.root_query_id,
                parent_query_id=parent, rewrite_depth=depth, bound_issue_codes=issue_tags,
            )
            try:
                started = time.monotonic()
                with ai_request_context(item_id=clause.clause_id):   # the embedding call is tagged with its clause
                    candidates = self.retrieval.retrieve(
                        current.text, **self._lexical_arguments(clause, current.text))
                retrieved_at = time.monotonic()
                selected = candidates[:MAX_EXPANDED_PER_QUERY]
                contexts = self.retrieval.expand(selected)
                telemetry.record(
                    "retrieval", clause_id=clause.clause_id, depth=depth, candidates=len(candidates),
                    expanded=len(contexts), retrieve_ms=round((retrieved_at - started) * 1000),
                    expand_ms=round((time.monotonic() - retrieved_at) * 1000))
            except (*_SERVICE_ERRORS, *_DATA_ERRORS) as exc:
                failure = "service" if isinstance(exc, _SERVICE_ERRORS) else "data"
                # Category and exception type only: the message may carry row or query content.
                logger.warning("retrieval_error %s", json.dumps(
                    {"category": failure, "exception_type": type(exc).__name__}, separators=(",", ":")))
                telemetry.record("retrieval_error", clause_id=clause.clause_id, depth=depth, error_category=failure,
                                 error_code=type(exc).__name__, elapsed_ms=round((time.monotonic() - started) * 1000))
                records.append(MvpRetrievalAttempt(
                    query_text=current.text, lineage=lineage, relevance_grade="insufficient",
                    retrieved_candidate_count=0, expanded_candidate_count=0,
                    validated_evidence_count=0, outcome="abstain",
                ))
                return records, [], [], failure
            evidence = [item for context in contexts
                        if (item := validate_expanded_evidence(context)) is not None]
            checked = [item for context in contexts
                       if (item := validate_reference_context(context)) is not None]
            checked_ids = {id(item.expanded) for item in checked}
            reason_counts: dict[str, int] = {}
            for context in contexts:
                codes = context.blocked_reason_codes or (
                    ["REFERENCE_SOURCE_CHECK_REJECTED"] if id(context) not in checked_ids else []
                )
                for code in set(codes):
                    reason_counts[code] = reason_counts.get(code, 0) + 1
            safe_contexts = [item.expanded for item in checked]
            safe_contexts.extend(item.expanded for item in evidence
                                 if item.expanded not in safe_contexts)
            grade = _grade_documents(current.text, safe_contexts)
            suitable = grade == "relevant" and bool(safe_contexts)
            retry_query = (_rewrite_once(clause, issue_tags, original)
                           if not suitable and depth == 0 else None)
            if retry_query is not None and not _bind_legacy_query(clause, retry_query, issue_tags):
                retry_query = None
            outcome = "accepted_reference" if suitable else (
                "retry" if retry_query is not None else "abstain"
            )
            records.append(MvpRetrievalAttempt(
                query_text=current.text, lineage=lineage,
                relevance_grade=grade, retrieved_candidate_count=len(candidates),
                expanded_candidate_count=len(contexts), validated_evidence_count=len(evidence),
                source_checked_context_count=len(checked),
                context_block_reason_counts=reason_counts,
                outcome=outcome,
            ))
            if suitable:
                accepted = evidence
                accepted_checked = checked
                break
            if retry_query is None:
                break
            parent, current = lineage.query_id, retry_query
        return records, accepted, accepted_checked, None


_FROM_ENV = object()


def build_mvp_contract_review_service(namespace: VectorNamespace, *,
                                      supabase_client=None,
                                      generator=None, reasoner=None,
                                      lexical_query_builder=_FROM_ENV) -> MvpContractReviewService:
    """Wire existing Gemini v1, Embedding 2 and Supabase components to an approved namespace.

    ``lexical_query_builder`` defaults to the feature flag (OFF unless
    ``LEGAL_RAG_SOURCE_GROUNDED_LEXICAL_ENABLED`` is explicitly truthy); pass None to force it off."""
    from app.core.config import GeminiEmbeddingSettings

    query_generator = generator if generator is not None else GeminiLegalQueryGenerator(
        GeminiLegalQuerySettings.from_env()
    )
    embedding_settings = GeminiEmbeddingSettings.from_env()
    embedding_settings.require_live_configuration()
    embedding_provider = GeminiEmbeddingProvider(embedding_settings)
    client = supabase_client if supabase_client is not None else get_supabase_client()
    repository = SupabaseLegalVectorRepository(client)
    retrieval = HybridRetrievalService(namespace, embedding_provider, repository)
    live_reasoner = reasoner if reasoner is not None else GeminiLegalReasoner(
        GeminiReasoningSettings.from_env()
    )
    builder = lexical_builder_from_env() if lexical_query_builder is _FROM_ENV else lexical_query_builder
    return MvpContractReviewService(query_generator, retrieval, reasoner=live_reasoner, lexical_query_builder=builder)
