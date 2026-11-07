"""The preamble: contract text before the first article heading, which the clause splitter never turns into a clause.

Classification is by the SHAPE of the text, never a legal assessment, and it is conservative: a harmless class
(``title_only``, ``party_details``) needs positive evidence on every line; anything uncertain is ``unclassified`` and
anything that reads like a right, an obligation, an amount or a commitment is ``substantive``. Coordinates are offsets
in the page strings of ``AnalysisEvidence.pages`` (blocks joined by a newline), which is all the parent can see.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from app.schemas.coverage import PreambleClass
from app.services.contract_legal_retrieval import _ARTICLE_HEADING, _ARTICLE_PREDICATE

MAX_TITLE_LINES = 3
MAX_TITLE_LINE_CHARS = 100
MAX_PARTY_LINE_CHARS = 200
MAX_NAME_WORDS = 6

# Rights, obligations, money, durations and commitments: any of them makes the preamble substantive.
_SUBSTANTIVE = re.compile(
    r"\d[\d.,]*\s*(?:đồng|vnđ|vnd|đ|tr|triệu|nghìn|ngàn|tỷ|k|%)(?!\w)"
    r"|\d+\s*(?:tháng|năm|ngày|tuần)\b(?!\s*\d)"
    r"|\b(?:triệu|nghìn|ngàn|tỷ)\b"
    r"|\b(?:cọc|đặt cọc|tiền cọc|tiền thuê|tiền nhà|thời hạn|cam kết|thỏa thuận|thoả thuận|đồng ý|quyền|nghĩa vụ|phạt|"
    r"miễn trách nhiệm|chịu|từ bỏ|cho phép|hoàn tiền|hoàn lại|rủi ro|bồi thường)\b",
    re.IGNORECASE,
)
# A title line is made ONLY of these words (accents stripped, lower case): positive evidence, not the absence of verbs.
_TITLE_WORDS = frozenset(
    "hop dong thue cho phong tro nha o can ho mat bang mau tong so ban phu luc ky tuc xa van kho "
    "cong hoa xa hoi chu nghia viet nam doc lap tu do hanh phuc".split())
_LABEL = (r"bên\s+(?:a|b|cho\s+thuê|thuê)(?:\s*\([^()]{1,30}\))?|họ\s+(?:và\s+)?tên|cmnd|cccd|căn\s+cước(?:\s+công\s+dân)?|"
          r"hộ\s+chiếu|sinh\s+năm|ngày\s+sinh|năm\s+sinh|địa\s+chỉ|thường\s+trú|tạm\s+trú|nơi\s+ở|điện\s+thoại|"
          r"số\s+điện\s+thoại|sđt|email|đại\s+diện|chức\s+vụ|mã\s+số\s+thuế|quốc\s+tịch")
_PARTY_LINE = re.compile(rf"^(?:{_LABEL}|ông|bà)\s*:\s*(?P<value>.+)$", re.IGNORECASE)
_SUBFIELD = re.compile(rf"^(?:{_LABEL})\s*:?\s*(?P<value>.+)$", re.IGNORECASE)
_HEADER_LINE = re.compile(
    r"^(?:chúng tôi gồm(?: có)?\s*:|hôm nay,?\s+ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4}"
    r"(?:\s*,?\s*tại\s+(?P<place>.+))?)$", re.IGNORECASE)
_ADDRESS_WORDS = frozenset(
    "số đường phường quận huyện tỉnh thành phố xã thị trấn ấp thôn tổ khu phố ngõ ngách hẻm kiệt lô tầng căn hộ tp tx p q".split())
_ID_VALUE = re.compile(r"^[\d\s./\-+()]{4,40}$")
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
_LETTER = re.compile(r"[^\W\d_]")
_TOKEN = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class PreambleSlice:
    text: str
    pages: int  # pages that hold non-blank preamble text
    end_page_offset: int  # where the first article heading starts on the last page of the preamble


def first_article_heading(pages: Mapping[int, str]) -> tuple[int, int] | None:
    """(page, offset in that page's string) of the first article heading, in page order; None without headings."""
    for number in sorted(pages):
        match = _ARTICLE_HEADING.search(pages[number])
        if match is not None:
            return number, match.start()
    return None


def find_preamble(pages: Mapping[int, str]) -> PreambleSlice | None:
    """None when there is no article heading or only blank text precedes it."""
    heading = first_article_heading(pages)
    if heading is None:
        return None
    last_page, offset = heading
    parts = [(number, pages[number]) for number in sorted(pages) if number < last_page]
    parts.append((last_page, pages[last_page][:offset]))
    text = "\n".join(part for _, part in parts)
    if not text.strip():
        return None
    return PreambleSlice(text=text, pages=sum(1 for _, part in parts if part.strip()), end_page_offset=offset)



def _ascii(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word.replace("đ", "d").replace("Đ", "D"))
                   if unicodedata.category(c) != "Mn").lower()


def _title_line(line: str) -> bool:
    tokens = _TOKEN.findall(line)
    return (len(line) <= MAX_TITLE_LINE_CHARS and bool(tokens) and not re.search(r"\d", line) and ":" not in line
            and not re.search(r"[.;]", line) and all(_ascii(token) in _TITLE_WORDS for token in tokens))


def _name_like(value: str) -> bool:
    words = value.split()
    return 0 < len(words) <= MAX_NAME_WORDS and all(word[0].isupper() for word in words if _LETTER.match(word[0]))


def _address_like(value: str) -> bool:
    words = [w.strip("()") for w in value.split() if w.strip("()")]
    return bool(words) and all(w.lower() in _ADDRESS_WORDS or w[0].isupper() or any(c.isdigit() for c in w) for w in words)


def _field_ok(field: str) -> bool:
    field = field.strip()
    if not field:
        return False
    sub = _SUBFIELD.match(field)
    value = sub.group("value").strip() if sub else field
    return bool(_ID_VALUE.match(value) or _EMAIL.match(value) or _name_like(value) or _address_like(value))


def _party_line(line: str) -> bool:
    if len(line) > MAX_PARTY_LINE_CHARS:
        return False
    header = _HEADER_LINE.match(line)
    if header:
        return header.group("place") is None or _address_like(header.group("place"))
    match = _PARTY_LINE.match(line)
    return bool(match) and all(_field_ok(field) for field in match.group("value").split(","))


def classify_preamble(text: str) -> PreambleClass:
    """Never returns ``none``: an absent preamble is decided by ``find_preamble``."""
    normalized = unicodedata.normalize("NFC", text)
    lines = [" ".join(line.split()) for line in normalized.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return "unclassified"
    if _ARTICLE_PREDICATE.search(normalized) or _SUBSTANTIVE.search(normalized):
        return "substantive"
    kinds = []
    for line in lines:
        if re.match(r"căn\s+cứ\b", line, re.IGNORECASE):
            return "unclassified"  # legal-basis recital (owner decision U4)
        if _party_line(line):
            kinds.append("party")
        elif _title_line(line):
            kinds.append("title")
        else:
            return "unclassified"
    if kinds.count("title") > MAX_TITLE_LINES:
        return "unclassified"
    return "party_details" if "party" in kinds else "title_only"
