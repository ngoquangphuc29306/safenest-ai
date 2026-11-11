"""Report Bridge: AI core ``MvpContractRiskReport`` -> backend ``LLMCandidateReport``-compatible candidate.

Pure and offline: no network, no provider, no database. It adapts the backend to the AI core, never the reverse.

What it will not do (each is a decision, not an omission):
* invent a severity, an overall risk, a citation, a source URL, a document UUID or a quote -- the AI core supplies none
  of the first four, and the quote is only ever text the AI core already bound to the contract source;
* copy AI wording the backend candidate policy rejects (the attention legend/basis and the "legal status" strings
  contain phrases the policy treats as legal rulings) -- fixed, reviewed ``TEXT_*`` sentences replace them;
* truncate or reorder: content that does not fit a backend cap is excluded WHOLE and counted in the finding's
  limitations; findings above the backend cap are refused (``too_many_findings``), never cut.
Retrieved legal sources stay unverified: ``legal_references`` is never produced and ``cited_law_keywords`` is empty,
so the backend marks every finding with its own UNVERIFIED_BASIS limitation.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import ValidationError

from app.integrations.ai.adapter import AnalysisEvidence, PipelineOutput
from app.schemas.mvp_contract_review import MvpContractRiskItem, MvpContractRiskReport
from app.schemas.reviews import (
    FindingCategoryEnum,
    FindingSeverityEnum,
    InputQualityEnum,
    LLMCandidateFinding,
    LLMCandidateReport,
    OverallRiskLevelEnum,
)
from app.services.review_policy import CandidatePolicyViolation, validate_candidate_policy
from app.services.review_quotes import normalized


# --- limits come from the backend schema, not from guesses ---------------------------------------------------
def _max(model, field: str) -> int:
    metadata = model.model_fields[field].metadata
    return next(m.max_length for m in metadata if getattr(m, "max_length", None) is not None)


MAX_FINDINGS = _max(LLMCandidateReport, "findings")
MAX_TITLE = _max(LLMCandidateFinding, "title")
MAX_EXPLANATION = _max(LLMCandidateFinding, "explanation")
MAX_LIST_ITEMS = _max(LLMCandidateFinding, "recommended_questions")
MAX_QUOTE = 1000  # QuoteText = Annotated[str, Field(max_length=1000)]
MAX_LIST_TEXT = 300  # QuestionOrAction = Annotated[str, Field(max_length=300)]
_FLAG = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")

# --- bridge-authored wording; every sentence is checked against the backend policy by the tests ------------
TEXT_ATTENTION_CLARIFY = "Mức lưu ý của AI: nên hỏi rõ nội dung này trước khi ký."
TEXT_ATTENTION_REVIEW = "Mức lưu ý của AI: nên nhờ người có chuyên môn xem xét điều khoản này."
# Retrieval failures the AI core records as flags (budget refusal, timeout, lost broker, invalid response, open
# circuit). An absent legal context from a SUCCESSFUL empty search is not in this set: it is a finding of absence.
RETRIEVAL_FAILURE_FLAGS = frozenset({
    "RETRIEVAL_SERVICE_UNAVAILABLE", "RETRIEVAL_DATA_INVALID", "RETRIEVAL_CIRCUIT_OPEN",
})
TEXT_RETRIEVAL_INCOMPLETE = ("{count} điều khoản chưa được đối chiếu đầy đủ với tài liệu pháp luật do lỗi hoặc hết "
                             "ngân sách tra cứu; phần này cần được xem xét lại.")
TEXT_CONTEXT_NONE = "Không có tài liệu pháp luật tham khảo nào được đưa vào báo cáo; nhận xét chỉ dựa trên nội dung hợp đồng."
TEXT_REFERENCES_OMITTED = ("AI đã tìm thấy {count} đoạn tài liệu pháp luật tham khảo chưa xác minh; các đoạn này "
                           "không được đưa vào báo cáo.")
TEXT_OBSERVATIONS_OMITTED = ("AI đã soạn {count} nhận xét dựa trên tài liệu tham khảo chưa xác minh; các nhận xét này "
                             "không được đưa vào báo cáo.")
TEXT_INCOMPLETE_ITEM = "Điều khoản này chưa được sàng lọc đầy đủ; có thể còn điểm cần chú ý chưa được nêu."
TEXT_PARTIAL_QUOTE = "Trích dẫn chỉ là một phần của điều khoản; xem nguyên văn điều khoản trong hợp đồng."
TEXT_NO_QUOTE = "Không có đoạn trích đủ ngắn để hiển thị cho điều khoản này; xem nguyên văn trong hợp đồng."
TEXT_QUESTIONS_NOT_SHOWN = "{count} câu hỏi gợi ý khác không được hiển thị do giới hạn của báo cáo."
TEXT_ACTIONS_NOT_SHOWN = "{count} mục cần làm rõ khác không được hiển thị do giới hạn của báo cáo."
TEXT_RISK_DETAILS_SHORTENED = "{count} điểm chưa hiển thị đầy đủ lý do trong phần giải thích do giới hạn độ dài."
TEXT_RISK_NOT_SHOWN = ("{count} điểm nên kiểm tra chưa hiển thị trong phần giải thích do giới hạn độ dài; "
                       "xem nguyên văn điều khoản.")
TEXT_POLICY_EXCLUDED = ("{count} nội dung gợi ý bị loại khỏi báo cáo vì chứa cụm từ trích từ hợp đồng mà báo cáo "
                        "không được trình bày như nhận định; xem nguyên văn điều khoản.")
TEXT_CONTENT_DEGRADED = ("Một số nội dung giải thích do AI soạn không được đưa vào báo cáo; báo cáo cần được người "
                         "xem xét kỹ.")
TEXT_FLAGS = "Cờ kiểm tra của AI: {flags}."
TEXT_TITLE_PREFIX = "Điều khoản cần làm rõ"
TEXT_TITLE_MORE = " và {count} mục khác"
TEXT_ATTENTION_NOTE = "Mức lưu ý chỉ cho biết nội dung nên được hỏi lại trước khi ký."
TEXT_SOURCES_UNVERIFIED = ("Báo cáo này không trích dẫn văn bản pháp luật; mọi tài liệu pháp luật do AI tìm được "
                           "đều chưa xác minh.")
TEXT_NO_OVERALL_RISK = "Báo cáo này không đánh giá mức rủi ro tổng thể của hợp đồng."
TEXT_ITEMS_WITHOUT_RISK = ("{count} điều khoản không nêu được điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc "
                           "kỹ nguyên văn.")
TEXT_ITEMS_INCOMPLETE = "{count} điều khoản chưa được sàng lọc đầy đủ; chưa có kết luận về các điều khoản này."
TEXT_STATUS = {
    "ready_for_human_review": "Kết quả sàng lọc của AI sẵn sàng để người xem xét.",
    "needs_review": "Kết quả sàng lọc của AI cần được người xem xét.",
    "insufficient_information": "AI không đủ thông tin để sàng lọc hợp đồng này.",
}
TEXT_ADVICE = "Đây chỉ là gợi ý để hỏi lại trước khi ký và không thay thế ý kiến của người có chuyên môn."
TEXT_NO_ITEMS = "AI không ghi nhận điều khoản nào để sàng lọc."

# --- explicit mapping tables (review these, they are the contract) -------------------------------------------
# The AI core grades nothing: its attention level is "what to ask first", explicitly not a legality score.
# INFORMATIONAL is the backend value that asserts no grade. Any graded mapping is an owner decision.
DEFAULT_SEVERITY_BY_ATTENTION: Mapping[str, FindingSeverityEnum] = {
    "clarify_before_signing": FindingSeverityEnum.INFORMATIONAL,
    "human_review_needed": FindingSeverityEnum.INFORMATIONAL,
}
TEXT_ATTENTION = {"clarify_before_signing": TEXT_ATTENTION_CLARIFY, "human_review_needed": TEXT_ATTENTION_REVIEW}
# Keys are exactly the AI core's RiskTopic values (contract_risk_selection.RiskTopic).
CATEGORY_BY_ISSUE_CODE: Mapping[str, FindingCategoryEnum] = {
    "deposit": FindingCategoryEnum.DEPOSIT,
    "termination": FindingCategoryEnum.TERMINATION,
    "repair": FindingCategoryEnum.REPAIR_AND_DAMAGES,
    "compensation": FindingCategoryEnum.REPAIR_AND_DAMAGES,
    "privacy": FindingCategoryEnum.OTHER,
    "electricity": FindingCategoryEnum.RENT_AND_FEES,
    "water": FindingCategoryEnum.RENT_AND_FEES,
    "tenant_obligation": FindingCategoryEnum.PARTY_OBLIGATIONS,
    "landlord_obligation": FindingCategoryEnum.PARTY_OBLIGATIONS,
    "price_change": FindingCategoryEnum.RENT_AND_FEES,
}


class ReportBridgeError(Exception):
    """Safe classification only: the message is the code; no contract text, provider output or secret is attached."""

    CODES = ("malformed_input", "missing_required", "invalid_enum", "unsupported_mapping", "invalid_quote",
             "too_many_findings", "candidate_schema", "identity_mismatch")

    def __init__(self, code: str, clause_id: str | None = None):
        super().__init__(code)
        self.code = code
        self.clause_id = clause_id


@dataclass(frozen=True)
class BridgeOmissions:
    """Everything the bridge left out of the report, by count, so nothing disappears silently."""

    items_without_risk: int = 0
    items_incomplete: int = 0
    reference_passages: int = 0
    legal_observations: int = 0
    questions_not_shown: int = 0
    actions_not_shown: int = 0
    risk_details_shortened: int = 0
    risks_not_shown: int = 0
    partial_quotes: int = 0
    no_quote: int = 0
    policy_excluded: int = 0
    essential_content_lost: int = 0  # risk statements dropped by the policy: the report is then marked degraded


@dataclass(frozen=True)
class BridgeResult:
    candidate: dict
    evidence: AnalysisEvidence
    finding_clause_ids: tuple[str, ...]
    omitted: BridgeOmissions
    quality_downgraded: bool = False  # True: input_quality was lowered to DEGRADED because essential prose was lost
    # Clauses whose own risk statement could not be shown (policy or length), in item order (Coverage Ledger reason).
    presentation_excluded_clause_ids: tuple[str, ...] = ()

    def to_pipeline_output(self) -> PipelineOutput:
        return PipelineOutput(self.candidate, self.evidence)


# --- helpers ---------------------------------------------------------------------------------------------------
def _in_page(text: str, page: int, pages: Mapping[int, str]) -> bool:
    return page in pages and normalized(text) in normalized(pages[page])


def _admissible(text: str, pages: Mapping[int, str] | None = None) -> bool:
    """Would the backend's own candidate policy accept this authored text? Asked of the real validator, with the same
    trusted pages the backend will pass, so a contract phrase is judged exactly as it will be judged later."""
    try:
        validate_candidate_policy(LLMCandidateReport(
            document_summary="Tóm tắt kiểm tra chính sách.", findings=[],
            overall_summary="Tổng quan kiểm tra chính sách cho văn bản.", overall_limitations=[text]),
            source_pages=pages)
    except CandidatePolicyViolation:
        return False
    return True


def _fit(values: Sequence[str], pages: Mapping[int, str] | None) -> tuple[list[str], int, int]:
    """Whole values only, in order, within the backend caps. Returns (kept, left out by cap or length, excluded
    because the backend policy would reject the text -- typically a phrase quoted from the contract)."""
    kept, left_out, excluded = [], 0, 0
    for value in values:
        if len(value) > MAX_LIST_TEXT or len(kept) >= MAX_LIST_ITEMS:
            left_out += 1
        elif not _admissible(value, pages):
            excluded += 1
        else:
            kept.append(value)
    return kept, left_out, excluded


# Plain labels for retrieval failures. Their raw codes contain policy outcome words (e.g. "INVALID"), which the
# candidate policy reads as a legal ruling and rejects, turning a retrieval fault into a failed review.
RETRIEVAL_FAILURE_LABELS = {
    "RETRIEVAL_SERVICE_UNAVAILABLE": "tra cứu tạm thời không khả dụng",
    "RETRIEVAL_DATA_INVALID": "dữ liệu tra cứu không đúng định dạng",
    "RETRIEVAL_CIRCUIT_OPEN": "tạm dừng tra cứu sau nhiều lỗi liên tiếp",
}


def _flags(values: Sequence[str], clause_id: str | None) -> str | None:
    unique = sorted(set(values))
    if not all(isinstance(flag, str) and _FLAG.fullmatch(flag) for flag in unique):
        raise ReportBridgeError("malformed_input", clause_id) from None  # a flag could carry free text
    rendered = [RETRIEVAL_FAILURE_LABELS.get(flag, flag) for flag in unique]
    return TEXT_FLAGS.format(flags=", ".join(rendered)) if unique else None


def _category(item: MvpContractRiskItem) -> FindingCategoryEnum:
    categories = []
    for risk in item.potential_risks:
        if risk.issue_code not in CATEGORY_BY_ISSUE_CODE:
            raise ReportBridgeError("unsupported_mapping", item.clause_id) from None
        categories.append(CATEGORY_BY_ISSUE_CODE[risk.issue_code])
    return categories[0] if len(set(categories)) == 1 else FindingCategoryEnum.OTHER


def _title(item: MvpContractRiskItem) -> str:
    labels = []
    for risk in item.potential_risks:
        label = risk.description.split(":", 1)[0].strip() if ":" in risk.description else ""
        if 0 < len(label) <= 60 and label not in labels:
            labels.append(label)
    title = TEXT_TITLE_PREFIX
    if labels:
        title += ": " + "; ".join(labels[:3])
        if len(labels) > 3:
            title += TEXT_TITLE_MORE.format(count=len(labels) - 3)
    return title


def _quote(item: MvpContractRiskItem, pages: Mapping[int, str]) -> tuple[str | None, int | None, str | None]:
    """The clause itself when it is ONE short source segment; otherwise the first source span the AI core already
    bound to the contract. The text is never edited, joined or cut.

    A clause made of several OCR blocks (one per bullet, or an article continued on the next page) is joined text that
    the parent's Coverage Ledger check cannot accept as one quote: a finding quote must lie inside ONE source segment
    (coverage_validation._check_links). Using the whole joined clause here made every such clause with a finding fail
    as ``finding_link`` (W1-T3); the bound span is a verbatim quote of one segment and is labelled as a partial quote."""
    if len(item.source_segments) == 1 and len(item.source_text) <= MAX_QUOTE:
        page = item.source_segments[0].page_number
        if _in_page(item.source_text, page, pages):
            return item.source_text, page, None
    for risk in item.potential_risks:
        for span in risk.source_spans:
            if len(span.source_text) <= MAX_QUOTE:
                if not _in_page(span.source_text, span.page_number, pages):
                    raise ReportBridgeError("invalid_quote", item.clause_id) from None
                return span.source_text, span.page_number, TEXT_PARTIAL_QUOTE
    return None, None, TEXT_NO_QUOTE


def _explanation(item: MvpContractRiskItem, pages: Mapping[int, str] | None) -> tuple[str, int, int, int, int]:
    """AI wording only, in AI order, greedily within the cap: description+reason, else description, else omitted.
    Text the backend policy would still reject (after its provenance check) is left out whole, never edited.
    Returns (text, shortened by length, not shown by length, descriptions excluded, reasons excluded). A description
    is the risk statement itself, so losing one is ESSENTIAL; losing only a reason is secondary."""
    if len(item.issue_explanation) > MAX_EXPLANATION or not _admissible(item.issue_explanation, pages):
        raise ReportBridgeError("unsupported_mapping", item.clause_id) from None
    parts, shortened, not_shown, descriptions_excluded, reasons_excluded = [item.issue_explanation], 0, 0, 0, 0
    for risk in item.potential_risks:
        full, short = f"{risk.description} {risk.reason}", risk.description
        if not _admissible(short, pages):
            descriptions_excluded += 1
            continue
        full_ok = _admissible(full, pages)
        if full_ok and len(" ".join([*parts, full])) <= MAX_EXPLANATION:
            parts.append(full)
            continue
        reasons_excluded += 0 if full_ok else 1
        if len(" ".join([*parts, short])) <= MAX_EXPLANATION:
            parts.append(short)
            shortened += 1 if full_ok else 0
        else:
            not_shown += 1
    return " ".join(parts), shortened, not_shown, descriptions_excluded, reasons_excluded


def _finding(item, severity_by_attention, pages) -> tuple[dict, dict]:
    quote_text, quote_page, quote_note = _quote(item, pages)
    explanation, shortened, not_shown, descriptions_excluded, reasons_excluded = _explanation(item, pages)
    questions, questions_left, questions_excluded = _fit(item.student_questions, pages)
    actions, actions_left, actions_excluded = _fit(item.unclear_points, pages)
    excluded = descriptions_excluded + reasons_excluded + questions_excluded + actions_excluded
    references = len(item.legal_references) + len(item.reference_contexts)
    limitations = [TEXT_ATTENTION[item.attention_level]]
    limitations.append(TEXT_REFERENCES_OMITTED.format(count=references) if references else TEXT_CONTEXT_NONE)
    if item.legal_observations:
        limitations.append(TEXT_OBSERVATIONS_OMITTED.format(count=len(item.legal_observations)))
    if item.screening_status == "incomplete":
        limitations.append(TEXT_INCOMPLETE_ITEM)
    if quote_note:
        limitations.append(quote_note)
    if questions_left:
        limitations.append(TEXT_QUESTIONS_NOT_SHOWN.format(count=questions_left))
    if actions_left:
        limitations.append(TEXT_ACTIONS_NOT_SHOWN.format(count=actions_left))
    if shortened:
        limitations.append(TEXT_RISK_DETAILS_SHORTENED.format(count=shortened))
    if not_shown:
        limitations.append(TEXT_RISK_NOT_SHOWN.format(count=not_shown))
    if excluded:
        limitations.append(TEXT_POLICY_EXCLUDED.format(count=excluded))
    flags = _flags(item.review_flags, item.clause_id)
    if flags:
        limitations.append(flags)
    finding = {
        "category": _category(item), "severity": severity_by_attention[item.attention_level],
        "title": _title(item), "quote_candidate_text": quote_text, "quote_candidate_page": quote_page,
        "explanation": explanation, "cited_law_keywords": [],  # no resolver in the MVP runtime: no search hints
        "recommended_questions": questions, "recommended_actions": actions, "limitations": limitations,
    }
    counts = {"reference_passages": references, "legal_observations": len(item.legal_observations),
              "questions_not_shown": questions_left, "actions_not_shown": actions_left,
              "risk_details_shortened": shortened, "risks_not_shown": not_shown,
              "partial_quotes": int(quote_note == TEXT_PARTIAL_QUOTE), "no_quote": int(quote_note == TEXT_NO_QUOTE),
              "policy_excluded": excluded, "essential_content_lost": descriptions_excluded}
    return finding, counts


def build_candidate(*, document_summary: str, findings: list[dict], overall_summary: str,
                    overall_limitations: list[str]) -> dict:
    """Final assembly. Over the backend cap is refused outright; the backend revalidates this anyway."""
    if len(findings) > MAX_FINDINGS:
        raise ReportBridgeError("too_many_findings")
    try:
        candidate = LLMCandidateReport.model_validate({
            "document_summary": document_summary, "findings": findings, "overall_summary": overall_summary,
            "overall_limitations": overall_limitations})
    except ValidationError:
        raise ReportBridgeError("candidate_schema") from None
    return candidate.model_dump(mode="json")


def _severity_map(mapping) -> dict[str, FindingSeverityEnum]:
    if mapping is None:
        return dict(DEFAULT_SEVERITY_BY_ATTENTION)
    if not isinstance(mapping, Mapping) or set(mapping) != set(DEFAULT_SEVERITY_BY_ATTENTION):
        raise ReportBridgeError("invalid_enum") from None
    try:
        return {key: FindingSeverityEnum(value) for key, value in mapping.items()}
    except ValueError:
        raise ReportBridgeError("invalid_enum") from None


def _validated_report(report) -> MvpContractRiskReport:
    if not isinstance(report, MvpContractRiskReport):
        raise ReportBridgeError("malformed_input") from None
    try:  # revalidate: a model built around its validators (model_construct) must not slip through
        return MvpContractRiskReport.model_validate(report.model_dump())
    except ValidationError:
        raise ReportBridgeError("malformed_input") from None


def _evidence_pages(pages) -> dict[int, str]:
    if pages is None:
        raise ReportBridgeError("missing_required") from None
    if not isinstance(pages, Mapping) or not all(
        type(number) is int and number >= 1 and isinstance(text, str) for number, text in pages.items()
    ):
        raise ReportBridgeError("malformed_input") from None
    return dict(pages)


def _quality(value) -> InputQualityEnum:
    if value is None:
        raise ReportBridgeError("missing_required") from None
    try:
        return InputQualityEnum(value)
    except ValueError:
        raise ReportBridgeError("invalid_enum") from None


def bridge_risk_report(
    report: MvpContractRiskReport, *, contract_id: UUID, pages: Mapping[int, str], input_quality: InputQualityEnum,
    uncertain_pages: Sequence[int] = (), severity_by_attention: Mapping[str, FindingSeverityEnum] | None = None,
) -> BridgeResult:
    """``contract_id``, ``pages`` and ``input_quality`` are the caller's TRUSTED context/extraction evidence; the
    bridge only verifies the AI report against them (a report about another contract is refused, never re-labelled).
    One finding per clause that has at least one potential risk, in the AI core's order."""
    severity = _severity_map(severity_by_attention)
    quality = _quality(input_quality)
    page_text = _evidence_pages(pages)
    try:
        uncertain = tuple(sorted(set(uncertain_pages)))
    except TypeError:
        raise ReportBridgeError("malformed_input") from None
    if not all(type(n) is int and n in page_text for n in uncertain):
        raise ReportBridgeError("malformed_input") from None
    checked = _validated_report(report)
    if not isinstance(contract_id, UUID):
        raise ReportBridgeError("missing_required") from None
    if checked.contract_id != contract_id:
        raise ReportBridgeError("identity_mismatch") from None

    findings, clause_ids, presentation_excluded = [], [], []
    totals = dict.fromkeys(("reference_passages", "legal_observations", "questions_not_shown", "actions_not_shown",
                            "risk_details_shortened", "risks_not_shown", "partial_quotes", "no_quote",
                            "policy_excluded", "essential_content_lost"), 0)
    for item in checked.items:
        if not item.potential_risks:
            continue
        finding, counts = _finding(item, severity, page_text)
        findings.append(finding)
        clause_ids.append(item.clause_id)
        if counts["essential_content_lost"] or counts["risks_not_shown"]:
            presentation_excluded.append(item.clause_id)
        for key, value in counts.items():
            totals[key] += value

    items = checked.items
    without_risk = sum(1 for item in items if not item.potential_risks)
    incomplete = sum(1 for item in items if item.screening_status == "incomplete")
    retrieval_failed = sum(1 for item in items if RETRIEVAL_FAILURE_FLAGS.intersection(item.review_flags))
    coverage = checked.screening_coverage
    total_clauses = coverage.total_clauses if coverage is not None else len(items)
    document_summary = (
        f"AI đã sàng lọc {total_clauses} điều khoản của hợp đồng; {len(findings)} điều khoản có điểm nên kiểm tra "
        "trước khi ký." if items else TEXT_NO_ITEMS)
    overall_summary = " ".join(
        [TEXT_STATUS[checked.status]]
        + ([f"{len(findings)} trong {total_clauses} điều khoản có điểm nên kiểm tra trước khi ký."] if items else [])
        + [TEXT_ADVICE])
    limitations = [TEXT_ATTENTION_NOTE, TEXT_SOURCES_UNVERIFIED, TEXT_NO_OVERALL_RISK]
    if without_risk:
        limitations.append(TEXT_ITEMS_WITHOUT_RISK.format(count=without_risk))
    if incomplete:
        limitations.append(TEXT_ITEMS_INCOMPLETE.format(count=incomplete))
    if retrieval_failed:
        limitations.append(TEXT_RETRIEVAL_INCOMPLETE.format(count=retrieval_failed))
    report_flags = _flags(checked.review_flags, None)
    if report_flags:
        limitations.append(report_flags)
    # The public status has no "partial" value. Losing the risk statement itself must not read as a clean, complete
    # report, so the only conservative signal the contract offers is used: DEGRADED => needs_attention. Never upgrades.
    # An item whose screening never completed may hide a risk, so it counts as a loss of content too.
    downgraded = (totals["essential_content_lost"] > 0 or incomplete > 0 or retrieval_failed > 0) and (
        quality == InputQualityEnum.ACCEPTABLE)
    if downgraded:
        limitations.append(TEXT_CONTENT_DEGRADED)
    if downgraded:
        quality = InputQualityEnum.DEGRADED

    candidate = build_candidate(document_summary=document_summary, findings=findings,
                                overall_summary=overall_summary, overall_limitations=limitations)
    evidence = AnalysisEvidence(
        input_quality=quality, pages=page_text, evidence_sufficient=False,  # no overall risk is ever assessed here
        assessed_risk=OverallRiskLevelEnum.UNDETERMINED, uncertain_pages=uncertain)
    return BridgeResult(candidate, evidence, tuple(clause_ids),
                        BridgeOmissions(items_without_risk=without_risk, items_incomplete=incomplete, **totals),
                        quality_downgraded=downgraded,
                        presentation_excluded_clause_ids=tuple(presentation_excluded))
