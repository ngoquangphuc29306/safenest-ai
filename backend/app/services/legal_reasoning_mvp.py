"""Deterministic contract reasoning after bounded retrieval; no legal conclusions."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningCandidate
from app.integrations.ai.gemini_semantic_query_planner import SemanticSourceQuote
from app.schemas.contract_legal_queries import ContractClause, LegalIssueSourceSpan
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.schemas.mvp_contract_review import (
    MvpLegalObservation,
    MvpLegalReference,
    MvpPotentialRisk,
    MvpReferenceContext,
)
from app.services.contract_risk_presentation import (
    LEGAL_OBSERVATION_TEXT,
    TOPIC_DEFAULT_RISK_TYPE,
    RiskPick,
    SelectionWindow,
    body_unit,
    segment_base,
    title_end,
)
from app.services.legal_query_planning import _IDENTIFIER, _context_range
from app.services.semantic_legal_query_planning import _PRESUPPOSITION, _normalized
from app.services.semantic_legal_query_planning_lite import _bind_quote, _occurrences

_POTENTIAL_RISK = {
    "deposit": "Có thể phát sinh tranh chấp về khoản cọc nếu điều kiện giữ, khấu trừ hoặc hoàn trả chưa rõ.",
    "termination": "Có thể phát sinh tranh chấp khi thời hạn và cách thông báo chấm dứt chưa rõ.",
    "repair": "Có thể phát sinh chi phí hoặc chậm sửa chữa nếu trách nhiệm các bên chưa rõ.",
    "compensation": "Có thể phát sinh bất đồng về mức bồi thường và cách xác định thiệt hại.",
    "privacy": "Có thể ảnh hưởng quyền sử dụng phòng nếu điều kiện vào phòng và thông báo chưa rõ.",
    "electricity": "Có thể phát sinh chi phí điện khó đối chiếu nếu cách tính chưa rõ.",
    "water": "Có thể phát sinh chi phí nước khó đối chiếu nếu cách tính chưa rõ.",
    "tenant_obligation": "Có thể phát sinh bất đồng nếu phạm vi nghĩa vụ của người thuê chưa rõ.",
    "landlord_obligation": "Có thể phát sinh bất đồng nếu thời hạn và phạm vi trách nhiệm của chủ nhà chưa rõ.",
}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_VIETNAMESE_PROSE = re.compile(
    r"\b(?:cần|chưa|điều|khoản|thuê|cọc|phòng|hợp|đồng|theo|được|nếu|khi|"
    r"người|bên|chủ|tiền|tài|liệu|văn|bản|hỏi|trả)\b", re.IGNORECASE,
)
_RISK_TOPIC = {
    "deposit": re.compile(r"cọc", re.IGNORECASE),
    "termination": re.compile(r"chấm\s*dứt|báo\s*trước|trả\s*phòng", re.IGNORECASE),
    "repair": re.compile(r"sửa\s*chữa|hư\s*hỏng|bảo\s*trì", re.IGNORECASE),
    "compensation": re.compile(r"bồi\s*thường|thiệt\s*hại", re.IGNORECASE),
    "privacy": re.compile(r"vào\s*phòng|phá\s*khóa|phá\s*khoá|riêng\s*tư", re.IGNORECASE),
    "electricity": re.compile(r"điện", re.IGNORECASE),
    "water": re.compile(r"nước", re.IGNORECASE),
    "tenant_obligation": re.compile(r"bên\s*thuê|người\s*thuê", re.IGNORECASE),
    "landlord_obligation": re.compile(r"chủ\s*nhà|bên\s*cho\s*thuê", re.IGNORECASE),
}
_REFERENCE_ACTORS = {
    "landlord": re.compile(r"\b(?:bên cho thuê|người cho thuê|chủ nhà)\b", re.IGNORECASE),
    "tenant": re.compile(r"\b(?:bên thuê|người thuê|sinh viên)\b", re.IGNORECASE),
}
_REFERENCE_ACTIONS = {
    "termination": re.compile(r"\bchấm dứt\b", re.IGNORECASE),
    "recovery": re.compile(r"\bthu hồi\b", re.IGNORECASE),
    "compensation": re.compile(r"\bbồi thường\b", re.IGNORECASE),
    "deposit_deduction": re.compile(r"\bkhấu trừ\b", re.IGNORECASE),
    "room_entry": re.compile(r"\bvào phòng\b", re.IGNORECASE),
    "price_change": re.compile(r"\b(?:tăng|điều chỉnh) giá\b", re.IGNORECASE),
}
_REFERENCE_GENERALIZATION = re.compile(
    r"\b(?:mọi trường hợp|bất kỳ trường hợp nào|không có ngoại lệ|luôn luôn|đương nhiên)\b",
    re.IGNORECASE,
)
_REFERENCE_EXCEPTION = re.compile(r"\b(?:trừ trường hợp|ngoại trừ|ngoại lệ)\b", re.IGNORECASE)
_REFERENCE_PERIOD = re.compile(r"\b\d+\s*(?:ngày|tháng|năm|giờ)\b", re.IGNORECASE)
_SYMMETRIC_PARTIES = re.compile(
    r"\b(?:bên nào|bên vi phạm|mỗi bên|bất kỳ bên nào|hai bên đều)\b", re.IGNORECASE,
)
_ONE_SIDED_ASSERTION = re.compile(
    r"\b(?P<actor>bên cho thuê|chủ nhà|bên thuê|người thuê|sinh viên)\b"
    r"[^.;\n?]{0,35}\b(?:có quyền|được|phải|có thể|sẽ)\b"
    r"[^.;\n?]{0,35}\b(?P<action>chấm dứt|bồi thường|khấu trừ|giữ cọc|"
    r"hoàn cọc|sửa chữa|vào phòng|tăng giá)\b", re.IGNORECASE,
)
_ASSERTED_DEDUCTION = re.compile(
    r"\b(?:đã|chắc chắn|đương nhiên)\s+(?:bị\s+)?(?:khấu trừ|trừ|giữ lại|mất)\b",
    re.IGNORECASE,
)
_UNSEEN_EXCEPTION = re.compile(
    r"\btrừ\b[^.;\n]{0,55}?\b(?:tại|theo)\s+(khoản|điều|điểm)\s+(\d+|[a-z])\b",
    re.IGNORECASE,
)
_EXCEPTION_CONTENT_CLAIM = re.compile(
    r"\b(?:(?:khoản|điều|điểm)\s+(?:\d+|[a-z])|ngoại lệ)\s+"
    r"(?:cho phép|gồm|bao gồm|áp dụng|là|nêu rõ|quy định rằng)\b",
    re.IGNORECASE,
)


def _validate_reference_interpretation(quote: str, observation: str) -> None:
    """Reject detectable scope changes; semantic correctness still needs human review."""
    source = _normalized(quote)
    claim = _normalized(observation)
    source_actors = {name for name, pattern in _REFERENCE_ACTORS.items() if pattern.search(source)}
    claim_actors = {name for name, pattern in _REFERENCE_ACTORS.items() if pattern.search(claim)}
    if (source_actors != claim_actors
            or any(pattern.search(claim) and not pattern.search(source)
                   for pattern in _REFERENCE_ACTIONS.values())
            or (_REFERENCE_GENERALIZATION.search(claim)
                and not _REFERENCE_GENERALIZATION.search(source))):
        raise ValueError("reasoning_reference_claim_unsupported")
    if "không được" in source and not any(
        phrase in claim for phrase in ("không được", "không có quyền", "bị cấm")
    ):
        raise ValueError("reasoning_reference_qualifier_omitted")
    if (_REFERENCE_EXCEPTION.search(source) and not _REFERENCE_EXCEPTION.search(claim)):
        raise ValueError("reasoning_reference_qualifier_omitted")
    if ("trong thời hạn thuê" in source and not any(
        phrase in claim for phrase in (
            "thời hạn thuê", "thời gian thuê", "hợp đồng thuê còn hiệu lực",
        )
    )):
        raise ValueError("reasoning_reference_qualifier_omitted")
    if (re.search(r"\b(?:nếu|khi|trong trường hợp)\b", source)
            and not re.search(r"\b(?:nếu|khi|trong trường hợp)\b", claim)):
        raise ValueError("reasoning_reference_qualifier_omitted")
    if any(_normalized(period.group()) not in claim for period in _REFERENCE_PERIOD.finditer(source)):
        raise ValueError("reasoning_reference_qualifier_omitted")
    if _REFERENCE_EXCEPTION.search(source):
        for target in re.findall(r"\b(?:khoản|điều)\s*\d+\b", source):
            if _normalized(target) not in claim:
                raise ValueError("reasoning_reference_qualifier_omitted")


def _validate_reference_quote_scope(excerpt: str, quote: str) -> None:
    """Reject a quote that drops a condition from its enclosing source sentence."""
    if excerpt.count(quote) != 1:
        raise ValueError("reasoning_reference_quote_ambiguous")
    start = excerpt.index(quote)
    context_start, context_end = _context_range(excerpt, start, start + len(quote))
    context = _normalized(excerpt[context_start:context_end])
    quoted = _normalized(quote)
    if ((_REFERENCE_EXCEPTION.search(context) and not _REFERENCE_EXCEPTION.search(quoted))
            or ("trong thời hạn thuê" in context and "trong thời hạn thuê" not in quoted)
            or (re.search(r"\b(?:nếu|khi|trong trường hợp)\b", context)
                and not re.search(r"\b(?:nếu|khi|trong trường hợp)\b", quoted))
            or any(_normalized(period.group()) not in quoted
                   for period in _REFERENCE_PERIOD.finditer(context))):
        raise ValueError("reasoning_reference_quote_omits_qualifier")


def _validate_contract_risk_scope(
    clause: ContractClause, candidate: GeminiReasoningCandidate,
) -> None:
    """Reject clear one-sided rights and unsupported asserted deductions."""
    for risk in candidate.risks:
        source_quote = _normalized(risk.exact_quote)
        risk_prose = _normalized(f"{risk.description} {risk.reason}")
        one_sided = _ONE_SIDED_ASSERTION.search(risk_prose)
        source_actors = {name for name, pattern in _REFERENCE_ACTORS.items()
                         if pattern.search(source_quote)}
        claimed_actors = ({name for name, pattern in _REFERENCE_ACTORS.items()
                           if one_sided and pattern.fullmatch(one_sided.group("actor"))})
        source_rights = {
            name for match in _ONE_SIDED_ASSERTION.finditer(source_quote)
            if one_sided and match.group("action") == one_sided.group("action")
            for name, pattern in _REFERENCE_ACTORS.items()
            if pattern.fullmatch(match.group("actor"))
        }
        if one_sided and (_SYMMETRIC_PARTIES.search(source_quote)
                          or (len(source_rights) == 1 and claimed_actors != source_rights)
                          or (not source_rights and len(source_actors) == 1
                              and claimed_actors != source_actors)):
            raise ValueError("reasoning_contract_actor_narrowed")
        if _ASSERTED_DEDUCTION.search(risk_prose) and not _ASSERTED_DEDUCTION.search(
            _normalized(clause.source_text)
        ):
            raise ValueError("reasoning_contract_inference_as_fact")
        if (_REFERENCE_GENERALIZATION.search(risk_prose)
                and not _REFERENCE_GENERALIZATION.search(source_quote)):
            raise ValueError("reasoning_contract_condition_generalized")


def _find_anchor(clause: ContractClause, phrases: Sequence[str], from_offset: int):
    """First phrase occurrence at or after ``from_offset`` (segment order, then phrase order)."""
    for index, segment in enumerate(clause.source_segments):
        local_from = max(0, from_offset - segment_base(clause, index))
        if local_from >= len(segment.source_text):
            continue
        for phrase in phrases:
            found = re.compile(re.escape(phrase), re.IGNORECASE).search(segment.source_text, local_from)
            if found:
                return index, segment, found
    return None


def title_only_topics(clause: ContractClause, suggested_issues: Sequence[str],
                      anchors: Mapping[str, Sequence[str]]) -> list[str]:
    """Topics whose anchor phrase occurs in the article title but nowhere in the body."""
    body_start = title_end(clause.source_text)
    if body_start == 0:
        return []
    return [
        code for code in dict.fromkeys(suggested_issues)
        if (phrases := anchors.get(code, ()))
        and _find_anchor(clause, phrases, 0) is not None
        and _find_anchor(clause, phrases, body_start) is None
    ]


def reason_from_contract(
    clause: ContractClause,
    suggested_issues: Sequence[str],
    anchors: Mapping[str, Sequence[str]],
    issue_copy: Mapping[str, tuple[str, Sequence[str]]],
) -> tuple[list[MvpPotentialRisk], str, list[str]]:
    """Keep each risk tied to an exact substring of one verified source segment.

    Anchors are searched in the article body only: a phrase that appears just in the article
    title is not evidence of a duty in the body (see ``title_only_topics``).
    """
    risks: list[MvpPotentialRisk] = []
    explanations: list[str] = []
    questions: list[str] = []
    body_start = title_end(clause.source_text)
    for code in dict.fromkeys(suggested_issues):
        if code not in issue_copy:
            continue
        match = _find_anchor(clause, anchors.get(code, ()), body_start)
        if match is None:
            continue
        segment_index, segment, found = match
        span = LegalIssueSourceSpan(
            page_number=segment.page_number,
            block_index=segment.block_index,
            start_offset=segment.start_offset + found.start(),
            end_offset=segment.start_offset + found.end(),
            source_text=found.group(),
            source_sha256=segment.source_sha256,
            segment_index=segment_index,
        )
        description, issue_questions = issue_copy[code]
        risks.append(MvpPotentialRisk(
            issue_code=code,
            description=_POTENTIAL_RISK.get(code, description),
            reason=f"Điều khoản chứa cụm ‘{found.group()}’; cần hỏi rõ điều kiện áp dụng trước khi ký.",
            source_spans=[span],
        ))
        explanations.append(description)
        questions.extend(issue_questions)
    explanation = " ".join(explanations)
    return risks, explanation, list(dict.fromkeys(questions))[:8]


# SemanticSourceQuote.segment_index bound: any segment of a clause (a Coverage Ledger entry lists at most 50; was 7). A literal, not an import of
# schemas.coverage.MAX_SEGMENTS, so the held-out harness's import closure is unchanged; test_coverage_multisegment_links ties the two together.
MAX_PICK_SEGMENT_INDEX = 49


def keyword_picks(clause: ContractClause, grounded: Sequence[MvpPotentialRisk]) -> list[RiskPick]:
    """Turn keyword-grounded risks into picks: the anchor phrase, typed by the topic default.

    An anchor in a segment beyond ``SemanticSourceQuote``'s index bound is skipped; the caller
    flags the shortfall so it is not silent.
    """
    picks = []
    for risk in grounded:
        span = risk.source_spans[0]
        if span.segment_index > MAX_PICK_SEGMENT_INDEX:
            continue
        segment = clause.source_segments[span.segment_index]
        quote = SemanticSourceQuote(
            segment_index=span.segment_index,
            start_offset=span.start_offset - segment.start_offset,
            end_offset=span.end_offset - segment.start_offset,
            exact_quote=span.source_text,
        )
        picks.append(RiskPick(
            risk.issue_code, TOPIC_DEFAULT_RISK_TYPE[risk.issue_code], quote, (), "keyword",
        ))
    return picks


@dataclass(frozen=True)
class SelectionValidation:
    picks: list[RiskPick]
    observations: list[MvpLegalObservation]
    rejected_items: int
    rejected_notes: int
    rejections: list[str] = field(default_factory=list)   # one reason code per rejected item


def _bind_exact(clause: ContractClause, text: str) -> SemanticSourceQuote:
    """The one place ``text`` occurs: exactly once, in one segment that carries a source hash.

    No Unicode normalisation: a quote that differs in form fails closed, because an offset
    computed on normalised text would no longer point at the stored source.
    """
    if not text or text != text.strip():
        raise ValueError("quote_has_edge_whitespace")
    found = [(index, offset)
             for index, segment in enumerate(clause.source_segments)
             for offset in _occurrences(segment.source_text, text)]
    if len(found) != 1:
        raise ValueError("quote_unmatched_or_ambiguous")
    index, offset = found[0]
    if not clause.source_segments[index].source_sha256:
        raise ValueError("quote_source_hash_missing")
    try:
        return SemanticSourceQuote(segment_index=index, start_offset=offset,
                                   end_offset=offset + len(text), exact_quote=text)
    except ValueError:      # beyond the supported segment index or quote length
        raise ValueError("quote_unmatched_or_ambiguous") from None


def _bind_in_window(clause: ContractClause, text: str,
                    window: SelectionWindow | None) -> SemanticSourceQuote:
    """``_bind_exact`` plus: the one place the quote occurs lies inside the selectable window.

    A quote in the heading, or anywhere outside the window, is refused even when it is unique and
    its segment is hashed; a quote that is not unique in the whole clause fails in ``_bind_exact``.
    """
    quote = _bind_exact(clause, text)
    if window is None:
        return quote
    start = segment_base(clause, quote.segment_index) + quote.start_offset
    end = start + len(quote.exact_quote)
    if window.start <= start and end <= window.end:
        return quote
    if end <= title_end(clause.source_text):
        raise ValueError("quote_in_heading")
    raise ValueError("quote_outside_window")


def _unit_of(clause: ContractClause, quote: SemanticSourceQuote) -> tuple[int, int]:
    start = segment_base(clause, quote.segment_index) + quote.start_offset
    return body_unit(clause.source_text, start, start + len(quote.exact_quote))


def validate_risk_selection(
    clause: ContractClause,
    candidate: RiskSelectionCandidate,
    references: Sequence[MvpLegalReference | MvpReferenceContext],
    *,
    selectable: SelectionWindow | None = None,
) -> SelectionValidation:
    """Keep every item and note that passes the hard checks; drop the others one by one.

    With ``selectable`` every quote (focus and related) must lie inside that window; without it
    the whole clause is accepted, as before.

    Passing does not mean the model chose well. It means each quote is real text at one exact
    place and nothing in the item can carry a claim of its own.
    """
    picks: list[RiskPick] = []
    seen: set[tuple[tuple[int, int], str]] = set()
    rejected_items = 0
    rejections: list[str] = []
    for entry in candidate.items:
        try:
            focus = _bind_in_window(clause, entry.focus_quote, selectable)
            related = tuple(_bind_in_window(clause, quote, selectable)
                            for quote in entry.related_quotes)
        except ValueError as exc:
            rejected_items += 1
            rejections.append(str(exc))
            continue
        focus_unit = _unit_of(clause, focus)
        related_units = [_unit_of(clause, quote) for quote in related]
        if (focus_unit in related_units or len(set(related_units)) != len(related_units)
                or (entry.risk_type == "possible_conflict" and not related)
                or (focus_unit, entry.risk_type) in seen):
            rejected_items += 1
            rejections.append("item_structure_invalid")
            continue
        seen.add((focus_unit, entry.risk_type))
        picks.append(RiskPick(entry.issue_code, entry.risk_type, focus, related, "ai"))

    observations: list[MvpLegalObservation] = []
    rejected_notes = 0
    for note in candidate.legal_notes:
        try:
            if not 0 <= note.reference_index < len(references):
                raise ValueError("reasoning_reference_index_invalid")
            reference = references[note.reference_index]
            if note.exact_quote not in reference.excerpt:
                raise ValueError("reasoning_reference_quote_invalid")
            _validate_reference_quote_scope(reference.excerpt, note.exact_quote)
        except ValueError:
            rejected_notes += 1
            continue
        observations.append(MvpLegalObservation(
            reference_index=note.reference_index, exact_quote=note.exact_quote,
            observation=LEGAL_OBSERVATION_TEXT, document_id=reference.document_id,
            source_sha256=reference.source_sha256, scope_id=reference.scope_id,
            basis=("source_checked_reference" if isinstance(reference, MvpReferenceContext)
                   else "validated_reference"),
            legal_status=reference.legal_status,
        ))
    return SelectionValidation(picks, observations, rejected_items, rejected_notes, rejections)


def legal_context_explanation(has_validated_reference: bool,
                              has_source_checked_reference: bool = False) -> tuple[str, str]:
    """Describe evidence availability without asserting the legal rule or applicability."""
    if has_validated_reference:
        return (
            "validated_reference_available",
            "Có tài liệu liên quan đã qua kiểm tra nguồn truy xuất. Chưa xác minh hiệu lực pháp lý "
            "hoặc phạm vi áp dụng; chưa có kết luận về tính hợp pháp của điều khoản.",
        )
    if has_source_checked_reference:
        return (
            "source_checked_reference_available",
            "Có tài liệu tham khảo đã kiểm tra nguồn truy xuất. Chưa xác minh hiệu lực pháp lý "
            "và phạm vi áp dụng. Chưa có kết luận về tính hợp pháp của điều khoản.",
        )
    return (
        "no_validated_reference",
        "Chưa có tài liệu pháp luật đủ điều kiện tham khảo cho điều khoản này. "
        "Nhận xét hiện chỉ dựa trên nội dung hợp đồng; chưa có kết luận pháp lý.",
    )


def validate_gemini_reasoning(
    clause: ContractClause,
    candidate: GeminiReasoningCandidate,
    grounded_risks: list[MvpPotentialRisk],
    references: list[MvpLegalReference | MvpReferenceContext],
) -> tuple[list[MvpPotentialRisk], list[MvpLegalObservation]]:
    """Bind Gemini text to exact source and already validated reference excerpts."""
    if not candidate.questions:
        raise ValueError("reasoning_incomplete")
    expected = {risk.issue_code: risk for risk in grounded_risks}
    if not candidate.risks or {risk.issue_code for risk in candidate.risks} != set(expected):
        raise ValueError("reasoning_issue_coverage")
    contract_text = clause.source_text
    contract_numbers = set(_NUMBER.findall(contract_text))
    contract_prose = [candidate.explanation, *candidate.unclear_points, *candidate.questions]
    for risk in candidate.risks:
        contract_prose.extend((risk.description, risk.reason))
    if any(not _VIETNAMESE_PROSE.search(text) for text in contract_prose):
        raise ValueError("reasoning_language_invalid")
    if any(_PRESUPPOSITION.search(text) or not set(_NUMBER.findall(text)) <= contract_numbers
           for text in contract_prose):
        raise ValueError("reasoning_unsupported_contract_claim")
    _validate_contract_risk_scope(clause, candidate)
    risks: list[MvpPotentialRisk] = []
    used_quote_spans: set[tuple[int, int, int]] = set()
    for risk in candidate.risks:
        try:
            quote, _attributes = _bind_quote(clause, risk.exact_quote)
        except ValueError:
            raise ValueError("reasoning_source_quote_invalid") from None
        segment = clause.source_segments[quote.segment_index]
        quote_key = (quote.segment_index, quote.start_offset, quote.end_offset)
        if quote_key in used_quote_spans:
            raise ValueError("reasoning_duplicate_source_quote")
        used_quote_spans.add(quote_key)
        topic = _RISK_TOPIC.get(risk.issue_code)
        if topic is None or not topic.search(risk.exact_quote):
            raise ValueError("reasoning_issue_quote_mismatch")
        span = LegalIssueSourceSpan(
            page_number=segment.page_number, block_index=segment.block_index,
            start_offset=segment.start_offset + quote.start_offset,
            end_offset=segment.start_offset + quote.end_offset,
            source_text=risk.exact_quote, source_sha256=segment.source_sha256,
            segment_index=quote.segment_index,
        )
        risks.append(MvpPotentialRisk(
            issue_code=risk.issue_code, description=risk.description,
            reason=risk.reason, source_spans=[span],
        ))
    observations: list[MvpLegalObservation] = []
    for note in candidate.legal_notes:
        if not 0 <= note.reference_index < len(references):
            raise ValueError("reasoning_reference_index_invalid")
        excerpt = references[note.reference_index].excerpt
        if note.exact_quote not in excerpt:
            raise ValueError("reasoning_reference_quote_invalid")
        _validate_reference_quote_scope(excerpt, note.exact_quote)
        if not _VIETNAMESE_PROSE.search(note.observation):
            raise ValueError("reasoning_language_invalid")
        if (_PRESUPPOSITION.search(note.observation)
                or any(_normalized(match.group()) not in _normalized(excerpt)
                       for match in _IDENTIFIER.finditer(note.observation))
                or not set(_NUMBER.findall(note.observation)) <= set(_NUMBER.findall(excerpt))):
            raise ValueError("reasoning_reference_claim_unsupported")
        _validate_reference_interpretation(note.exact_quote, note.observation)
        exception = _UNSEEN_EXCEPTION.search(note.exact_quote)
        if exception and not re.search(
            rf"(?:^|\n)\s*{re.escape(exception.group(1))}\s+"
            rf"{re.escape(exception.group(2))}[.)\s]", excerpt, re.IGNORECASE,
        ):
            observed = _normalized(note.observation)
            target = _normalized(f"{exception.group(1)} {exception.group(2)}")
            if (not ("chưa" in observed and "nội dung" in observed
                     and target in observed)
                    or _EXCEPTION_CONTENT_CLAIM.search(observed)
                    or ("nếu" in observed and "nếu" not in _normalized(note.exact_quote))):
                raise ValueError("reasoning_reference_exception_context_missing")
        reference = references[note.reference_index]
        observations.append(MvpLegalObservation(
            reference_index=note.reference_index, exact_quote=note.exact_quote,
            observation=note.observation, document_id=reference.document_id,
            source_sha256=reference.source_sha256, scope_id=reference.scope_id,
            basis=("source_checked_reference" if isinstance(reference, MvpReferenceContext)
                   else "validated_reference"), legal_status=reference.legal_status,
        ))
    return risks, observations
