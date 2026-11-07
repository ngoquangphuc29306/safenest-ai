"""Conservative source-context coverage, not a legal or general semantic proof.

Only complete statements can be verified. Matching a substring, even at token
boundaries, cannot show that negations, subjects, numbers or conditions survived.
Dependent exception sentences stay with their antecedent. Ambiguous occurrences
are never resolved by choosing the most convenient page or occurrence.
"""

import re
import unicodedata
from bisect import bisect_left, bisect_right

from app.schemas.reviews import ContractQuote

# These connect adjacent statements; they never authorize an incomplete quote.
_CONTINUATION = re.compile(
    r"^(?:trừ|ngoại trừ|ngoại lệ|tuy nhiên|nhưng|song|và|đồng thời|"
    r"quy định (?:trên|này)|điều khoản (?:trên|này)|điều (?:trên|này)|"
    r"việc (?:này|hoàn cọc|hoàn tiền)|khoản (?:cọc|hoàn trả)|"
    r"không (?:áp dụng|được áp dụng|bao gồm)|chưa áp dụng|"
    r"unless|except|however|but|and|subject to|provided that|does not apply)\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(r"^(?:nếu|chỉ khi|với điều kiện|miễn là|only if)\b", re.IGNORECASE)
_ABBREVIATIONS = {"tp", "ts", "ths", "mr", "mrs", "ms", "dr"}
# Omitted ?/! change a statement's force; comma/colon can attach conditions.
_OUTER_PUNCTUATION = frozenset(" \t.;()[]{}\"'“”‘’")
_SCALAR = re.compile(
    r"\s*[+−-]?\d+(?:[.,/]\d+)*\s+(?:đồng|VND|ngày|tháng)\s*[.;]?\s*", re.IGNORECASE
)


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _token_character(character: str) -> bool:
    return character == "_" or unicodedata.category(character)[0] in {"L", "M", "N"}


def _token_boundary(source: str, offset: int) -> bool:
    if offset in (0, len(source)):
        return True
    left, right = source[offset - 1], source[offset]
    if _token_character(left) and _token_character(right):
        return False
    joiners = ".,:/-'’"
    if (
        left in joiners
        and offset > 1
        and _token_character(source[offset - 2])
        and _token_character(right)
    ) or (
        right in joiners
        and offset + 1 < len(source)
        and _token_character(left)
        and _token_character(source[offset + 1])
    ):
        return False
    return not (left in "+-−" and right.isdecimal())


def _statement_end(source: str, index: int) -> bool:
    if source[index] not in ".;?!":
        return False
    if source[index] == ".":
        # Joined amounts/dates, abbreviated names and titles are not sentences.
        if (
            index
            and index + 1 < len(source)
            and source[index - 1].isalnum()
            and source[index + 1].isalnum()
        ):
            return False
        begin = index
        while begin > 0 and _token_character(source[begin - 1]):
            begin -= 1
        if begin < index:
            token = source[begin:index]
            if token.casefold() in _ABBREVIATIONS or (token.isupper() and len(token) == 1):
                return False
    return True


def _depends_on_previous(text: str) -> bool:
    if text.lstrip().startswith(("(", "[")):
        return True  # A parenthetical qualification cannot silently disappear.
    text = text.lstrip(" \t\"'“”()[]")
    if _CONTINUATION.match(text):
        return True
    # A standalone trailing condition cannot be separated from the preceding rule.
    # A complete "nếu ..., ..." / "nếu ... thì ..." sentence can stand on its own.
    return bool(_CONDITION.match(text) and "," not in text and " thì " not in text.casefold())


def _context_units(source: str) -> list[tuple[int, int]]:
    units = []
    start = 0
    for index in range(len(source)):
        if _statement_end(source, index):
            units.append((start, index + 1))
            start = index + 1
    if start < len(source):
        units.append((start, len(source)))
    groups: list[tuple[int, int]] = []
    for start, end in units:
        # A semicolon inside prose is not enough evidence of semantic independence.
        # Standalone scalar entries remain separate (including a later exact amount).
        semicolon_context = (
            groups
            and source[start - 1] == ";"
            and not (
                _SCALAR.fullmatch(source[groups[-1][0] : start])
                and _SCALAR.fullmatch(source[start:end])
            )
        )
        if groups and (semicolon_context or _depends_on_previous(source[start:end])):
            groups[-1] = (groups[-1][0], end)
        else:
            groups.append((start, end))
    return groups


def _page_matches(quote: str, source: str) -> tuple[bool, bool]:
    units = _context_units(source)
    ends = [end for _, end in units]
    found = False
    start = source.find(quote)
    while start != -1:
        end = start + len(quote)
        if _token_boundary(source, start) and _token_boundary(source, end):
            found = True
            first = units[bisect_right(ends, start)][0]
            last = units[bisect_left(ends, end)][1]
            outside = source[first:start] + source[end:last]
            context = source[first:last]
            if (
                any(c not in _OUTER_PUNCTUATION for c in outside)
                or "..." in context
                or "…" in context
                or any(unicodedata.category(c) in {"Cf", "Cc", "Cs"} for c in context)
            ):
                return True, False
        start = source.find(quote, start + 1)
    return found, found


def appears_verbatim(text: str | None, pages: dict[int, str] | None) -> bool:
    """Provenance only (NOT quote verification): does this phrase really occur in the trusted extraction text?

    Same normalization and word-boundary rules as ``verify_quote``; completeness of the surrounding statement is not
    required because the caller only needs to know the words are the contract's, not that they are a whole statement."""
    quote = normalized(text) if isinstance(text, str) else ""
    if not quote or not pages:
        return False
    return any(_page_matches(quote, normalized(source))[0] for source in pages.values())


def verify_quote(
    text: str | None, page: int | None, pages: dict[int, str], uncertain_pages: tuple[int, ...] = ()
) -> ContractQuote:
    quote = normalized(text) if text else ""
    verified_pages = []
    if quote:
        candidates = sorted(pages.items()) if page is None else [(page, pages.get(page, ""))]
        for number, source in candidates:
            found, complete = _page_matches(quote, normalized(source))
            if found:
                if not complete or number in uncertain_pages:
                    return ContractQuote(text=text, page=page, quote_status="uncertain")
                verified_pages.append(number)
    if verified_pages:
        return ContractQuote(text=text, page=verified_pages[0], quote_status="verified")
    return ContractQuote(text=text, page=page, quote_status="uncertain")
