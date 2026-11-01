"""Small MVP coordinator for private contract screening and legal retrieval."""

from __future__ import annotations

import hashlib
import re
from uuid import UUID

from app.integrations.ai.gemini_embedding import GeminiEmbeddingError, GeminiEmbeddingProvider
from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    QueryGenerationError,
)
from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningError,
    GeminiReasoningSettings,
)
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
    MvpLegalReference,
    MvpQueryLineage,
    MvpReferenceContext,
    MvpRetrievalAttempt,
)
from app.services.contract_legal_retrieval import (
    MAX_CLAUSES,
    MAX_EXPANDED_PER_QUERY,
    MAX_QUERIES_TOTAL,
    extract_contract_clauses,
)
from app.services.legal_query_planning import _IDENTIFIER, _source_identity
from app.services.legal_reasoning_mvp import (
    legal_context_explanation,
    reason_from_contract,
    validate_gemini_reasoning,
)
from app.services.legal_retrieval import (
    HybridRetrievalService,
    validate_expanded_evidence,
    validate_reference_context,
)
from app.services.semantic_legal_query_planning import _PRESUPPOSITION, _normalized

MAX_RETRIEVAL_REWRITES_PER_QUERY = 1
MAX_REASONING_CLAUSES_PER_REPORT = 3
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
    return list(found.values())[:24]


def _is_structural_reference_excerpt(excerpt: str) -> bool:
    value = excerpt.strip()
    if _STRUCTURAL_REFERENCE.fullmatch(value):
        return True
    return bool(
        _ARTICLE_REFERENCE_HEADING.fullmatch(value)
        and not re.search(r"[.!?;:]\s*$", value)
    )


def _rank_reasoning_references(
    candidates: list[tuple[str, MvpLegalReference | MvpReferenceContext]],
) -> list[MvpLegalReference | MvpReferenceContext]:
    """Select source-checked excerpts relevant to the accepted retrieval query."""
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
    return [reference for _, _, reference in ranked[:2]]


class MvpContractReviewService:
    """Orchestrate v1 query generation, bounded retrieval and a cautious report."""

    def __init__(self, generator, retrieval: HybridRetrievalService, *,
                 reasoner=None, max_rewrites_per_query: int = 1,
                 max_reasoning_clauses: int = MAX_REASONING_CLAUSES_PER_REPORT,
                 max_retrieval_queries_per_clause: int = 3):
        if max_rewrites_per_query != MAX_RETRIEVAL_REWRITES_PER_QUERY:
            raise ValueError("MVP retrieval allows at most one rewrite per query")
        if not 0 <= max_reasoning_clauses <= MAX_REASONING_CLAUSES_PER_REPORT:
            raise ValueError("MVP reasoning clause budget invalid")
        if not 1 <= max_retrieval_queries_per_clause <= 3:
            raise ValueError("MVP retrieval query budget invalid")
        self.generator = generator
        self.retrieval = retrieval
        self.reasoner = reasoner
        self.max_reasoning_clauses = max_reasoning_clauses
        self.max_retrieval_queries_per_clause = max_retrieval_queries_per_clause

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
        if len(clauses) > MAX_CLAUSES or any(clause.contract_id != contract_id for clause in clauses):
            raise ValueError("MVP review clause identity or budget mismatch")
        if len({clause.clause_id for clause in clauses}) != len(clauses):
            raise ValueError("duplicate clause identity in MVP review")
        items = []
        remaining_queries = MAX_QUERIES_TOTAL
        remaining_reasoning = self.max_reasoning_clauses
        for clause in clauses:
            item, query_count, reasoning_attempted = self._review_clause(
                clause, ocr_run_id, max_queries=remaining_queries,
                allow_reasoning=remaining_reasoning > 0,
            )
            items.append(item)
            remaining_queries = max(0, remaining_queries - query_count)
            if reasoning_attempted:
                remaining_reasoning -= 1
        if any(item.legal_references or item.reference_contexts for item in items):
            status = "ready_for_human_review"
        elif any(item.source_matched_issue_suggestions for item in items):
            status = "needs_review"
        else:
            status = "insufficient_information"
        flags = sorted({flag for item in items for flag in item.review_flags})
        return MvpContractRiskReport(
            contract_id=contract_id, ocr_run_id=ocr_run_id,
            status=status, legal_status=LEGAL_STATUS_UNVERIFIED, items=items,
            review_flags=flags,
        )

    def _review_clause(self, clause: ContractClause, ocr_run_id: UUID, *, max_queries: int,
                       allow_reasoning: bool
                       ) -> tuple[MvpContractRiskItem, int, bool]:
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
                generation = self.generator.generate(clause)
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
        risks, explanation, questions = reason_from_contract(
            clause, generation.legal_issues, _ANCHORS, _ISSUE_COPY,
        )
        source_tags = [risk.issue_code for risk in risks]
        flags = [*generation.review_flags]
        source_binding_incomplete = bool(set(generation.legal_issues) - set(source_tags))
        if source_binding_incomplete:
            flags.append("ISSUE_SUGGESTION_NOT_SOURCE_MATCHED")
            flags.append("QUERY_ISSUE_BINDING_UNRESOLVED")

        attempts: list[MvpRetrievalAttempt] = []
        references: list[MvpLegalReference] = []
        checked_references: list[MvpReferenceContext] = []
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
            query_attempts, accepted, checked, retrieval_failed = self._retrieve_query(
                clause, ocr_run_id, original, bound_codes,
            )
            attempts.extend(query_attempts)
            references.extend(_references(accepted))
            checked_query = next(
                (attempt.query_text for attempt in reversed(query_attempts)
                 if attempt.outcome == "accepted_reference"),
                None,
            )
            checked_items = _reference_contexts(checked)
            checked_references.extend(checked_items)
            if checked_query is not None:
                reasoning_reference_candidates.extend(
                    (checked_query, reference) for reference in checked_items
                )
                reasoning_reference_candidates.extend(
                    (checked_query, reference) for reference in _references(accepted)
                )
            if retrieval_failed:
                flags.append("RETRIEVAL_SERVICE_UNAVAILABLE")

        unique_references = {(item.document_id, item.source_sha256, item.scope_id,
                              item.source_span.block_index, item.source_span.start,
                              item.source_span.end): item for item in references}
        unique_checked = {(item.namespace_id, item.chunk_id, item.document_id,
                           item.scope_id, item.source_span.block_index,
                           item.source_span.start, item.source_span.end): item
                          for item in checked_references}
        if len(unique_references) > 24:
            flags.append("MVP_REFERENCE_BUDGET_EXCEEDED")
        retrieved_count = sum(attempt.retrieved_candidate_count for attempt in attempts)
        legal_context_status, legal_context_text = legal_context_explanation(
            bool(unique_references), bool(unique_checked),
        )
        if not explanation:
            explanation = (
                "Chưa đủ căn cứ để gắn một nhóm vấn đề cụ thể với nguyên văn điều khoản. "
                "Hãy kiểm tra nội dung OCR và yêu cầu làm rõ điều khoản trước khi ký."
            )
            questions = ["Điều kiện, thời hạn, chi phí và cách xử lý khi có bất đồng được ghi rõ ở đâu?"]
        legal_references = list(unique_references.values())[:24]
        reference_contexts = list(unique_checked.values())[:24]
        reasoning_references = [reference for reference in _rank_reasoning_references(
            [(query, reference) for query, reference in reasoning_reference_candidates
             if len(reference.excerpt) <= 2000]
        )]
        if reference_contexts and not reasoning_references:
            flags.append("REFERENCE_CONTEXT_NOT_RELEVANT")
        if (legal_references or reference_contexts) and not reasoning_references:
            flags.append("REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET")
        legal_observations = []
        unclear_points = []
        reasoning_status = "deterministic_only"
        reasoning_error_code = None
        reasoning_input_tokens = None
        reasoning_output_tokens = None
        reasoning_request_count = 0
        reasoning_attempted = False
        if self.reasoner is not None and risks and not clause.query_generation_blockers:
            if not allow_reasoning:
                flags.append("LEGAL_REASONING_BUDGET_EXCEEDED")
            else:
                reasoning_attempted = True
                try:
                    result = self.reasoner.generate(clause, risks, reasoning_references)
                    reasoning_input_tokens = result.input_tokens
                    reasoning_output_tokens = result.output_tokens
                    reasoning_request_count = result.request_count
                    proposed_risks, legal_observations = validate_gemini_reasoning(
                        clause, result.candidate, risks, reasoning_references,
                    )
                    risks = proposed_risks
                    explanation = result.candidate.explanation
                    unclear_points = result.candidate.unclear_points
                    questions = result.candidate.questions
                    reasoning_status = ("gemini_partial_source_checked"
                                        if result.candidate.status == "uncertain" or (
                                            reasoning_references and not legal_observations
                                        )
                                        else "gemini_source_checked")
                    if result.candidate.status == "uncertain":
                        flags.append("LEGAL_REASONING_UNCERTAIN_REQUIRES_REVIEW")
                    if legal_observations:
                        flags.append("LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW")
                    if reasoning_references and not legal_observations:
                        flags.append("REFERENCE_CONTEXT_UNUSED")
                except (GeminiReasoningError, ValueError, TypeError, AttributeError) as exc:
                    reasoning_status = "deterministic_fallback"
                    reasoning_error_code = (exc.category if isinstance(exc, GeminiReasoningError)
                                            else "reasoning_validation_failed")
                    if isinstance(exc, GeminiReasoningError):
                        reasoning_request_count = exc.request_count
                    flags.append("LEGAL_REASONING_FALLBACK")
        item = MvpContractRiskItem(
            clause_id=clause.clause_id, source_text=clause.source_text,
            source_segments=clause.source_segments,
            source_identity_sha256=_source_identity(clause),
            ai_issue_suggestions=generation.legal_issues,
            source_matched_issue_suggestions=source_tags,
            issue_explanation=explanation,
            potential_risks=risks,
            unclear_points=unclear_points,
            legal_observations=legal_observations,
            reasoning_status=reasoning_status,
            reasoning_error_code=reasoning_error_code,
            reasoning_input_tokens=reasoning_input_tokens,
            reasoning_output_tokens=reasoning_output_tokens,
            reasoning_request_count=reasoning_request_count,
            legal_context_status=legal_context_status,
            legal_context_explanation=legal_context_text,
            attention_level="clarify_before_signing" if source_tags else "human_review_needed",
            attention_basis=(
                "Có chủ đề đã được đối chiếu với cụm từ trong nguyên văn; mức lưu ý là ưu tiên hỏi rõ, "
                "không phải mức độ vi phạm pháp luật."
                if source_tags else
                "Không có issue suggestion nào được đối chiếu với cụm từ trong nguyên văn."
            ),
            student_questions=questions,
            query_attempts=attempts,
            retrieved_candidate_count=retrieved_count,
            legal_references=legal_references,
            reference_contexts=reference_contexts,
            retrieval_status="references_found" if unique_references or unique_checked else (
                "blocked" if clause.query_generation_blockers or (
                    generation.queries and not selected_queries and source_binding_incomplete
                ) else
                "candidates_not_validated" if retrieved_count else "insufficient_information"
            ),
            review_flags=sorted(set(flags)),
        )
        return item, len(generation.queries), reasoning_attempted

    def _retrieve_query(self, clause: ContractClause, ocr_run_id: UUID,
                        original: LegalQuery, issue_tags: list[str]
                        ) -> tuple[list[MvpRetrievalAttempt], list[ValidatedEvidence],
                                   list[SourceCheckedReferenceContext], bool]:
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
                candidates = self.retrieval.retrieve(current.text)
                selected = candidates[:MAX_EXPANDED_PER_QUERY]
                contexts = self.retrieval.expand(selected)
            except (GeminiEmbeddingError, LegalVectorStoreError):
                records.append(MvpRetrievalAttempt(
                    query_text=current.text, lineage=lineage, relevance_grade="insufficient",
                    retrieved_candidate_count=0, expanded_candidate_count=0,
                    validated_evidence_count=0, outcome="abstain",
                ))
                return records, [], [], True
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
        return records, accepted, accepted_checked, False


def build_mvp_contract_review_service(namespace: VectorNamespace, *,
                                      supabase_client=None,
                                      generator=None, reasoner=None) -> MvpContractReviewService:
    """Wire existing Gemini v1, Embedding 2 and Supabase components to an approved namespace."""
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
    return MvpContractReviewService(query_generator, retrieval, reasoner=live_reasoner)
