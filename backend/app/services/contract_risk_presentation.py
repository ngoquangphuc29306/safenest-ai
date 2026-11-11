"""Reviewed wording for the contract risk report.

Everything a student reads is either verbatim contract text or a sentence from this module.
The catalog never names a party, never states that an event happened, and never judges
legality. The only slot is ``{focus}``, which is always a verbatim quote from the contract.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal

from app.integrations.ai.gemini_semantic_query_planner import SemanticSourceQuote
from app.schemas.contract_legal_queries import ContractClause, LegalIssueSourceSpan
from app.schemas.contract_risk_selection import RiskTopic, RiskType
from app.schemas.mvp_contract_review import MvpPotentialRisk
from app.services.contract_legal_retrieval import _ARTICLE_HEADING
from app.services.legal_query_planning import _span_refs


@dataclass(frozen=True)
class RiskTemplate:
    label: str
    clarify: str
    why: str
    questions: tuple[str, str]


RISK_CATALOG: Mapping[RiskType, RiskTemplate] = MappingProxyType({
    "condition_trigger": RiskTemplate(
        "Điều kiện áp dụng",
        "Cần làm rõ cách xác định «{focus}».",
        "Nếu điều kiện không cụ thể, hai bên có thể hiểu khác nhau về việc điều khoản có được áp dụng hay không.",
        ("Điều kiện «{focus}» được xác định dựa trên căn cứ hoặc giấy tờ nào?",
         "Điều kiện «{focus}» có cần ai xác nhận không; nếu có, ai xác nhận và bạn có được biết trước không?"),
    ),
    "discretion": RiskTemplate(
        "Quyền quyết định",
        "Cần làm rõ ai được quyết định theo «{focus}» và bên còn lại có quyền tương ứng hay không.",
        "Nếu một bên được tự quyết định mà quyền đó không bị giới hạn, bên kia có thể khó phản đối.",
        ("Việc quyết định theo «{focus}» có cần bạn đồng ý hoặc được báo trước không?",
         "Trong trường hợp ngược lại, bạn có quyền tương tự không?"),
    ),
    "responsibility_scope": RiskTemplate(
        "Phạm vi trách nhiệm",
        "Cần làm rõ phạm vi của «{focus}».",
        "Nếu phạm vi trách nhiệm không rõ, chi phí phát sinh có thể cao hơn dự kiến.",
        ("Những trường hợp nào thuộc «{focus}», và trường hợp nào không thuộc?",
         "Khi có bất đồng, hai bên dựa vào biên bản, hình ảnh hay bằng chứng nào để xác định?"),
    ),
    "amount_basis": RiskTemplate(
        "Cách tính tiền",
        "Cần làm rõ cách tính liên quan đến «{focus}».",
        "Nếu đơn giá hoặc cách đo không rõ, số tiền thực tế có thể khác với dự tính.",
        ("Khoản tiền liên quan đến «{focus}» được tính theo đơn giá và cách đo nào?",
         "Bạn có được xem số liệu hoặc hóa đơn để đối chiếu không?"),
    ),
    "deposit_terms": RiskTemplate(
        "Tiền cọc",
        "Cần làm rõ «{focus}» ảnh hưởng thế nào đến tiền cọc.",
        "Nếu điều kiện giữ, trừ hoặc hoàn cọc không rõ, việc nhận lại tiền cọc dễ phát sinh tranh chấp.",
        ("Tiền cọc có được hoàn lại không; nếu có, trong bao lâu và bằng cách nào?",
         "Khoản nào có thể bị trừ vào tiền cọc (nếu có), và cần chứng từ gì?"),
    ),
    "time_or_notice": RiskTemplate(
        "Thời hạn, thông báo",
        "Cần làm rõ cách tính mốc thời gian «{focus}».",
        "Nếu mốc thời gian hoặc cách thông báo không rõ, bạn có thể lỡ hạn mà không biết.",
        ("Thời hạn «{focus}» được tính từ thời điểm nào?",
         "Nếu cần thông báo, hình thức nào được công nhận (văn bản, tin nhắn hay hình thức khác)?"),
    ),
    "termination_exit": RiskTemplate(
        "Chấm dứt hợp đồng",
        "Cần làm rõ trường hợp chấm dứt liên quan đến «{focus}».",
        "Nếu điều kiện chấm dứt không rõ, việc trả phòng sớm hoặc bị yêu cầu trả phòng dễ gây thiệt hại.",
        ("Theo câu này, bên nào được chấm dứt hợp đồng, và có cần báo trước không?",
         "Nếu có tiền cọc hoặc tiền thuê trả trước, khi chấm dứt theo câu này chúng được xử lý thế nào?"),
    ),
    "penalty_or_compensation": RiskTemplate(
        "Phạt, bồi thường",
        "Cần làm rõ mức và căn cứ của «{focus}».",
        "Nếu mức phạt hoặc cách tính thiệt hại không rõ, khoản phải trả có thể lớn hơn dự tính.",
        ("Khoản liên quan đến «{focus}» được tính theo căn cứ nào?",
         "Có mức tối đa cho khoản này không?"),
    ),
    "entry_privacy": RiskTemplate(
        "Vào phòng, riêng tư",
        "Cần làm rõ «{focus}» liên quan thế nào đến việc vào phòng.",
        "Nếu điều kiện vào phòng không rõ, quyền sử dụng phòng riêng của bạn có thể bị ảnh hưởng.",
        ("Việc vào phòng có cần báo trước và có cần bạn có mặt không?",
         "Có trường hợp ngoại lệ nào không; nếu có, gồm những trường hợp gì?"),
    ),
    "price_change": RiskTemplate(
        "Thay đổi giá",
        "Cần làm rõ việc điều chỉnh liên quan đến «{focus}».",
        "Nếu mức và thời điểm điều chỉnh không rõ, chi phí thuê có thể tăng ngoài dự tính.",
        ("Có giới hạn mức điều chỉnh không; nếu có, là bao nhiêu?",
         "Việc điều chỉnh có được báo trước không, và trước bao lâu?"),
    ),
    "exception_reference": RiskTemplate(
        "Ngoại lệ",
        "Cần làm rõ nội dung ngoại lệ «{focus}».",
        "Ngoại lệ có thể thay đổi phạm vi của cả câu; nếu ngoại lệ dẫn chiếu tới phần khác của hợp đồng, cần đọc cùng phần được dẫn chiếu.",
        ("Ngoại lệ «{focus}» gồm những trường hợp nào?",
         "Khi ngoại lệ áp dụng, quyền và nghĩa vụ của hai bên thay đổi ra sao?"),
    ),
    "vague_term": RiskTemplate(
        "Từ ngữ chưa rõ",
        "Cần làm rõ ý nghĩa cụ thể của «{focus}».",
        "Nếu từ ngữ có thể hiểu theo nhiều cách, hai bên dễ có cách hiểu khác nhau.",
        ("«{focus}» được hiểu cụ thể là gì?",
         "Có thể ghi rõ con số, thời hạn hoặc ví dụ vào hợp đồng không?"),
    ),
    "possible_conflict": RiskTemplate(
        "Cần đối chiếu",
        "Cần đối chiếu «{focus}» với câu liên quan.",
        "Nếu hai câu quy định khác nhau về cùng một việc, cần xác định câu nào được áp dụng.",
        ("Khi hai câu này quy định khác nhau, câu nào được áp dụng?",
         "Có thể sửa để hai câu thống nhất không?"),
    ),
})

TOPIC_DEFAULT_RISK_TYPE: Mapping[RiskTopic, RiskType] = MappingProxyType({
    "deposit": "deposit_terms",
    "termination": "termination_exit",
    "repair": "responsibility_scope",
    "tenant_obligation": "responsibility_scope",
    "landlord_obligation": "responsibility_scope",
    "compensation": "penalty_or_compensation",
    "privacy": "entry_privacy",
    "electricity": "amount_basis",
    "water": "amount_basis",
    "price_change": "price_change",
})

ORIGIN_SENTENCE: Mapping[str, str] = MappingProxyType({
    "ai": "Điểm này do AI chọn từ nguyên văn; chưa được người kiểm tra.",
    "keyword": "Điểm này được chọn tự động theo từ khóa trong nguyên văn.",
})
LEGAL_OBSERVATION_TEXT = (
    "Đoạn tài liệu tham khảo liên quan; chưa xác minh hiệu lực và phạm vi áp dụng."
)
NO_RISK_EXPLANATION = (
    "Không phát hiện điểm cần chú ý theo danh mục hiện có; bạn vẫn nên đọc kỹ nguyên văn."
)
# Used instead of NO_RISK_EXPLANATION whenever screening is incomplete: absence of a finding
# must never read as "nothing to see" when the clause was not fully screened.
INCOMPLETE_SCREENING_NOTE = (
    "Điều khoản này chưa được sàng lọc đầy đủ; có thể còn điểm cần chú ý chưa được nêu."
)
INCOMPLETE_NO_RISK_EXPLANATION = (
    "Điều khoản này chưa được sàng lọc đầy đủ; chưa có kết luận về điểm cần chú ý. "
    "Bạn nên đọc kỹ nguyên văn."
)


def fill(text: str, focus: str) -> str:
    """Insert a verbatim contract quote into the single ``{focus}`` slot."""
    return text.replace("{focus}", focus)


# ---------------------------------------------------------------------------------------
# Display unit: the stretch of contract text shown around a chosen quote
# ---------------------------------------------------------------------------------------

LONG_UNIT_CHARS = 1000

_SENTENCE_END = re.compile(r"[.?!]")
_BLANK_LINE = re.compile(r"\n[ \t]*\r?\n\s*")
_LIST_NUMBER_PREFIX = re.compile(r"[ \t]*(?:Khoản\s+)?\d{1,3}", re.IGNORECASE)
# A dash/bullet line ("- Bên B ...", "* Trách nhiệm ...") is a list item like a numbered one. Without it a bulleted article was ONE display unit
# of up to 50 segments, more spans than a risk can show, so the risk was dropped (W1-T3).
_ITEM_LINE = re.compile(
    r"^[ \t]*(?=(?:(?:Điều|Khoản)\s+\d+[.:)]?|\d{1,3}[.)]|[a-zđ]\)|[-–—•*])\s)",
    re.IGNORECASE | re.MULTILINE,
)


def _ends_after_abbreviation(text: str, position: int) -> bool:
    """An upper-case token such as ``TP`` or ``Q`` before a full stop is not a sentence end."""
    index = position
    while index > 0 and text[index - 1].isalpha():
        index -= 1
    token = text[index:position]
    return bool(token) and token.isupper()


def _unit_starts(text: str) -> list[int]:
    """Offsets where a new display unit may begin.

    Conservative on purpose: a single newline, a semicolon, a full stop inside a number and a
    full stop after an upper-case abbreviation never start a unit, so a negation, condition or
    exception stays in the same unit as the words it modifies.
    """
    starts = {0}
    for match in _SENTENCE_END.finditer(text):
        position = match.start()
        before = text[position - 1] if position else ""
        after = text[position + 1] if position + 1 < len(text) else ""
        if (before.isdigit() and after.isdigit()) or _ends_after_abbreviation(text, position):
            continue
        if _LIST_NUMBER_PREFIX.fullmatch(text[text.rfind("\n", 0, position) + 1:position]):
            continue    # the full stop of a list number ("2.") belongs to the item it numbers
        cursor = position + 1
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if cursor > position + 1 and cursor < len(text) and text[cursor].isupper():
            starts.add(cursor)
    starts.update(m.end() for m in _BLANK_LINE.finditer(text) if m.end() < len(text))
    starts.update(m.end() for m in _ITEM_LINE.finditer(text))
    return sorted(starts)


def display_unit(text: str, start: int, end: int) -> tuple[int, int]:
    """Smallest conservative unit of ``text`` that contains ``[start, end)``."""
    if not 0 <= start < end <= len(text):
        raise ValueError("quote range is outside the clause text")
    starts = _unit_starts(text)
    left = starts[bisect_right(starts, start) - 1]
    index = bisect_left(starts, end)
    right = starts[index] if index < len(starts) else len(text)
    return left, max(end, len(text[:right].rstrip()))


TITLE_MAX_WORDS = 12


def title_end(text: str) -> int:
    """Offset where the article title ends, or 0 when the text has no separable title.

    By structure only: after an ``Điều N`` marker, the title is the text up to the end of that
    line or of the first sentence, whichever comes first, if it is short and a body follows it.
    A long first sentence is body, not a title.
    """
    heading = _ARTICLE_HEADING.match(text)
    if heading is None:
        return 0
    start = heading.end()
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text):
        return 0
    end = display_unit(text, start, start + 1)[1]
    newline = text.find("\n", start)
    if newline != -1:
        end = min(end, newline)
    title = text[start:end].strip()
    if not title or len(title.split()) > TITLE_MAX_WORDS or not text[end:].strip():
        return 0
    return end


@dataclass(frozen=True)
class SelectionWindow:
    """Range ``[start, end)`` of ``clause.source_text`` in which a quote may be chosen.

    The article heading is context, never evidence: it is not part of the default window.
    An empty window (``start == end``) selects nothing.
    """

    start: int
    end: int

    def __post_init__(self) -> None:
        if (not isinstance(self.start, int) or not isinstance(self.end, int)
                or self.start < 0 or self.end < self.start):
            raise ValueError("selection window must satisfy 0 <= start <= end")


def default_window(text: str) -> SelectionWindow:
    """The whole clause after its title (the whole text when no title can be separated)."""
    return SelectionWindow(title_end(text), len(text))


def clause_units(text: str) -> list[tuple[int, int]]:
    """Contiguous display units covering exactly the body ``[title_end, len(text))``.

    The heading is never a unit. A unit is never cut: boundaries are the conservative sentence
    starts of ``_unit_starts``. Empty when nothing selectable follows the title.
    """
    body = title_end(text)
    if not text[body:].strip():
        return []
    while text[body].isspace():       # the gap after the title belongs to no unit
        body += 1
    heading = _ARTICLE_HEADING.match(text)
    # "Điều 3. " is a marker, not a sentence: without a separable title it stays inside unit one.
    floor = body
    if heading and not title_end(text):
        floor = heading.end()
        while floor < len(text) and text[floor] in ".:) 	":
            floor += 1
    bounds = [body, *(start for start in _unit_starts(text) if floor < start < len(text)), len(text)]
    return list(zip(bounds, bounds[1:], strict=False))


def propose_windows(costs: Sequence[int], capacity: int) -> list[tuple[int, int]]:
    """Greedy first proposal of unit ranges ``[a, b)``; nothing is sent to a model here.

    The next window starts one unit before the end of the previous one (overlap) only when that
    window holds at least two units, so the start of every window strictly increases and the
    proposal can neither loop nor leave a unit out. A unit that alone exceeds ``capacity`` still
    forms a window; the real token count decides what happens to it.
    """
    total_units, windows, first = len(costs), [], 0
    while first < total_units:
        last, used = first, 0
        while last < total_units and (last == first or used + costs[last] <= capacity):
            used += costs[last]
            last += 1
        windows.append((first, last))
        if last >= total_units:
            break
        first = last - 1 if last - first >= 2 else last
    return windows


def split_window(first: int, last: int) -> list[tuple[int, int]]:
    """Two children of ``[first, last)``, left then right, each shorter than the parent.

    Three or more units: the children share one unit. Exactly two: they are the two single
    units, with no overlap, so the split can never repeat itself.
    """
    size = last - first
    if size < 2:
        raise ValueError("a single unit cannot be split")
    if size == 2:
        return [(first, first + 1), (first + 1, last)]
    middle = -(-(first + last) // 2)
    return [(first, middle), (middle - 1, last)]


class WindowQueue:
    """LIFO queue of unit ranges: children are processed before the next proposed window, so
    windows are visited in text order."""

    def __init__(self, proposal: Sequence[tuple[int, int]]):
        self._stack: list[tuple[int, int]] = list(reversed(proposal))

    def pop(self) -> tuple[int, int] | None:
        return self._stack.pop() if self._stack else None

    def split(self, window: tuple[int, int]) -> None:
        self._stack.extend(reversed(split_window(*window)))

    def drain(self) -> list[tuple[int, int]]:
        """Every window not yet processed, in text order; the queue is left empty."""
        rest = list(reversed(self._stack))
        self._stack.clear()
        return rest


def has_selectable_text(text: str) -> bool:
    """True when the part of the clause after the article title still holds text to screen."""
    return bool(text[title_end(text):].strip())


def body_unit(text: str, start: int, end: int) -> tuple[int, int]:
    """``display_unit`` that never reaches back into the article title for a quote in the body.

    A title line without a full stop is not a sentence boundary, so the plain unit would pull
    the title (and the page it sits on) into the display of a body quote.
    """
    left, right = display_unit(text, start, end)
    title = title_end(text)
    if title and left < title <= start:
        while left < title or (left < start and text[left].isspace()):
            left += 1
    return left, right


def segment_base(clause: ContractClause, segment_index: int) -> int:
    """Offset of a segment inside ``clause.source_text`` (segments are joined by one newline)."""
    return sum(len(segment.source_text) + 1 for segment in clause.source_segments[:segment_index])


def unit_spans(clause: ContractClause, start: int, end: int) -> list[LegalIssueSourceSpan]:
    """Exact per-segment spans (page, hash, local offsets) for a range of the clause text."""
    return _span_refs(clause, start, end)


# ---------------------------------------------------------------------------------------
# Referenced provisions ("tại Điều 8", "theo khoản 2"): lookup by syntax, never by meaning
# ---------------------------------------------------------------------------------------

INLINE_REFERENCE_MAX_CHARS = 1000
REFERENCE_SYNTAX = re.compile(
    r"\b(?:tại|theo)\s+(?P<kind>Điều|khoản|điểm)\s+(?P<id>\d{1,3}|[a-zđ])\b", re.IGNORECASE,
)
# A reference followed by a statute name cites outside law, and "khoản 2 Điều 5" names another
# article: neither may be answered with this clause's own text.
_EXTERNAL_LAW_TAIL = re.compile(
    r"\s*(?:của\s+)?(?:Bộ\s+luật|Luật|Nghị\s+định|Thông\s+tư|Quyết\s+định)\b", re.IGNORECASE,
)
_QUALIFIED_ARTICLE_TAIL = re.compile(r"\s*(?:của\s+)?Điều\s+\d+", re.IGNORECASE)
_KHOAN_STOP = re.compile(
    r"^[ \t]*(?:Khoản\s+\d+[.:)]?|\d{1,3}[.)])(?=\s)", re.IGNORECASE | re.MULTILINE,
)
_DIEM_STOP = re.compile(
    r"^[ \t]*(?:Khoản\s+\d+[.:)]?|\d{1,3}[.)]|[a-zđ]\))(?=\s)", re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class ReferenceResult:
    label: str
    status: Literal["included", "pointer_only", "not_found", "ambiguous", "same_clause"]
    clause_id: str | None
    page_number: int | None
    text: str | None
    spans: tuple[LegalIssueSourceSpan, ...]


def _article_result(label: str, number: int, clause: ContractClause,
                    clauses: Sequence[ContractClause]) -> ReferenceResult:
    found = [c for c in clauses
             if (heading := _ARTICLE_HEADING.match(c.source_text)) and int(heading["number"]) == number]
    if not found:
        return ReferenceResult(label, "not_found", None, None, None, ())
    if len(found) > 1:
        return ReferenceResult(label, "ambiguous", None, None, None, ())
    target = found[0]
    if target.clause_id == clause.clause_id:
        return ReferenceResult(label, "same_clause", clause.clause_id, None, None, ())
    page = target.source_segments[0].page_number
    if len(target.source_text) > INLINE_REFERENCE_MAX_CHARS:
        return ReferenceResult(label, "pointer_only", target.clause_id, page, None, ())
    return ReferenceResult(label, "included", target.clause_id, page, target.source_text, ())


def _item_result(label: str, kind: str, ident: str, clause: ContractClause) -> ReferenceResult:
    text = clause.source_text
    if kind == "khoản":
        marker = rf"(?:Khoản\s+{re.escape(ident)}[.:)]?|{re.escape(ident)}[.)])"
        stop = _KHOAN_STOP
    else:
        marker = rf"{re.escape(ident)}\)"
        stop = _DIEM_STOP
    found = list(re.finditer(rf"^[ \t]*(?P<item>{marker})(?=\s)", text, re.IGNORECASE | re.MULTILINE))
    if not found:
        return ReferenceResult(label, "not_found", None, None, None, ())
    if len(found) > 1:
        return ReferenceResult(label, "ambiguous", None, None, None, ())
    start = found[0].start("item")
    following = stop.search(text, start + 1)
    end = following.start() if following else len(text)
    end = start + len(text[start:end].rstrip())
    return ReferenceResult(label, "included", clause.clause_id, None, text[start:end],
                           tuple(unit_spans(clause, start, end)))


def resolve_references(clause: ContractClause, unit_start: int, unit_end: int,
                       clauses: Sequence[ContractClause]) -> list[ReferenceResult]:
    """Resolve each distinct ``tại|theo Điều/khoản/điểm`` reference inside one display unit."""
    text = clause.source_text
    results: dict[str, ReferenceResult] = {}
    for match in REFERENCE_SYNTAX.finditer(text, unit_start, unit_end):
        kind = match["kind"].casefold()
        ident = match["id"].casefold()
        label = f"{'Điều' if kind == 'điều' else kind} {ident}"
        if label in results or _EXTERNAL_LAW_TAIL.match(text, match.end()):
            continue
        if kind == "điều":
            results[label] = _article_result(label, int(ident), clause, clauses)
        elif not _QUALIFIED_ARTICLE_TAIL.match(text, match.end()):
            results[label] = _item_result(label, kind, ident, clause)
    return list(results.values())


def reference_block(result: ReferenceResult) -> str | None:
    """Fixed wording for a resolved reference; ``None`` when the reference names its own clause."""
    if result.status == "same_clause":
        return None
    if result.status == "included":
        if result.label.startswith("Điều"):
            return (f"Phần được dẫn chiếu — {result.label} "
                    f"(trang {result.page_number}; mục {result.clause_id}): “{result.text}”")
        return f"Phần được dẫn chiếu — {result.label} (cùng điều khoản): “{result.text}”"
    if result.status == "pointer_only":
        return f"Xem {result.label}, trang {result.page_number}."
    if result.status == "not_found":
        return f"Không tìm thấy {result.label} trong văn bản đã trích xuất."
    return f"{result.label} xuất hiện nhiều lần; cần đối chiếu trực tiếp."


# ---------------------------------------------------------------------------------------
# Renderer: chosen quotes -> the fields of MvpContractRiskItem, in reviewed wording only
# ---------------------------------------------------------------------------------------

MAX_RISKS = 8
MAX_UNCLEAR = 4
MAX_QUESTIONS = 8
MAX_RISK_SPANS = 8      # bound of MvpPotentialRisk.source_spans

_REFERENCE_FLAGS = {
    "included": "REFERENCED_PROVISION_INCLUDED",
    "pointer_only": "REFERENCED_PROVISION_POINTER_ONLY",
    "not_found": "REFERENCED_PROVISION_NOT_FOUND",
    "ambiguous": "REFERENCED_PROVISION_AMBIGUOUS",
}


@dataclass(frozen=True)
class RiskPick:
    """One risk chosen by the model or by keyword matching: a topic, a type and verbatim quotes."""

    issue_code: RiskTopic
    risk_type: RiskType
    focus: SemanticSourceQuote
    related: tuple[SemanticSourceQuote, ...]
    origin: Literal["ai", "keyword"]


@dataclass(frozen=True)
class RiskTrace:
    """Internal record of where a risk was detected, apart from the (wider) text displayed."""

    issue_code: RiskTopic
    risk_type: RiskType
    origin: Literal["ai", "keyword"]
    focus_start: int
    focus_end: int
    display_mode: Literal["unit", "clause_widened"]


@dataclass(frozen=True)
class DroppedRisk:
    trace: RiskTrace
    reason: Literal["risk_cap", "spans_exceeded"]


@dataclass(frozen=True)
class RenderedClause:
    potential_risks: list[MvpPotentialRisk]
    issue_explanation: str
    unclear_points: list[str]
    student_questions: list[str]
    flags: frozenset[str]
    traces: list[RiskTrace]
    dropped: list[DroppedRisk]
    screening_complete: bool


def _quote_range(clause: ContractClause, quote: SemanticSourceQuote) -> tuple[int, int]:
    """Clause offsets of a quote, after proving the quote really is the text at that place."""
    if quote.segment_index >= len(clause.source_segments):
        raise ValueError("quote segment is outside the clause")
    segment = clause.source_segments[quote.segment_index]
    if segment.source_text[quote.start_offset:quote.end_offset] != quote.exact_quote:
        raise ValueError("quote does not match the clause text")
    start = segment_base(clause, quote.segment_index) + quote.start_offset
    return start, start + len(quote.exact_quote)


def _distinct_spans(spans: Sequence[LegalIssueSourceSpan]) -> list[LegalIssueSourceSpan]:
    """Drop exact repeats (same segment and range), keeping the first occurrence and the order."""
    unique: dict[tuple[int, int, int], LegalIssueSourceSpan] = {}
    for span in spans:
        unique.setdefault((span.segment_index, span.start_offset, span.end_offset), span)
    return list(unique.values())


def render_clause(clause: ContractClause, picks: Sequence[RiskPick],
                  clauses: Sequence[ContractClause], *, screening_complete: bool) -> RenderedClause:
    """Build every student-facing field of one clause from verbatim text and the catalog."""
    text = clause.source_text
    risks: list[MvpPotentialRisk] = []
    traces: list[RiskTrace] = []
    dropped: list[DroppedRisk] = []
    focuses: list[str] = []
    flags: set[str] = set()
    seen: set[tuple[tuple[int, int], str]] = set()
    for pick in picks:
        start, end = _quote_range(clause, pick.focus)
        related = [_quote_range(clause, quote) for quote in pick.related]
        focus_unit = body_unit(text, start, end)
        if (focus_unit, pick.risk_type) in seen:
            continue
        seen.add((focus_unit, pick.risk_type))
        trace = RiskTrace(pick.issue_code, pick.risk_type, pick.origin, start, end, "unit")
        if len(risks) >= MAX_RISKS:
            dropped.append(DroppedRisk(trace, "risk_cap"))
            flags.add("RISK_CAP_TRUNCATED")
            continue

        units = list(dict.fromkeys([focus_unit, *(body_unit(text, *span) for span in related)]))
        references = {}
        for unit in units:
            for reference in resolve_references(clause, *unit, clauses):
                references.setdefault(reference.label, reference)
        needed = _distinct_spans([
            *(span for unit in units for span in unit_spans(clause, *unit)),
            *(span for reference in references.values() for span in reference.spans),
        ])
        spans, mode = needed, "unit"
        if len(needed) > MAX_RISK_SPANS:
            if len(clause.source_segments) > MAX_RISK_SPANS:
                dropped.append(DroppedRisk(trace, "spans_exceeded"))
                flags.add("RISK_SPANS_EXCEEDED")
                continue
            # Never cut a span list: show the whole clause so no qualifier or source is lost.
            spans, mode = unit_spans(clause, 0, len(text)), "clause_widened"
            flags.add("RISK_SPANS_WIDENED_TO_CLAUSE")

        template = RISK_CATALOG[pick.risk_type]
        blocks = [block for reference in references.values() if (block := reference_block(reference))]
        risks.append(MvpPotentialRisk(
            issue_code=pick.issue_code,
            description=f"{template.label}: {fill(template.clarify, pick.focus.exact_quote)}",
            reason=" ".join([template.why, *blocks, ORIGIN_SENTENCE[pick.origin]]),
            source_spans=spans,
        ))
        traces.append(replace(trace, display_mode=mode))
        focuses.append(pick.focus.exact_quote)
        flags.update(_REFERENCE_FLAGS[r.status] for r in references.values() if r.status in _REFERENCE_FLAGS)
        if any(right - left > LONG_UNIT_CHARS for left, right in units):
            flags.add("LONG_SOURCE_SENTENCE")

    templates = [RISK_CATALOG[trace.risk_type] for trace in traces]
    if risks:
        labels = "; ".join(dict.fromkeys(template.label for template in templates))
        explanation = f"Điều khoản có {len(risks)} điểm nên kiểm tra trước khi ký: {labels}."
        if not screening_complete:
            explanation = f"{explanation} {INCOMPLETE_SCREENING_NOTE}"
    else:
        explanation = NO_RISK_EXPLANATION if screening_complete else INCOMPLETE_NO_RISK_EXPLANATION
    questions = [fill(t.questions[0], f) for t, f in zip(templates, focuses, strict=True)]
    questions += [fill(t.questions[1], f) for t, f in zip(templates, focuses, strict=True)]
    return RenderedClause(
        potential_risks=risks,
        issue_explanation=explanation,
        unclear_points=[fill(t.clarify, f) for t, f in zip(templates, focuses, strict=True)][:MAX_UNCLEAR],
        student_questions=list(dict.fromkeys(questions))[:MAX_QUESTIONS],
        flags=frozenset(flags), traces=traces, dropped=dropped, screening_complete=screening_complete,
    )
