"""Shared test helpers for the evidence-grounded risk report (Phase 1).

Not a test module. ``make_clause`` builds a real ``ContractClause`` so that fixtures go
through the production validators; the invariant helpers (added with the renderer) encode
what a student may read in a report.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from types import SimpleNamespace
from uuid import UUID, uuid4

from app.integrations.ai.gemini_semantic_query_planner import SemanticSourceQuote
from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from app.services.contract_legal_retrieval import _ARTICLE_HEADING
from app.services.contract_risk_presentation import (
    INCOMPLETE_NO_RISK_EXPLANATION,
    INCOMPLETE_SCREENING_NOTE,
    LEGAL_OBSERVATION_TEXT,
    MAX_QUESTIONS,
    MAX_UNCLEAR,
    NO_RISK_EXPLANATION,
    ORIGIN_SENTENCE,
    RISK_CATALOG,
    fill,
    reference_block,
    resolve_references,
)


def make_clause(*segment_texts: str, clause_id: str = "c1", first_page: int = 1,
                contract_id: UUID | None = None, block_index: int = 0) -> ContractClause:
    """One clause whose segments sit on consecutive pages, each hashed by its own text."""
    segments = [
        ClauseSourceSegment(
            page_number=first_page + index, block_index=block_index, start_offset=0,
            end_offset=len(text), source_text=text,
            source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )
        for index, text in enumerate(segment_texts)
    ]
    first = segments[0]
    return ContractClause(
        clause_id=clause_id, contract_id=contract_id or uuid4(),
        source_text="\n".join(segment_texts), page_number=first.page_number,
        block_index=block_index, start_offset=0, end_offset=first.end_offset,
        clause_type="article", legal_issues=[], review_flags=[], source_segments=segments,
    )


# ---------------------------------------------------------------------------------------
# Invariants of a rendered report (Task 6). Pure string comparison: no semantic regex.
# ---------------------------------------------------------------------------------------

def quote_in(clause: ContractClause, text: str, occurrence: int = 0) -> SemanticSourceQuote:
    """A quote bound to the ``occurrence``-th exact match of ``text`` inside one segment."""
    seen = 0
    for index, segment in enumerate(clause.source_segments):
        start = segment.source_text.find(text)
        while start != -1:
            if seen == occurrence:
                return SemanticSourceQuote(segment_index=index, start_offset=start,
                                           end_offset=start + len(text), exact_quote=text)
            seen += 1
            start = segment.source_text.find(text, start + 1)
    raise AssertionError(f"{text!r} not found in clause {clause.clause_id}")


def rendered_view(clause: ContractClause, rendered) -> SimpleNamespace:
    """Duck-typed stand-in for ``MvpContractRiskItem`` built from a ``RenderedClause``."""
    return SimpleNamespace(
        clause_id=clause.clause_id, potential_risks=rendered.potential_risks,
        unclear_points=rendered.unclear_points, student_questions=rendered.student_questions,
        issue_explanation=rendered.issue_explanation, legal_observations=[],
        screening_status="complete" if rendered.screening_complete else "incomplete",
    )


def assert_spans_match_source(clause: ContractClause, spans) -> None:
    """Every displayed span is the exact text at its stated page, segment and hash."""
    for span in spans:
        segment = clause.source_segments[span.segment_index]
        assert span.page_number == segment.page_number
        assert span.source_sha256 == segment.source_sha256
        start = span.start_offset - segment.start_offset
        end = span.end_offset - segment.start_offset
        assert segment.source_text[start:end] == span.source_text


def _split_slot(text: str, template: str) -> str | None:
    """The text filling ``{focus}`` if ``text`` is exactly ``template`` filled, else None."""
    if "{focus}" not in template:
        return "" if text == template else None
    prefix, suffix = template.split("{focus}")
    if len(text) > len(prefix) + len(suffix) and text.startswith(prefix) and text.endswith(suffix):
        return text[len(prefix):len(text) - len(suffix)]
    return None


def assert_closed_vocabulary(item, clauses: Sequence[ContractClause]) -> None:
    """Everything a student reads is a catalog sentence around verbatim text, or verbatim text."""
    clause = next(c for c in clauses if c.clause_id == item.clause_id)
    clause_text = clause.source_text
    allowed_blocks = {
        block for ref in resolve_references(clause, 0, len(clause_text), clauses)
        if (block := reference_block(ref))
    }
    matched = []
    for risk in item.potential_risks:
        assert_spans_match_source(clause, risk.source_spans)
        found = None
        for template in RISK_CATALOG.values():
            prefix = f"{template.label}: "
            if risk.description.startswith(prefix):
                focus = _split_slot(risk.description[len(prefix):], template.clarify)
                if focus:
                    found = (template, focus)
                    break
        assert found, f"description is not a catalog sentence: {risk.description!r}"
        template, focus = found
        assert any(focus in span.source_text for span in risk.source_spans), \
            f"focus {focus!r} is not inside the displayed spans"
        matched.append((template, focus))

        assert risk.reason.startswith(template.why + " "), f"reason lacks catalog why: {risk.reason!r}"
        rest = risk.reason[len(template.why) + 1:]
        origin = next((o for o in ORIGIN_SENTENCE.values() if rest.endswith(o)), None)
        assert origin, f"reason lacks origin sentence: {risk.reason!r}"
        remaining = rest[:len(rest) - len(origin)].strip()
        while remaining:
            block = next((b for b in sorted(allowed_blocks, key=len, reverse=True)
                          if remaining.startswith(b)
                          and (len(remaining) == len(b) or remaining[len(b)] == " ")), None)
            assert block, f"reason contains text that is not a reference block: {remaining!r}"
            remaining = remaining[len(block):].strip()

    # Unclear points and questions must come from the risks that were actually rendered: the
    # catalog sentences of THOSE risk types, filled with THOSE risks' own focus quotes. Sentences
    # of any other type are rejected, including the ones that have no {focus} slot.
    allowed_unclear = {fill(t.clarify, focus) for t, focus in matched}
    allowed_questions = {fill(q, focus) for t, focus in matched for q in t.questions}
    for text in item.unclear_points:
        assert text in allowed_unclear, f"unclear point does not belong to a rendered risk: {text!r}"
    for text in item.student_questions:
        assert text in allowed_questions, f"question does not belong to a rendered risk: {text!r}"
    assert len(set(item.unclear_points)) == len(item.unclear_points) <= MAX_UNCLEAR
    assert len(set(item.student_questions)) == len(item.student_questions) <= MAX_QUESTIONS

    complete = item.screening_status == "complete"
    if item.potential_risks:
        labels = "; ".join(dict.fromkeys(t.label for t, _ in matched))
        expected = f"Điều khoản có {len(item.potential_risks)} điểm nên kiểm tra trước khi ký: {labels}."
        if not complete:
            expected = f"{expected} {INCOMPLETE_SCREENING_NOTE}"
    else:
        expected = NO_RISK_EXPLANATION if complete else INCOMPLETE_NO_RISK_EXPLANATION
    assert item.issue_explanation == expected
    if not complete:   # an incomplete clause never reads "no finding", and never lacks a reason
        assert NO_RISK_EXPLANATION not in item.issue_explanation
        reasons = getattr(item, "screening_incomplete_reasons", None)
        assert reasons is None or (reasons and "not_recorded" not in reasons)
    for observation in item.legal_observations:
        assert observation.observation == LEGAL_OBSERVATION_TEXT


_ARTICLE_BLOCK = re.compile(
    r"Phần được dẫn chiếu — (?P<label>Điều \d+) \(trang (?P<page>\d+); mục (?P<cid>[^)]+)\): “(?P<text>.*?)”"
    r"(?= |$)", re.DOTALL,
)
_SAME_CLAUSE_BLOCK = re.compile(
    r"Phần được dẫn chiếu — (?P<label>(?:khoản|điểm) \w+) \(cùng điều khoản\): “(?P<text>.*?)”(?= |$)",
    re.DOTALL,
)
_POINTER = re.compile(r"Xem (?P<label>Điều \d+), trang (?P<page>\d+)\.")


def assert_reference_provenance(report, clauses: Sequence[ContractClause]) -> None:
    """Quoted referenced text equals a clause of the same report, traceable by clause_id."""
    by_id = {c.clause_id: c for c in clauses}
    for item in report.items:
        for risk in item.potential_risks:
            for match in _ARTICLE_BLOCK.finditer(risk.reason):
                target = by_id[match["cid"]]
                heading = _ARTICLE_HEADING.match(target.source_text)
                assert heading and f"Điều {int(heading['number'])}" == match["label"]
                assert match["text"] == target.source_text
                assert int(match["page"]) == target.source_segments[0].page_number
            for match in _SAME_CLAUSE_BLOCK.finditer(risk.reason):
                assert match["text"] in item.source_text
            for match in _POINTER.finditer(risk.reason):
                targets = [c for c in clauses
                           if (h := _ARTICLE_HEADING.match(c.source_text))
                           and f"Điều {int(h['number'])}" == match["label"]]
                assert len(targets) == 1 and len(targets[0].source_text) > 1000
                assert targets[0].source_segments[0].page_number == int(match["page"])
