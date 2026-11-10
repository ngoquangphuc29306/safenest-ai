"""Reference passages: from retrieval to the report, without ever becoming a verified legal basis.

Two halves, split by the process boundary:

* ``resolve_reference_passages`` (PARENT). The child only names chunk ids. For each one the parent re-runs the existing source checks
  (``expand_candidate`` + ``validate_reference_context``: identity, namespace, snapshot hash, source fidelity, parent context) against
  database rows the parent's own broker served, then reads every displayed field from those rows. Anything that fails a check, lacks
  verifiable metadata, is an amendment/appendix/heading-only unit, or belongs to a document that is not in force is dropped.
* ``attach_reference_passages`` (PARENT, report assembly). Links each passage to the contract clause (and its finding) through the
  validated Coverage Ledger, assigns ids and keeps the finding limitation text truthful.

``independent_citation_eligible`` is neither read as a permission nor changed: a passage is always ``applicability=not_verified``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit

from pydantic import HttpUrl, ValidationError

from app.schemas.legal_ingestion import IngestionItem, VectorNamespace
from app.schemas.legal_retrieval import RetrievedCandidate
from app.schemas.reference_passages import (
    MAX_PASSAGES_PER_CLAUSE,
    MAX_REFERENCE_PASSAGES,
    ClausePassage,
    ReferenceDraft,
)
from app.schemas.reviews import ReferencePassage
from app.services.legal_relevance import UNKNOWN, ContractProfile, institution_mismatch
from app.services.legal_retrieval import expand_candidate, validate_reference_context

MAX_EXCERPT = 1500
_PROVISION_TYPES = frozenset({"article", "clause", "point"})
_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_HEADING = re.compile(r"^#{1,6}\s*")
# The fixed sentence the Report Bridge writes when it found passages it could not show (see report_bridge.TEXT_REFERENCES_OMITTED).
_OMITTED = re.compile(r"^AI đã tìm thấy ([0-9]+) đoạn tài liệu pháp luật tham khảo chưa xác minh; các đoạn này không được đưa vào báo cáo\.$")
TEXT_REFERENCES_SHOWN = ("AI đã tìm thấy {found} đoạn tài liệu pháp luật tham khảo chưa xác minh; {shown} đoạn đã qua kiểm tra nguồn "
                         "được đính kèm ở mục tài liệu tham khảo (chưa xác minh tính áp dụng), các đoạn còn lại không được đưa vào báo cáo.")
TEXT_REFERENCES_ALL_SHOWN = ("{shown} đoạn tài liệu pháp luật tham khảo đã qua kiểm tra nguồn được đính kèm ở mục tài liệu tham khảo "
                             "(chưa xác minh tính áp dụng).")


def _clean(text: str) -> str:
    lines = [_HEADING.sub("", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _excerpt(text: str) -> tuple[str, bool]:
    cleaned = _clean(text)
    if len(cleaned) <= MAX_EXCERPT:
        return cleaned, False
    cut = cleaned[:MAX_EXCERPT].rsplit(" ", 1)[0].rstrip(" ,;:")
    return cut + "…", True


def _heading(chunk, parent_row: Mapping | None) -> str | None:
    source = chunk.source_text
    if source.lstrip().startswith("#"):
        first = _clean(source.splitlines()[0])
    elif parent_row is not None and isinstance(parent_row.get("payload"), Mapping):
        parent_text = parent_row["payload"].get("source_text")
        first = _clean(parent_text.splitlines()[0]) if isinstance(parent_text, str) and parent_text.strip() else ""
    else:
        first = ""
    return first[:300] or None


def _source_url(metadata: Mapping) -> str | None:
    raw = metadata.get("source_url")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = urlsplit(raw)
        HttpUrl(raw)
    except (ValueError, ValidationError):
        return None
    return raw if parsed.scheme == "https" and parsed.hostname else None


def _text(metadata: Mapping, key: str, maximum: int) -> str | None:
    value = metadata.get(key)
    return value.strip() if isinstance(value, str) and value.strip() and len(value.strip()) <= maximum else None


def _check(entry, served: Mapping, namespace: VectorNamespace, corpus_version: str,
           profile: ContractProfile = UNKNOWN) -> tuple[ReferencePassage | None, str]:
    """Re-verify one named chunk. Returns (passage, "shown") or (None, reason); reasons are fixed codes (no content)."""
    namespace_id = namespace.namespace_id
    chunk_row = served.get("chunks", {}).get((namespace_id, entry.chunk_id))
    document_row = served.get("documents", {}).get((namespace_id, entry.document_id, entry.source_sha256))
    if chunk_row is None or document_row is None:
        return None, "row_not_served"
    try:
        item = IngestionItem.model_validate(chunk_row["payload"])
        chunk = item.chunk
        if (chunk_row.get("document_id"), chunk_row.get("source_sha256"), chunk_row.get("scope_id")) != (
                entry.document_id, entry.source_sha256, entry.scope_id):
            return None, "identity_mismatch"
        candidate = RetrievedCandidate(
            namespace_id=namespace_id, chunk_id=entry.chunk_id, document_id=entry.document_id,
            source_sha256=entry.source_sha256, scope_id=entry.scope_id, scope_category=chunk.scope_category,
            amendment_roles=list(chunk.amendment_roles), branch_ranks={}, rrf_score=1.0)
        parent_id = chunk.parent_context_id
        parent_row = served.get("contexts", {}).get((namespace_id, parent_id)) if parent_id else None
        checked = validate_reference_context(
            expand_candidate(namespace, candidate, chunk_row, document_row, parent_row))
    except (KeyError, TypeError, ValueError, ValidationError):
        return None, "row_invalid"
    if checked is None:
        return None, "source_check_failed"
    decision = checked.expanded.activation_decision
    # Only the text of a real provision of an in-force base document: never a heading, an appendix, an amendment or a quoted
    # amendment, whose meaning depends on a version bundle this report does not resolve.
    if chunk.scope_category != "document" or chunk.chunk_type.value not in _PROVISION_TYPES or chunk.context_only \
            or not chunk.article_number:
        return None, "not_a_provision"
    if chunk.amendment_roles or decision.requires_amendment_context:
        return None, "amendment_context"
    # Relevance for THIS contract: a provision written for another transaction or for movables is not shown (Cloud-4H).
    mismatch = institution_mismatch(profile, _heading(chunk, parent_row), chunk.source_text)
    if mismatch is not None:
        return None, mismatch
    payload = document_row.get("payload")
    metadata = payload.get("metadata") if isinstance(payload, Mapping) else None
    if not isinstance(metadata, Mapping):
        return None, "metadata_missing"
    if metadata.get("legal_status") != "effective":
        return None, "document_not_in_force"
    number, title, url = _text(metadata, "document_number", 100), _text(metadata, "title", 300), _source_url(metadata)
    if number is None or title is None or url is None:
        return None, "metadata_missing"
    # The "### Điều N. Title" line is shown as ``article_heading``; the excerpt is the provision's own text.
    source = chunk.source_text
    body = source.split("\n", 1)[1] if source.lstrip().startswith("#") and "\n" in source else source
    excerpt, truncated = _excerpt(body)
    if not excerpt:
        return None, "empty_excerpt"
    effective = metadata.get("effective_from")
    try:
        passage = ReferencePassage(
            passage_id="ref-1", finding_id=None, contract_article_number=None, document_number=number,
            document_title=title, document_type=_text(metadata, "document_type", 60),
            article_number=chunk.article_number, clause_number=chunk.clause_number, point_label=chunk.point_label,
            article_heading=_heading(chunk, parent_row), excerpt=excerpt, excerpt_truncated=truncated,
            source_url=url, effective_from=effective if isinstance(effective, str) and _DATE.match(effective) else None,
            corpus_version=corpus_version, source_check="source_snapshot_checked", applicability="not_verified",
            structure_review_pending=bool(decision.review_required or decision.blocking_review_flags))
    except ValidationError:
        return None, "invalid_passage"
    return passage, "shown"


def resolve_reference_passages(draft: ReferenceDraft | None, served: Mapping, namespace: VectorNamespace,
                               corpus_version: str, *, reasons: Counter | None = None) -> tuple[ClausePassage, ...]:
    """Parent side. Never raises for a bad entry: an entry that cannot be re-verified is simply not shown. ``reasons`` (optional)
    receives one fixed code per entry (``shown`` or why it was dropped) for telemetry and diagnostics."""
    if draft is None:
        return ()
    profile = ContractProfile(draft.contract_transaction, draft.contract_property)
    resolved: list[ClausePassage] = []
    per_clause: Counter = Counter()
    seen: set = set()
    for entry in draft.entries:
        key = (entry.clause_id, entry.chunk_id)
        if key in seen:
            code = "duplicate"
        elif per_clause[entry.clause_id] >= MAX_PASSAGES_PER_CLAUSE or len(resolved) >= MAX_REFERENCE_PASSAGES:
            code = "limit_reached"
        else:
            seen.add(key)
            passage, code = _check(entry, served, namespace, corpus_version, profile)
            if passage is not None:
                per_clause[entry.clause_id] += 1
                resolved.append(ClausePassage(entry.clause_id, passage))
        if reasons is not None:
            reasons[code] += 1
    return tuple(resolved)


def attach_reference_passages(report_data: dict, ledger_items: Sequence, passages: Sequence[ClausePassage]) -> list[dict]:
    """Link passages to the clause they were found for (via the validated ledger) and fix the finding limitation text.

    Mutates ``report_data['findings']`` limitations only; returns the passages for ``reference_passages``. A passage whose clause
    is not in the ledger is dropped."""
    by_clause = {item.clause_id: item for item in ledger_items}
    linked: list[dict] = []
    for clause_passage in passages:
        item = by_clause.get(clause_passage.clause_id)
        if item is None or len(linked) >= MAX_REFERENCE_PASSAGES:
            continue
        data = clause_passage.passage.model_dump(mode="json")
        data.update(passage_id=f"ref-{len(linked) + 1}", finding_id=item.finding_id,
                    contract_article_number=item.article_number)
        linked.append(data)
    shown_by_finding = Counter(p["finding_id"] for p in linked if p["finding_id"] is not None)
    for finding in report_data["findings"]:
        shown = shown_by_finding.get(finding["finding_id"], 0)
        if not shown:
            continue
        rewritten = []
        for limitation in finding["limitations"]:
            match = _OMITTED.match(limitation)
            if match is None:
                rewritten.append(limitation)
            elif int(match.group(1)) <= shown:
                rewritten.append(TEXT_REFERENCES_ALL_SHOWN.format(shown=shown))
            else:
                rewritten.append(TEXT_REFERENCES_SHOWN.format(found=match.group(1), shown=shown))
        if rewritten == finding["limitations"]:
            rewritten.append(TEXT_REFERENCES_ALL_SHOWN.format(shown=shown))
        finding["limitations"] = list(dict.fromkeys(rewritten))
    return linked
