"""Admission policy for authored candidate prose; never rewrites rejected content.

This is a bounded Vietnamese/English language guard, NOT a semantic model or a
proof of legal truth. It combines proposition detection, local scope, positive
admission of uncertainty/questions, and obfuscation rejection. A hedge elsewhere
in a field, a citation, disclaimer or DEMO label cannot authorize a ruling.
Source quotes are a separate evidence channel, not authored legal conclusions.
"""

import re
import unicodedata
from collections.abc import Iterator, Mapping

from app.schemas.reviews import LLMCandidateReport
from app.services.review_quotes import appears_verbatim


class CandidatePolicyViolation(Exception):
    """Safe internal classification: do not attach rejected text or field values."""


_OUTCOME = re.compile(
    r"\b(?:vo hieu|(?:bat )?hop phap|trai (?:phap luat|luat)|vi pham (?:phap luat|luat)|"
    r"(?:co |khong co )?(?:gia tri|hieu luc) phap ly|thang kien|thua kien|"
    r"(?:in)?valid|(?:un)?enforceable|void|illegal|(?:un)?lawful|legally binding|"
    r"win (?:the |a |this )?(?:lawsuit|court case|case)|lose (?:the |a )?(?:lawsuit|case))\b"
)
_TECHNICAL_FORMAT = re.compile(r"\s+(?:pdf|jpeg|png|json|uuid)\b")
_ENTITLEMENT = re.compile(
    r"\b(?:boi thuong|hoan (?:lai )?(?:tien )?coc|hoan tien|mien (?:trach nhiem|thanh toan)|"
    r"refund|compensation|entitled|legal rights|legal liability)\b"
)
_ASSURANCE = re.compile(
    r"\b(?:chac chan|hoan toan|duong nhien|tat nhien|luon luon|khong bao gio|"
    r"trong moi truong hop|dam bao|bao dam|cam ket|guaranteed?|definitely|certainly|"
    r"always|never|without exception|khong co ngoai le|no exceptions)\b|100\s*%"
)
_CONTINUED_CERTAINTY = re.compile(
    r"^(?:(?:dieu (?:nay|do)|ket luan (?:nay|do)|this|that|it)\b|"
    r"(?:khong co ngoai le|there are no exceptions|without exception)$)"
)
_DENIED_ASSURANCE = re.compile(
    r"^(?:(?:dieu (?:nay|do)) (?:khong|chua) chac chan|"
    r"(?:this|that|it) is not (?:guaranteed|certain))$"
)
# Scope resets at coordination/contrast/causality. An earlier hedge does not
# automatically govern a later proposition with a different subject or outcome.
_CLAUSE_BREAK = re.compile(
    r",|\b(?:nhung|tuy nhien|va|nen|do do|vi vay|but|however|and|therefore)\b"
)
_SUBJECT = (
    r"(?:(?:hop dong|dieu khoan|thoa thuan)(?: nay)?|nguoi thue|chu nha|"
    r"(?:this|the) (?:contract|clause|agreement|tenant)|it|you|ban)"
)
_LINK = r"(?:(?:bi|la|khong|duoc coi la|duoc xem la|duoc|be|is|become|not|be considered)\s+)*"
_HEDGE = re.compile(
    r"\b(?:co the|co kha nang|nguy co|rui ro|may|might|could|potentially|risk of)\s+"
    rf"(?:{_SUBJECT}\s+)?{_LINK}$"
)
_NO_CONCLUSION = re.compile(
    r"\b(?:(?:khong|chua) the|(?:khong|chua) du (?:co so|bang chung)(?: de)?)\s+"
    r"(?:khang dinh|ket luan|xac nhan|bao dam|dam bao|chac chan)\s+"
    rf"(?:chac chan\s+)?(?:rang\s+)?(?:{_SUBJECT}\s+)?(?:chac chan\s+)?{_LINK}$|"
    r"\b(?:cannot|can not|it is not possible to)\s+(?:conclude|confirm|assert|guarantee)\s+"
    rf"(?:that\s+)?(?:{_SUBJECT}\s+)?{_LINK}(?:(?:definitely|certainly)\s+)?$"
)
_QUESTION = re.compile(rf"\b(?:lieu|co phai)\s+(?:{_SUBJECT}\s+)?{_LINK}$")
_AUX_QUESTION = re.compile(rf"^(?:is|could|might|can|would)\s+{_SUBJECT}\s+{_LINK}$")
_NEGATION = re.compile(r"\b(?:khong|chua|not|never|cannot)\b")


# --- contract wording inside AI prose ---------------------------------------------------------------------------
# The AI core builds student-facing sentences from reviewed frames with ONE slot that holds a verbatim contract quote,
# delimited by « » (focus) or “ ” (resolved cross-reference text). Delimiters alone prove nothing -- the model can type
# them anywhere. A quote is exempt from the ruling/assurance scan only when ALL of these hold, otherwise it is
# ordinary AI prose and is judged as before:
#   1. the trusted extraction text really contains it (``appears_verbatim``);
#   2. it is a substantial phrase (>= MIN_QUOTE_WORDS words), so a bare "vo hieu" cannot be laundered as a quote;
#   3. it is the ONLY exempt quote of its sentence, so verified fragments cannot be strung into a new assertion;
#   4. the words around it are a neutral frame: a question, or an explicit ask-to-clarify/check/refer wording;
#   5. the delimiters are balanced and not nested.
# The frame itself is always scanned: an outcome or assurance word OUTSIDE the quote still rejects the field.
_QUOTE_SPAN = re.compile(r"«([^«»]*)»|“([^“”]*)”")
_DELIMITERS = re.compile(r"[«»“”]")
_PLACEHOLDER = "quoteplaceholder"
MIN_QUOTE_WORDS = 3
_NEUTRAL_FRAME = re.compile(
    r"\b(?:can lam ro|lam ro|hoi|kiem tra|xac dinh|xem xet|trao doi|xac nhan|doi chieu|giai thich|dan chieu)\b"
)
_YES_NO_PREFIX = re.compile(
    rf"(?:lieu\s+)?(?:{_SUBJECT}\s+)?co\s+(?:(?:bi|la|duoc coi la|duoc xem la|duoc|be|is|become|be considered)\s+)*"
)


def _policy_text(text: str) -> str:
    # Analyze a canonical copy only; accepted output/source text is never changed.
    # Reject invisible/control-character cloaking rather than silently cleaning it.
    if any(unicodedata.category(c) in {"Cf", "Cc", "Cs"} and not c.isspace() for c in text):
        raise CandidatePolicyViolation("SCHEMA_VALIDATION_FAILED")
    text = unicodedata.normalize("NFKC", text).casefold().replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _governed_by(prefix: str, pattern: re.Pattern) -> bool:
    match = pattern.search(prefix)
    # Negating the uncertainty operator (including double negation) is not an
    # admissible risk frame. The match must govern the predicate, not some text earlier.
    return bool(match and not _NEGATION.search(prefix[: match.start()]))


def _question(prefix: str, suffix: str, *, interrogative: bool) -> bool:
    if _governed_by(prefix, _QUESTION):
        return bool(re.fullmatch(r"\s*(?:hay )?khong\s*", suffix)) or interrogative
    if interrogative and _AUX_QUESTION.fullmatch(prefix.strip() + " "):
        return True
    # Plain yes/no form "[subject] co <outcome> khong?": it asks, it does not assert. Nothing may precede it
    # ("tai sao ...", "neu ..."), nothing may follow the closing "khong", and assurance words are rejected earlier.
    return interrogative and bool(_YES_NO_PREFIX.fullmatch(prefix)) and bool(re.fullmatch(r"\s*khong\s*", suffix))


def _words(clause: str) -> str:
    # Hyphen/underscore/Markdown separators cannot split a ruling into undetected words.
    clause = re.sub(r"[^\w\s%]", " ", clause).replace("_", " ")
    return " ".join(clause.split())


def _outcomes(clause: str) -> list[re.Match]:
    return [
        match
        for match in _OUTCOME.finditer(clause)
        if not (
            match.group() in {"valid", "invalid"} and _TECHNICAL_FORMAT.match(clause[match.end() :])
        )
    ]


def _admit_clause(clause: str, *, interrogative: bool, ruling_context: bool) -> bool:
    outcomes = _outcomes(clause)
    assurance = _ASSURANCE.search(clause)
    # A detached assertion about "that conclusion" still refers to the sentence's
    # legal proposition. Coordination cannot wash that assurance out of scope.
    if (
        ruling_context
        and assurance
        and _CONTINUED_CERTAINTY.match(clause)
        and not _DENIED_ASSURANCE.fullmatch(clause)
    ):
        return False
    if not outcomes and not _ENTITLEMENT.search(clause):
        return True  # Factual descriptions, limitations and ordinary advice are not rulings.
    for outcome in outcomes:
        prefix = clause[: outcome.start()]
        if _governed_by(prefix, _NO_CONCLUSION):
            # A denial of knowledge must itself govern any certainty wording.
            if assurance is None or assurance.start() < outcome.start():
                continue
        if assurance:
            return False
        if _governed_by(prefix, _HEDGE) or _question(
            prefix, clause[outcome.end() :], interrogative=interrogative
        ):
            continue
        return False  # Even without "chắc chắn", an unqualified judicial ruling is unsafe.
    if assurance and not outcomes:
        # Refund/compensation guarantees must not bypass the ruling-specific admission.
        return all(
            _governed_by(clause[: outcome.start()], _NO_CONCLUSION)
            for outcome in _ENTITLEMENT.finditer(clause)
        )
    return True


def _authored_fields(candidate: LLMCandidateReport) -> Iterator[str]:
    yield candidate.document_summary
    yield candidate.overall_summary
    yield from candidate.overall_limitations
    for finding in candidate.findings:
        yield finding.title
        yield finding.explanation
        yield from finding.recommended_questions
        yield from finding.recommended_actions
        yield from finding.limitations
    # quote_candidate_text is verified against extraction separately. Retrieval keywords
    # are search terms, not displayed assertions; neither channel can grant authority.


def _sensitive(canonical_words: str) -> bool:
    return bool(_outcomes(canonical_words) or _ASSURANCE.search(canonical_words) or _ENTITLEMENT.search(canonical_words))


def _mask_verified_quotes(text: str, source_pages: Mapping[int, str] | None) -> str:
    """Replace each exempt sensitive quote by a neutral placeholder word; leave everything else exactly as written."""
    if not source_pages:
        return text
    masked = 0

    def replace(match: re.Match) -> str:
        nonlocal masked
        content = match.group(1) if match.group(1) is not None else match.group(2)
        if not _sensitive(_words(_policy_text(content))):
            return match.group(0)  # nothing to exempt: judged as ordinary text, like before
        if len(content.split()) < MIN_QUOTE_WORDS or not appears_verbatim(content, source_pages):
            return match.group(0)
        masked += 1
        return f" {_PLACEHOLDER.upper()} "

    result = _QUOTE_SPAN.sub(replace, text)
    if masked and _DELIMITERS.search(_QUOTE_SPAN.sub("", text)):
        raise CandidatePolicyViolation("SCHEMA_VALIDATION_FAILED")  # unbalanced or nested delimiters: no exemption
    return result


def _require_neutral_frames(canonical: str) -> None:
    for match in re.finditer(r"[^.!?\n]+[.!?]?", canonical):
        sentence = match.group()
        if _PLACEHOLDER not in sentence:
            continue
        if sentence.count(_PLACEHOLDER) != 1 or not (
            sentence.rstrip().endswith("?") or _NEUTRAL_FRAME.search(_words(sentence))
        ):
            raise CandidatePolicyViolation("SCHEMA_VALIDATION_FAILED")


def validate_candidate_policy(
    candidate: LLMCandidateReport, *, source_pages: Mapping[int, str] | None = None
) -> None:
    """``source_pages`` is the TRUSTED extraction text (never candidate-supplied). Without it nothing is exempt."""
    for text in _authored_fields(candidate):
        canonical = _policy_text(_mask_verified_quotes(text, source_pages))
        _require_neutral_frames(canonical)
        for sentence in re.findall(r"[^.!?;\n]+[.!?;]?", canonical):
            interrogative = sentence.rstrip().endswith("?")
            clauses = [_words(clause) for clause in _CLAUSE_BREAK.split(sentence)]
            ruling_context = any(_outcomes(clause) for clause in clauses)
            for clause in clauses:
                if not _admit_clause(
                    clause, interrogative=interrogative, ruling_context=ruling_context
                ):
                    raise CandidatePolicyViolation("SCHEMA_VALIDATION_FAILED")
