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
    r"(?:\s*,?\s*tại(?:\s+địa\s+chỉ)?\s*:?\s*(?P<place>.*))?)$", re.IGNORECASE)
# Cloud-4H.1. Conservative administrative lines, each recognised by its WHOLE shape (never by a keyword inside a longer sentence):
#   "Đà Nẵng, ngày 1 tháng 5 năm 2026" -> place + date;  "Số: 12/2026/HĐTNT" or "Số: /HĐTNT" -> contract number;
#   "BÊN CHO THUÊ (Bên A):", "Họ và tên:", "Bà:" -> a party label whose value is blank or was redacted.
_PLACE_DATE = re.compile(
    r"^(?P<place>[^\W\d_][^\W\d_ ]*(?: [^\W\d_][^\W\d_ ]*){0,3}),?\s*ngày\s+\d{0,2}\s*tháng\s+\d{0,2}\s*năm\s+\d{4}$",
    re.IGNORECASE)
_CONTRACT_NUMBER = re.compile(r"^số\s*(?:hợp\s+đồng\s*)?:\s*[\w./\-…_]{0,40}$", re.IGNORECASE)
_BLANK_LABEL = re.compile(rf"^(?:(?:(?:{_LABEL})\s*)+|ông|bà)\s*:\s*[.…_\-\s]*$", re.IGNORECASE)
# The formal acceptance sentence ("Sau khi cùng bàn bạc …, hai bên đồng ý ký kết hợp đồng … với các điều khoản như sau:"): its own words
# ("đồng ý", "thống nhất") are not a right, an obligation or an amount. It must be the WHOLE line, contain no digit, name only a
# plain contract object ("thuê nhà trọ"), and once the fixed words are removed nothing in _SUBSTANTIVE may remain.
_FORMAL_ACCEPT = re.compile(
    r"^(?:sau khi\s+[^,.:;\d]{3,80},\s*)?(?:hai|các)\s+bên\s+(?:đồng ý|thống nhất)\s+ký kết\s+(?:hợp đồng|hđ)"
    r"(?P<object>[^,.:;\d]{0,60}?)\s+với\s+các\s+điều\s+khoản\s+(?:như\s+)?sau(?:\s+đây)?\s*:?$", re.IGNORECASE)
_OBJECT_WORDS = re.compile(r"(?:thue|cho|phong|tro|nha|o|can|ho|mat|bang|van|kho|xuong|xe|o to)(?: (?:thue|cho|phong|tro|nha|o|can|ho|mat|bang|van|kho|xuong|xe|o to))*")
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
        place = (header.group("place") or "").strip(" .…_-")      # blank or redacted: nothing is claimed there
        return not place or _address_like(place)
    match = _PARTY_LINE.match(line)
    return bool(match) and all(_field_ok(field) for field in match.group("value").split(","))


def _formal_acceptance(line: str) -> bool:
    match = _FORMAL_ACCEPT.match(line)
    if match is None or _ARTICLE_PREDICATE.search(line):
        return False
    obj = " ".join(_TOKEN.findall(_ascii(match.group("object") or "")))
    rest = re.sub(r"\b(?:đồng ý|thống nhất)\b", " ", line.replace(match.group("object") or "", " "), flags=re.IGNORECASE)
    return (not obj or _OBJECT_WORDS.fullmatch(obj) is not None) and _SUBSTANTIVE.search(rest) is None


def _admin_line(line: str) -> bool:
    return bool(_PLACE_DATE.match(line) or _CONTRACT_NUMBER.match(line) or _BLANK_LABEL.match(line))


def preamble_line_shapes(text: str) -> list[str]:
    """Payload-free diagnostic: how many lines each recogniser took, as ``kind:count`` codes. No text is returned.

    An unmatched line is described only by a length bucket and whether it has a digit or a colon
    (``unmatched.len40.digit.colon:1``), which is enough to see which shape the recognisers miss.
    """
    counts: dict[str, int] = {}
    for raw in unicodedata.normalize("NFC", text).splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if _formal_acceptance(line):
            kind = "formal"
        elif _ARTICLE_PREDICATE.search(line) or _SUBSTANTIVE.search(line):
            kind = "substantive"
        elif re.match(r"căn\s+cứ", line, re.IGNORECASE):
            kind = "recital"
        elif _party_line(line):
            kind = "party"
        elif _admin_line(line):
            kind = "admin"
        elif _title_line(line):
            kind = "title"
        else:
            bucket = next(limit for limit in (20, 40, 80, 120, 200, 9999) if len(line) <= limit)
            kind = f"unmatched.len{bucket}" + (".digit" if re.search(r"\d", line) else "") + (".colon" if ":" in line else "")
        counts[kind] = counts.get(kind, 0) + 1
    return [f"{kind}:{count}" for kind, count in sorted(counts.items())][:16]


def classify_preamble(text: str) -> PreambleClass:
    """Never returns ``none``: an absent preamble is decided by ``find_preamble``."""
    normalized = unicodedata.normalize("NFC", text)
    lines = [" ".join(line.split()) for line in normalized.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return "unclassified"
    # Lines that are formal by their WHOLE shape are set aside before the keyword test, so one word inside them ("đồng ý") cannot make the
    # preamble substantive; every other line still faces the full test.
    remaining = [line for line in lines if not _formal_acceptance(line)]
    rest_text = "\n".join(remaining)
    if _ARTICLE_PREDICATE.search(rest_text) or _SUBSTANTIVE.search(rest_text):
        return "substantive"
    if not remaining:
        return "unclassified"
    kinds = []
    for line in remaining:
        if re.match(r"căn\s+cứ\b", line, re.IGNORECASE):
            return "unclassified"  # legal-basis recital (owner decision U4)
        if _party_line(line) or _admin_line(line):
            kinds.append("party")
        elif _title_line(line):
            kinds.append("title")
        else:
            return "unclassified"
    if kinds.count("title") > MAX_TITLE_LINES:
        return "unclassified"
    return "party_details" if "party" in kinds else "title_only"
