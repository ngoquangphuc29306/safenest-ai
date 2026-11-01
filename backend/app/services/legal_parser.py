"""Deterministic, offline parser and evaluator for Vietnamese legal HTML.

This module produces technical parse artifacts only. It never verifies legal status,
creates chunks, calls providers, or writes to the database.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup, FeatureNotFound, NavigableString, Tag

from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.schemas.legal_parser import (
    AmendmentRole,
    AnnotationReviewStatus,
    BaseBlockKind,
    EvaluationDocumentReport,
    EvaluationReport,
    GoldAnnotation,
    GoldAnnotationNode,
    IntegrityReport,
    IssueSeverity,
    LegalHtmlSource,
    LegalNode,
    LegalNodeKind,
    ParsedLegalDocument,
    ParserIssue,
    ParserStatus,
    SourceBlock,
    SourceProvenance,
    TableCell,
    TableRow,
)

PARSER_VERSION = "legal-html-evaluation-v0.4.1"
SERIALIZER_VERSION = "legal-blocks-v1"
EVALUATOR_VERSION = "legal-parser-evaluator-v1"

ARTICLE_RE = re.compile(r"^Điều\s+(\d+[a-zđ]?)\s*[.:\-–]?\s*(.*)$", re.IGNORECASE)
CHAPTER_RE = re.compile(r"^Chương\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE)
SECTION_RE = re.compile(r"^Mục\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE)
SUBSECTION_RE = re.compile(r"^Tiểu\s+mục\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE)
PART_RE = re.compile(r"^Phần\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE)
APPENDIX_RE = re.compile(r"^(Phụ\s+lục|Mẫu)(?:\s+số)?\b\s*(.*)$", re.IGNORECASE)
CLAUSE_RE = re.compile(r"^(\d{1,3})[.)]\s+(.+)$", re.DOTALL)
POINT_RE = re.compile(r"^([a-zđ])\)\s+(.+)$", re.IGNORECASE | re.DOTALL)
AMEND_RE = re.compile(r"\b(sửa đổi|bổ sung|thay thế|bãi bỏ)\b", re.IGNORECASE)
AMEND_TARGET_RE = re.compile(r"\b(Điều|Khoản|Điểm)\b", re.IGNORECASE)
CONTENT_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre"}
SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}
ATTACHMENT_HEADINGS = {"QUY ĐỊNH", "QUY CHẾ", "ĐIỀU LỆ"}


@dataclass(frozen=True)
class LegalParserLimits:
    """Evaluation safeguards inherited from v0.3; deployment limits need separate approval."""

    max_html_bytes: int = 15 * 1024 * 1024
    max_blocks: int = 100_000
    max_table_cells: int = 100_000


@dataclass(frozen=True)
class DatasetJoinResult:
    sources: list[LegalHtmlSource]
    issues: list[ParserIssue]


def _normalize_text(value: str) -> str:
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", value).strip())


def _node_category(node: LegalNode) -> str:
    return node.amendment_role.value if node.amendment_role else node.kind.value


def _issue(code: str, severity: IssueSeverity, message: str, block_index: int | None = None) -> ParserIssue:
    return ParserIssue(code=code, severity=severity, message=message, block_index=block_index)


def _stable_hash(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _dom_path(tag: Tag) -> str:
    parts: list[str] = []
    current: Tag | None = tag
    while current is not None and current.name != "[document]":
        parent = current.parent
        siblings = (
            [child for child in parent.children if isinstance(child, Tag) and child.name == current.name]
            if isinstance(parent, Tag)
            else []
        )
        sibling_index = siblings.index(current) + 1 if current in siblings else 1
        parts.append(f"{current.name}[{sibling_index}]")
        current = parent if isinstance(parent, Tag) else None
    return "/".join(reversed(parts))


class LegalDatasetAdapter:
    """Pure join/validation helper for a revision-pinned dataset snapshot."""

    def join_metadata_and_content(
        self,
        metadata_rows: Iterable[dict[str, object]],
        content_rows: Iterable[dict[str, object]],
        *,
        dataset_revision: str,
        origin: str = "th1nhng0/vietnamese-legal-documents",
    ) -> DatasetJoinResult:
        metadata_by_id: dict[str, dict[str, object]] = {}
        content_by_id: dict[str, str] = {}
        issues: list[ParserIssue] = []

        for row in metadata_rows:
            identifier = row.get("id")
            if not isinstance(identifier, str) or not identifier:
                issues.append(_issue("invalid_metadata_id", IssueSeverity.ERROR, "Metadata row has no ID."))
                continue
            if identifier in metadata_by_id and metadata_by_id[identifier] != row:
                issues.append(
                    _issue("duplicate_conflicting_metadata_id", IssueSeverity.ERROR, "Metadata ID conflicts.")
                )
                continue
            metadata_by_id[identifier] = row

        for row in content_rows:
            identifier = row.get("id")
            html = row.get("content_html")
            if not isinstance(identifier, str) or not identifier or not isinstance(html, str):
                issues.append(_issue("invalid_content_row", IssueSeverity.ERROR, "Content row is invalid."))
                continue
            if identifier in content_by_id and content_by_id[identifier] != html:
                issues.append(
                    _issue("duplicate_conflicting_content_id", IssueSeverity.ERROR, "Content ID conflicts.")
                )
                continue
            content_by_id[identifier] = html

        sources: list[LegalHtmlSource] = []
        for identifier in sorted(content_by_id):
            if identifier not in metadata_by_id:
                issues.append(
                    _issue("content_without_metadata", IssueSeverity.WARNING, "Content has no metadata match.")
                )
                continue
            sources.append(
                LegalHtmlSource(
                    document_id=identifier,
                    raw_html=content_by_id[identifier].encode("utf-8"),
                    origin=origin,
                    dataset_revision=dataset_revision,
                    metadata_id=identifier,
                )
            )
        for _identifier in sorted(set(metadata_by_id) - set(content_by_id)):
            issues.append(_issue("metadata_without_content", IssueSeverity.WARNING, "Metadata has no content."))
        return DatasetJoinResult(sources=sources, issues=issues)

    def validate_relationships(
        self, relationship_rows: Iterable[dict[str, object]], known_document_ids: set[str]
    ) -> list[ParserIssue]:
        issues: list[ParserIssue] = []
        for row in relationship_rows:
            left, right = row.get("doc_id"), row.get("other_doc_id")
            if not isinstance(left, str) or not isinstance(right, str):
                issues.append(_issue("invalid_relationship", IssueSeverity.ERROR, "Relationship row is invalid."))
            elif left not in known_document_ids or right not in known_document_ids:
                issues.append(
                    _issue("unresolved_document_relationship", IssueSeverity.WARNING, "Relationship target is absent.")
                )
        return issues


class LegalHtmlParser:
    """Conservative parser based on the v0.3 block, quote, and scope rules."""

    def __init__(self, limits: LegalParserLimits | None = None) -> None:
        self.limits = limits or LegalParserLimits()

    def parse(self, source: LegalHtmlSource) -> ParsedLegalDocument:
        source_sha256 = hashlib.sha256(source.raw_html).hexdigest()
        provenance = SourceProvenance(
            document_id=source.document_id,
            raw_html_sha256=source_sha256,
            origin=source.origin,
            dataset_revision=source.dataset_revision,
            metadata_id=source.metadata_id,
        )
        if len(source.raw_html) > self.limits.max_html_bytes:
            return self._rejected(provenance, "oversized_document", "HTML exceeds parser safety limit.")

        decoded, decode_issue = self._decode(source.raw_html)
        try:
            blocks = self._extract_blocks(decoded)
        except (FeatureNotFound, RecursionError, ValueError):
            return self._rejected(provenance, "malformed_html", "HTML could not be parsed safely.")
        if not blocks:
            return self._rejected(provenance, "empty_source_content", "HTML has no meaningful visible text.")
        if len(blocks) > self.limits.max_blocks:
            return self._rejected(provenance, "oversized_document", "HTML produces too many visible blocks.")

        canonical_text, blocks = self._serialize_blocks(blocks)
        issues = [decode_issue] if decode_issue is not None else []
        nodes, structure_issues = self._build_nodes(source.document_id, blocks)
        issues.extend(structure_issues)
        document = ParsedLegalDocument(
            source=provenance,
            parser_version=PARSER_VERSION,
            serializer_version=SERIALIZER_VERSION,
            canonical_text=canonical_text,
            canonical_text_sha256=hashlib.sha256(canonical_text.encode("utf-8")).hexdigest(),
            status=ParserStatus.NEEDS_REVIEW,
            blocks=blocks,
            nodes=nodes,
            issues=issues,
            integrity=IntegrityReport(
                source_coverage_ratio=0,
                deterministic_artifact_sha256="0" * 64,
            ),
        )
        return LegalStructureValidator().validate(document)

    def _rejected(self, provenance: SourceProvenance, code: str, message: str) -> ParsedLegalDocument:
        issue = _issue(code, IssueSeverity.ERROR, message)
        payload = {"source": provenance.model_dump(mode="json"), "issue": issue.model_dump(mode="json")}
        return ParsedLegalDocument(
            source=provenance,
            parser_version=PARSER_VERSION,
            serializer_version=SERIALIZER_VERSION,
            canonical_text="",
            canonical_text_sha256=hashlib.sha256(b"").hexdigest(),
            status=ParserStatus.REJECTED,
            blocks=[],
            nodes=[],
            issues=[issue],
            integrity=IntegrityReport(
                source_coverage_ratio=1,
                deterministic_artifact_sha256=_stable_hash(payload),
            ),
        )

    @staticmethod
    def _decode(raw_html: bytes) -> tuple[str, ParserIssue | None]:
        try:
            return raw_html.decode("utf-8-sig"), None
        except UnicodeDecodeError:
            return (
                raw_html.decode("utf-8-sig", errors="replace"),
                _issue("source_decode_replacement", IssueSeverity.WARNING, "UTF-8 decoding used replacement."),
            )

    def _extract_blocks(self, html: str) -> list[SourceBlock]:
        soup = BeautifulSoup(html, "lxml")
        for element in soup.find_all(SKIP_TAGS):
            element.decompose()
        root = soup.body or soup
        collected: list[dict[str, object]] = []
        table_cells_seen = 0

        def emit(kind: BaseBlockKind, text: str, tag: Tag, rows: list[TableRow] | None = None) -> None:
            normalized = _normalize_text(text)
            if normalized:
                collected.append(
                    {
                        "kind": kind,
                        "text": normalized,
                        "source_dom_path": _dom_path(tag),
                        "table_rows": rows,
                    }
                )

        def visit(node: Tag) -> None:
            nonlocal table_cells_seen
            if node.name == "table":
                rows, representation = self._extract_table(node)
                table_cells_seen += sum(len(row.cells) for row in rows)
                if table_cells_seen > self.limits.max_table_cells:
                    raise ValueError("table cell limit exceeded")
                emit(BaseBlockKind.TABLE, representation, node, rows)
                return
            descendants = list(node.find_all(True))
            has_block_descendant = any(item.name in CONTENT_TAGS or item.name == "table" for item in descendants)
            if node.name in CONTENT_TAGS and not has_block_descendant:
                emit(BaseBlockKind.TEXT, node.get_text(" ", strip=True), node)
                return

            direct_text: list[str] = []

            def flush() -> None:
                if direct_text:
                    emit(BaseBlockKind.TEXT, " ".join(direct_text), node)
                    direct_text.clear()

            for child in node.children:
                if isinstance(child, Tag):
                    if child.name in {"span", "b", "strong", "i", "em", "u", "a", "font", "sup", "sub"}:
                        direct_text.append(child.get_text(" ", strip=True))
                    elif child.name == "br":
                        direct_text.append("\n")
                    else:
                        flush()
                        visit(child)
                elif isinstance(child, NavigableString):
                    value = str(child).strip()
                    if value:
                        direct_text.append(value)
            flush()

        visit(root)
        return [
            SourceBlock(
                block_index=index,
                kind=item["kind"],  # type: ignore[arg-type]
                text=item["text"],  # type: ignore[arg-type]
                source_dom_path=item["source_dom_path"],  # type: ignore[arg-type]
                canonical_text_span=(0, 0),
                table_rows=item["table_rows"],  # type: ignore[arg-type]
            )
            for index, item in enumerate(collected)
        ]

    @staticmethod
    def _extract_table(table: Tag) -> tuple[list[TableRow], str]:
        rows: list[TableRow] = []
        active_rowspans: dict[int, int] = {}
        for _row_index, tr in enumerate(table.find_all("tr")):
            if tr.find_parent("table") is not table:
                continue
            cells: list[TableCell] = []
            column_index = 0
            for cell in tr.find_all(["th", "td"], recursive=False):
                while active_rowspans.get(column_index, 0) > 0:
                    column_index += 1
                rowspan = _positive_int(cell.get("rowspan"))
                colspan = _positive_int(cell.get("colspan"))
                cells.append(
                    TableCell(
                        text=_normalize_text(cell.get_text(" ", strip=True)),
                        row_index=len(rows),
                        column_index=column_index,
                        rowspan=rowspan,
                        colspan=colspan,
                        is_header=cell.name == "th",
                    )
                )
                if rowspan > 1:
                    for occupied_column in range(column_index, column_index + colspan):
                        active_rowspans[occupied_column] = max(
                            active_rowspans.get(occupied_column, 0), rowspan
                        )
                column_index += colspan
            rows.append(TableRow(row_index=len(rows), cells=cells))
            for occupied_column in list(active_rowspans):
                active_rowspans[occupied_column] -= 1
                if active_rowspans[occupied_column] <= 0:
                    del active_rowspans[occupied_column]
        lines = ["[TABLE]"]
        for row in rows:
            lines.append("[ROW] " + " | ".join(cell.text for cell in row.cells))
        return rows, "\n".join(lines)

    @staticmethod
    def _serialize_blocks(blocks: Sequence[SourceBlock]) -> tuple[str, list[SourceBlock]]:
        fragments: list[str] = []
        serialized: list[SourceBlock] = []
        cursor = 0
        for index, block in enumerate(blocks):
            if index:
                cursor += 2
            start = cursor
            fragments.append(block.text)
            cursor += len(block.text)
            serialized.append(block.model_copy(update={"canonical_text_span": (start, cursor)}))
        return "\n\n".join(fragments), serialized

    def _build_nodes(
        self, document_id: str, blocks: Sequence[SourceBlock]
    ) -> tuple[list[LegalNode], list[ParserIssue]]:
        issues: list[ParserIssue] = []
        markers, quote_issues = self._mark_amendment_quotes(blocks)
        issues.extend(quote_issues)
        nodes: list[LegalNode] = []
        article_labels_by_scope: dict[str, set[str]] = defaultdict(set)
        attachment_starts = self._detect_attachment_starts(blocks)
        scope = "main"
        scope_root: str | None = None
        chains: dict[tuple[str, bool], dict[str, str | None]] = defaultdict(
            lambda: {"part": None, "chapter": None, "section": None, "subsection": None, "article": None, "clause": None}
        )
        instructions: dict[str, str | None] = defaultdict(lambda: None)

        def add_node(
            kind: LegalNodeKind,
            block: SourceBlock,
            *,
            label: str | None,
            title: str | None,
            parent_id: str | None,
            amendment_role: AmendmentRole | None = None,
            flags: list[str] | None = None,
        ) -> str:
            node_id = self._node_id(document_id, scope, kind, block.block_index)
            nodes.append(
                LegalNode(
                    node_id=node_id,
                    kind=kind,
                    label_raw=label,
                    title_raw=title,
                    scope_id=scope,
                    parent_id=parent_id,
                    order=block.block_index,
                    source_block_indices=[block.block_index],
                    canonical_text_span=block.canonical_text_span,
                    raw_text=block.text,
                    flags=flags or [],
                    amendment_role=amendment_role,
                    amendment_target_expression=block.text
                    if amendment_role is AmendmentRole.INSTRUCTION
                    else None,
                )
            )
            return node_id

        for block in blocks:
            if block.block_index in attachment_starts:
                scope = f"attached_{block.block_index:05d}"
                scope_root = add_node(
                    LegalNodeKind.APPENDIX,
                    block,
                    label=None,
                    title=block.text,
                    parent_id=None,
                    flags=["attached_scope_detected"],
                )
                issues.append(
                    _issue(
                        "multiple_document_scopes_detected",
                        IssueSeverity.WARNING,
                        "An attached legal scope was detected.",
                        block.block_index,
                    )
                )
                continue

            marker = markers.get(block.block_index)
            quoted = marker == "quoted"
            chain = chains[(scope, quoted)]
            detected_kind, label, title = self._classify(block.text)
            instruction = marker == "instruction"

            if instruction:
                parent_id = chains[(scope, False)]["article"] or scope_root
                instruction_id = add_node(
                    LegalNodeKind.UNKNOWN,
                    block,
                    label=label,
                    title=title,
                    parent_id=parent_id,
                    amendment_role=AmendmentRole.INSTRUCTION,
                )
                instructions[scope] = instruction_id
                chains[(scope, True)] = {
                    "part": None,
                    "chapter": None,
                    "section": None,
                    "subsection": None,
                    "article": None,
                    "clause": None,
                }
                continue

            if quoted:
                instruction_id = instructions[scope]
                if instruction_id is None:
                    issues.append(
                        _issue(
                            "quoted_provision_without_instruction",
                            IssueSeverity.WARNING,
                            "Quoted provision has no amendment instruction.",
                            block.block_index,
                        )
                    )
                parent_id = self._quoted_parent(detected_kind, chain, instruction_id)
                node_kind = self._node_kind_for_detected(detected_kind)
                node_id = add_node(
                    node_kind,
                    block,
                    label=label,
                    title=title,
                    parent_id=parent_id,
                    amendment_role=AmendmentRole.QUOTED_PROVISION,
                )
                self._advance_chain(chain, detected_kind, node_id)
                if detected_kind == "point" and chain["clause"] is None:
                    issues.append(
                        _issue(
                            "quoted_point_parent_unresolved",
                            IssueSeverity.WARNING,
                            "Quoted point has no quoted clause parent.",
                            block.block_index,
                        )
                    )
                continue

            parent_id, node_kind, flags = self._primary_parent_and_kind(
                detected_kind, chain, scope_root
            )
            node_id = add_node(
                node_kind,
                block,
                label=label,
                title=title,
                parent_id=parent_id,
                flags=flags,
            )
            self._advance_chain(chain, detected_kind, node_id)
            if detected_kind == "article" and label is not None:
                if label in article_labels_by_scope[scope]:
                    issues.append(
                        _issue(
                            "duplicate_article_number_within_scope",
                            IssueSeverity.WARNING,
                            "Article number is repeated inside one scope.",
                            block.block_index,
                        )
                    )
                article_labels_by_scope[scope].add(label)
            if block.kind is BaseBlockKind.TABLE:
                issues.append(
                    _issue(
                        "table_parse_uncertain",
                        IssueSeverity.WARNING,
                        "Table structure is retained and requires review.",
                        block.block_index,
                    )
                )

        if not any(node.kind is LegalNodeKind.ARTICLE for node in nodes):
            issues.append(
                _issue("no_article_detected", IssueSeverity.WARNING, "No article heading was detected."))
        return nodes, _deduplicate_issues(issues)

    @staticmethod
    def _node_id(document_id: str, scope: str, kind: LegalNodeKind, block_index: int) -> str:
        stable = hashlib.sha256(
            f"{PARSER_VERSION}|{document_id}|{scope}|{kind.value}|{block_index}".encode()
        ).hexdigest()[:20]
        return f"legal-{stable}"

    @staticmethod
    def _classify(text: str) -> tuple[str, str | None, str | None]:
        stripped = text.lstrip("“”\"' \t")
        for detected, pattern in (
            ("part", PART_RE),
            ("chapter", CHAPTER_RE),
            ("section", SECTION_RE),
            ("subsection", SUBSECTION_RE),
            ("appendix", APPENDIX_RE),
            ("article", ARTICLE_RE),
        ):
            match = pattern.match(stripped)
            if match:
                return detected, match.group(1), match.group(2) or None
        match = POINT_RE.match(stripped)
        if match:
            return "point", match.group(1).lower(), match.group(2)
        match = CLAUSE_RE.match(stripped)
        if match:
            return "clause", match.group(1), match.group(2)
        return "unknown", None, None

    @staticmethod
    def _is_amendment_instruction(text: str) -> bool:
        stripped = text.lstrip("“”\"' ")
        return bool(
            re.match(r"^\d{1,3}[.)]\s+", stripped)
            and AMEND_RE.search(stripped)
            and AMEND_TARGET_RE.search(stripped)
            and re.search(r"như\s+sau\s*:|được\s+(?:sửa đổi|bổ sung|thay thế)|bãi bỏ", stripped, re.I)
        )

    def _mark_amendment_quotes(
        self, blocks: Sequence[SourceBlock]
    ) -> tuple[dict[int, str], list[ParserIssue]]:
        markers: dict[int, str] = {}
        issues: list[ParserIssue] = []
        active = False
        instruction_index: int | None = None
        quote_style: str | None = None
        last_quoted: int | None = None
        for block in blocks:
            text = block.text.strip()
            if self._is_amendment_instruction(text):
                if active:
                    issues.append(
                        _issue(
                            "inferred_quote_boundary_before_new_amendment",
                            IssueSeverity.WARNING,
                            "A new amendment instruction ended an unclosed quote.",
                            block.block_index,
                        )
                    )
                active = False
                quote_style = None
                instruction_index = block.block_index
                markers[block.block_index] = "instruction"
                continue
            starts_curly = text.startswith("“")
            starts_straight = text.startswith('"')
            if (
                not active
                and instruction_index is not None
                and block.block_index - instruction_index <= 3
                and (starts_curly or starts_straight)
            ):
                active = True
                quote_style = "curly" if starts_curly else "straight"
            if active:
                markers[block.block_index] = "quoted"
                last_quoted = block.block_index
                closes = text.endswith("”") if quote_style == "curly" else text.endswith('"')
                if closes:
                    active = False
                    quote_style = None
                    instruction_index = None
            elif instruction_index is not None and block.block_index - instruction_index > 3:
                instruction_index = None
        if active and last_quoted is not None:
            issues.append(
                _issue(
                    "unclosed_amendment_quote",
                    IssueSeverity.WARNING,
                    "Amendment quote did not close in the source.",
                    last_quoted,
                )
            )
        return markers, issues

    @staticmethod
    def _detect_attachment_starts(blocks: Sequence[SourceBlock]) -> set[int]:
        starts: set[int] = set()
        seen_article = False
        for index, block in enumerate(blocks):
            detected, _, _ = LegalHtmlParser._classify(block.text)
            if detected == "article":
                seen_article = True
            if not seen_article or block.kind is BaseBlockKind.TABLE:
                continue
            heading = block.text.upper()
            named_heading = any(heading.startswith(f"{prefix} ") for prefix in ATTACHMENT_HEADINGS)
            if heading not in ATTACHMENT_HEADINGS and not named_heading:
                continue
            nearby = " ".join(item.text for item in blocks[index + 1 : index + 8])
            explicit_named_attachment = named_heading and any(
                re.search(
                    r"^\s*\((?:Ban\s+hành\s+)?Kèm\s+theo\s+(?:Quyết\s+định|Nghị\s+quyết|Thông\s+tư)\b",
                    item.text,
                    re.IGNORECASE,
                )
                for item in blocks[index + 1 : index + 4]
            )
            if re.search(r"ban\s+hành\s+kèm\s+theo", nearby, re.IGNORECASE) or explicit_named_attachment:
                starts.add(block.block_index)
        return starts

    @staticmethod
    def _node_kind_for_detected(detected_kind: str) -> LegalNodeKind:
        return {
            "part": LegalNodeKind.PART,
            "chapter": LegalNodeKind.CHAPTER,
            "section": LegalNodeKind.SECTION,
            "subsection": LegalNodeKind.SUBSECTION,
            "appendix": LegalNodeKind.APPENDIX,
            "article": LegalNodeKind.ARTICLE,
            "clause": LegalNodeKind.CLAUSE,
            "point": LegalNodeKind.POINT,
        }.get(detected_kind, LegalNodeKind.UNKNOWN)

    def _primary_parent_and_kind(
        self, detected_kind: str, chain: dict[str, str | None], scope_root: str | None
    ) -> tuple[str | None, LegalNodeKind, list[str]]:
        if detected_kind == "part":
            return scope_root, LegalNodeKind.PART, []
        if detected_kind == "chapter":
            return chain["part"] or scope_root, LegalNodeKind.CHAPTER, []
        if detected_kind == "section":
            return chain["chapter"] or chain["part"] or scope_root, LegalNodeKind.SECTION, []
        if detected_kind == "subsection":
            return chain["section"] or chain["chapter"] or scope_root, LegalNodeKind.SUBSECTION, []
        if detected_kind == "appendix":
            return None, LegalNodeKind.APPENDIX, []
        if detected_kind == "article":
            return (
                chain["subsection"] or chain["section"] or chain["chapter"] or chain["part"] or scope_root,
                LegalNodeKind.ARTICLE,
                [],
            )
        if detected_kind == "clause":
            if chain["article"] is None:
                return scope_root, LegalNodeKind.UNKNOWN, ["orphan_clause"]
            return chain["article"], LegalNodeKind.CLAUSE, []
        if detected_kind == "point":
            if chain["clause"] is None:
                return chain["article"] or scope_root, LegalNodeKind.UNKNOWN, ["orphan_point"]
            return chain["clause"], LegalNodeKind.POINT, []
        if chain["clause"] is not None:
            return chain["clause"], LegalNodeKind.UNKNOWN, []
        if chain["article"] is not None:
            return chain["article"], LegalNodeKind.UNKNOWN, []
        return scope_root, LegalNodeKind.PREAMBLE, []

    @staticmethod
    def _quoted_parent(
        detected_kind: str, chain: dict[str, str | None], instruction_id: str | None
    ) -> str | None:
        if detected_kind in {"part", "chapter", "section", "subsection", "article", "appendix"}:
            return instruction_id
        if detected_kind == "clause":
            return chain["article"] or instruction_id
        if detected_kind == "point":
            return chain["clause"] or instruction_id
        return chain["clause"] or chain["article"] or instruction_id

    @staticmethod
    def _advance_chain(chain: dict[str, str | None], detected_kind: str, node_id: str) -> None:
        if detected_kind == "part":
            chain.update({"part": node_id, "chapter": None, "section": None, "subsection": None, "article": None, "clause": None})
        elif detected_kind == "chapter":
            chain.update({"chapter": node_id, "section": None, "subsection": None, "article": None, "clause": None})
        elif detected_kind == "section":
            chain.update({"section": node_id, "subsection": None, "article": None, "clause": None})
        elif detected_kind == "subsection":
            chain.update({"subsection": node_id, "article": None, "clause": None})
        elif detected_kind == "article":
            chain.update({"article": node_id, "clause": None})
        elif detected_kind == "clause":
            chain["clause"] = node_id


class LegalStructureValidator:
    """Checks source ownership, AST edges, scope boundaries, and deterministic output."""

    def validate(
        self, document: ParsedLegalDocument | ParsedMarkdownLegalDocument
    ) -> ParsedLegalDocument | ParsedMarkdownLegalDocument:
        issues = list(document.issues)
        block_indices = [index for node in document.nodes for index in node.source_block_indices]
        expected = set(range(len(document.blocks)))
        observed = set(block_indices)
        missing = sorted(expected - observed)
        duplicates = sorted(index for index, count in Counter(block_indices).items() if count > 1)
        if missing:
            issues.append(_issue("source_block_coverage_failed", IssueSeverity.ERROR, "Source blocks are missing."))
        if duplicates:
            issues.append(_issue("duplicate_block_ownership", IssueSeverity.ERROR, "Source blocks have multiple owners."))
        node_map = {node.node_id: node for node in document.nodes}
        markdown_scopes = {scope.scope_id: scope for scope in getattr(document, "scopes", [])}
        if len(node_map) != len(document.nodes):
            issues.append(_issue("duplicate_node_id", IssueSeverity.ERROR, "Node IDs are not unique."))
        for node in document.nodes:
            if markdown_scopes and node.scope_id not in markdown_scopes:
                issues.append(_issue("unknown_node_scope", IssueSeverity.ERROR, "Node refers to an undeclared Markdown scope."))
            if node.parent_id is None:
                continue
            parent = node_map.get(node.parent_id)
            if parent is None:
                issues.append(_issue("invalid_parent_edge", IssueSeverity.ERROR, "Parent node is absent."))
                continue
            scope = markdown_scopes.get(node.scope_id)
            declared_quote_parent = bool(
                scope
                and scope.scope_type == "amendment_quote"
                and scope.parent_scope_id == parent.scope_id
                and scope.source_node_id == parent.node_id
                and node.amendment_role is AmendmentRole.QUOTED_PROVISION
                and parent.amendment_role is AmendmentRole.INSTRUCTION
            )
            if (parent.scope_id != node.scope_id and not declared_quote_parent) or parent.order >= node.order:
                issues.append(_issue("invalid_parent_edge", IssueSeverity.ERROR, "Parent edge crosses scope/order."))
            quoted_under_instruction = (
                node.amendment_role is AmendmentRole.QUOTED_PROVISION
                and parent.amendment_role is AmendmentRole.INSTRUCTION
            )
            markdown_heading_context_parent = bool(
                markdown_scopes
                and node.kind in {LegalNodeKind.SECTION, LegalNodeKind.SUBSECTION}
                and parent.kind is LegalNodeKind.UNKNOWN
                and "unclassified_heading" in parent.flags
            )
            if (
                parent.kind not in _allowed_parent_kinds(node)
                and not quoted_under_instruction
                and not markdown_heading_context_parent
            ):
                issues.append(_issue("invalid_parent_type", IssueSeverity.ERROR, "Parent type is invalid."))
        if _has_cycle(node_map):
            issues.append(_issue("ast_cycle_detected", IssueSeverity.ERROR, "AST contains a cycle."))
        for node in document.nodes:
            start, end = node.canonical_text_span
            if document.canonical_text[start:end] != node.raw_text:
                issues.append(
                    _issue("source_alignment_unavailable", IssueSeverity.ERROR, "Canonical source span mismatches node text.")
                )
        coverage = len(observed & expected) / len(expected) if expected else 1.0
        normalized_issues = _deduplicate_issues(issues)
        status = (
            ParserStatus.REJECTED
            if any(issue.severity is IssueSeverity.ERROR for issue in normalized_issues)
            else ParserStatus.NEEDS_REVIEW
            if any(issue.severity is IssueSeverity.WARNING for issue in normalized_issues)
            else ParserStatus.ACCEPTED_FOR_CHUNKING
        )
        artifact_payload = {
            "source": document.source.model_dump(mode="json"),
            "parser_version": document.parser_version,
            "serializer_version": document.serializer_version,
            "canonical_text_sha256": document.canonical_text_sha256,
            "blocks": [block.model_dump(mode="json") for block in document.blocks],
            "nodes": [node.model_dump(mode="json") for node in document.nodes],
            "issues": [issue.model_dump(mode="json") for issue in normalized_issues],
        }
        if isinstance(document, ParsedMarkdownLegalDocument):
            artifact_payload["document_metadata"] = document.document_metadata
            artifact_payload["version_links"] = document.version_links
            artifact_payload["scopes"] = [scope.model_dump(mode="json") for scope in document.scopes]
            artifact_payload["amendment_resolutions"] = [
                item.model_dump(mode="json") for item in document.amendment_resolutions
            ]
            artifact_payload["node_eligibility"] = [
                item.model_dump(mode="json") for item in document.node_eligibility
            ]
        return document.model_copy(
            update={
                "status": status,
                "issues": normalized_issues,
                "integrity": IntegrityReport(
                    missing_block_indices=missing,
                    duplicate_block_indices=duplicates,
                    source_coverage_ratio=coverage,
                    deterministic_artifact_sha256=_stable_hash(artifact_payload),
                ),
            }
        )


class DraftAnnotationExporter:
    """Exports parser observations as draft templates, never approved gold labels."""

    def export(self, document: ParsedLegalDocument) -> GoldAnnotation:
        node_to_gold_id = {node.node_id: f"g-{index:04d}" for index, node in enumerate(document.nodes, 1)}
        return GoldAnnotation(
            document_id=document.source.document_id,
            source_sha256=document.source.raw_html_sha256,
            annotator="PENDING_HUMAN",
            review_status=AnnotationReviewStatus.DRAFT,
            nodes=[
                GoldAnnotationNode(
                    gold_node_id=node_to_gold_id[node.node_id],
                    kind=_node_category(node),
                    label=node.label_raw,
                    scope_id=node.scope_id,
                    parent_gold_node_id=node_to_gold_id.get(node.parent_id) if node.parent_id else None,
                    source_block_indices=node.source_block_indices,
                    source_text=node.raw_text,
                    quoted=node.amendment_role is AmendmentRole.QUOTED_PROVISION,
                    notes="Generated draft: human review required before metrics are authoritative.",
                )
                for node in document.nodes
            ],
        )


class AnnotationEvaluator:
    """Source-anchored evaluator that refuses authoritative metrics for draft gold."""

    def evaluate(
        self, predictions: Sequence[ParsedLegalDocument], annotations: Sequence[GoldAnnotation]
    ) -> EvaluationReport:
        by_document_id = {prediction.source.document_id: prediction for prediction in predictions}
        reports = [self._evaluate_document(by_document_id.get(annotation.document_id), annotation) for annotation in annotations]
        authoritative = [report for report in reports if report.authoritative_metrics_available]
        aggregate: dict[str, object] = {}
        if authoritative:
            aggregate = {
                "reviewed_document_count": len(authoritative),
                "mean_source_coverage_ratio": sum(
                    report.source_coverage_ratio for report in authoritative
                )
                / len(authoritative),
                "matched_node_count": sum(report.matched_node_count for report in authoritative),
            }
        return EvaluationReport(
            evaluator_version=EVALUATOR_VERSION,
            documents=reports,
            authoritative_metrics_available=bool(authoritative),
            aggregate_metrics=aggregate,
        )

    def _evaluate_document(
        self, prediction: ParsedLegalDocument | None, annotation: GoldAnnotation
    ) -> EvaluationDocumentReport:
        issues: list[ParserIssue] = []
        if prediction is None:
            issues.append(_issue("prediction_missing", IssueSeverity.ERROR, "Prediction document is missing."))
            return EvaluationDocumentReport(
                document_id=annotation.document_id,
                annotation_review_status=annotation.review_status,
                authoritative_metrics_available=False,
                source_coverage_ratio=0,
                matched_node_count=0,
                prediction_node_count=0,
                gold_node_count=len(annotation.nodes),
                issues=issues,
            )
        if prediction.source.raw_html_sha256 != annotation.source_sha256:
            issues.append(_issue("annotation_source_hash_mismatch", IssueSeverity.ERROR, "Annotation source differs."))
        if annotation.review_status is not AnnotationReviewStatus.APPROVED:
            issues.append(
                _issue(
                    "draft_annotation_not_authoritative",
                    IssueSeverity.INFO,
                    "Draft annotation cannot produce authoritative accuracy metrics.",
                )
            )
            return EvaluationDocumentReport(
                document_id=annotation.document_id,
                annotation_review_status=annotation.review_status,
                authoritative_metrics_available=False,
                source_coverage_ratio=prediction.integrity.source_coverage_ratio,
                matched_node_count=0,
                prediction_node_count=len(prediction.nodes),
                gold_node_count=len(annotation.nodes),
                issues=issues,
            )
        if any(issue.severity is IssueSeverity.ERROR for issue in issues):
            return EvaluationDocumentReport(
                document_id=annotation.document_id,
                annotation_review_status=annotation.review_status,
                authoritative_metrics_available=False,
                source_coverage_ratio=prediction.integrity.source_coverage_ratio,
                matched_node_count=0,
                prediction_node_count=len(prediction.nodes),
                gold_node_count=len(annotation.nodes),
                issues=issues,
            )

        matches = _match_source_anchored_nodes(prediction.nodes, annotation.nodes)
        matched_predictions = set(matches.values())
        categories = sorted(
            {_node_category(node) for node in prediction.nodes} | {node.kind for node in annotation.nodes}
        )
        classification: dict[str, dict[str, float | int]] = {}
        for category in categories:
            gold_count = sum(node.kind == category for node in annotation.nodes)
            prediction_count = sum(_node_category(node) == category for node in prediction.nodes)
            correct = sum(
                annotation_node.kind == category
                and _node_category(prediction.nodes[prediction_index]) == category
                for annotation_index, prediction_index in matches.items()
                for annotation_node in [annotation.nodes[annotation_index]]
            )
            precision = correct / prediction_count if prediction_count else 0.0
            recall = correct / gold_count if gold_count else 0.0
            f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
            classification[category] = {
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "correct": correct,
                "prediction_count": prediction_count,
                "gold_count": gold_count,
            }

        gold_to_prediction_id = {
            annotation.nodes[annotation_index].gold_node_id: prediction.nodes[prediction_index].node_id
            for annotation_index, prediction_index in matches.items()
        }
        parent_total = 0
        parent_correct = 0
        scope_total = 0
        scope_correct = 0
        for annotation_index, prediction_index in matches.items():
            gold = annotation.nodes[annotation_index]
            predicted = prediction.nodes[prediction_index]
            if gold.parent_gold_node_id is not None:
                parent_total += 1
                if predicted.parent_id == gold_to_prediction_id.get(gold.parent_gold_node_id):
                    parent_correct += 1
            if gold.scope_id is not None:
                scope_total += 1
                if predicted.scope_id == gold.scope_id:
                    scope_correct += 1
        metrics = {
            "node_classification": classification,
            "parent_accuracy": parent_correct / parent_total if parent_total else None,
            "scope_accuracy": scope_correct / scope_total if scope_total else None,
            "unmatched_prediction_count": len(prediction.nodes) - len(matched_predictions),
            "unmatched_gold_count": len(annotation.nodes) - len(matches),
        }
        return EvaluationDocumentReport(
            document_id=annotation.document_id,
            annotation_review_status=annotation.review_status,
            authoritative_metrics_available=True,
            source_coverage_ratio=prediction.integrity.source_coverage_ratio,
            matched_node_count=len(matches),
            prediction_node_count=len(prediction.nodes),
            gold_node_count=len(annotation.nodes),
            issues=issues,
            metrics=metrics,
        )


def iter_fixture_sources(directory: Path) -> list[LegalHtmlSource]:
    """Load local fixture HTML without following paths outside the approved directory."""

    root = directory.resolve(strict=True)
    sources: list[LegalHtmlSource] = []
    for path in sorted(root.glob("*.htm*")):
        resolved = path.resolve(strict=True)
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError("Fixture path escapes the approved directory.") from exc
        if path.is_symlink():
            raise ValueError("Symlinked fixture files are not supported.")
        sources.append(
            LegalHtmlSource(document_id=path.stem, raw_html=resolved.read_bytes(), origin="local_fixture")
        )
    return sources


def write_json_artifact(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(mode="json")  # type: ignore[union-attr]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def render_evaluation_markdown(report: EvaluationReport) -> str:
    lines = ["# Legal Parser Evaluation Report", "", f"Evaluator: `{report.evaluator_version}`", ""]
    if not report.authoritative_metrics_available:
        lines.extend(
            [
                "> No authoritative accuracy is reported: no approved human gold annotation was supplied.",
                "",
            ]
        )
    lines.extend(["| Document | Gold status | Authoritative metrics | Coverage | Issues |", "| --- | --- | --- | ---: | --- |"])
    for document in report.documents:
        issue_codes = ", ".join(issue.code for issue in document.issues) or "none"
        lines.append(
            f"| {document.document_id} | {document.annotation_review_status.value} | "
            f"{document.authoritative_metrics_available} | {document.source_coverage_ratio:.3f} | {issue_codes} |"
        )
    return "\n".join(lines) + "\n"


def _positive_int(value: object) -> int:
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        return 1
    return parsed if parsed > 0 else 1


def _allowed_parent_kinds(node: LegalNode) -> set[LegalNodeKind]:
    if node.kind is LegalNodeKind.ARTICLE:
        return {
            LegalNodeKind.PART,
            LegalNodeKind.CHAPTER,
            LegalNodeKind.SECTION,
            LegalNodeKind.SUBSECTION,
            LegalNodeKind.APPENDIX,
            LegalNodeKind.UNKNOWN,
        }
    if node.kind is LegalNodeKind.CLAUSE:
        return {LegalNodeKind.ARTICLE, LegalNodeKind.UNKNOWN}
    if node.kind is LegalNodeKind.POINT:
        return {LegalNodeKind.CLAUSE, LegalNodeKind.UNKNOWN}
    if node.kind in {LegalNodeKind.CHAPTER, LegalNodeKind.SECTION, LegalNodeKind.SUBSECTION}:
        return {LegalNodeKind.PART, LegalNodeKind.CHAPTER, LegalNodeKind.SECTION, LegalNodeKind.APPENDIX}
    return set(LegalNodeKind)


def _has_cycle(nodes: dict[str, LegalNode]) -> bool:
    state: dict[str, int] = {}

    def visit(node_id: str) -> bool:
        current = state.get(node_id, 0)
        if current == 1:
            return True
        if current == 2:
            return False
        state[node_id] = 1
        parent_id = nodes[node_id].parent_id
        if parent_id in nodes and visit(parent_id):
            return True
        state[node_id] = 2
        return False

    return any(visit(node_id) for node_id in nodes)


def _deduplicate_issues(issues: Sequence[ParserIssue]) -> list[ParserIssue]:
    unique: dict[tuple[str, IssueSeverity, int | None, str], ParserIssue] = {}
    for issue in issues:
        unique[(issue.code, issue.severity, issue.block_index, issue.message)] = issue
    return [unique[key] for key in sorted(unique, key=lambda item: (item[2] is None, item[2], item[0]))]


def _match_source_anchored_nodes(
    predictions: Sequence[LegalNode], gold_nodes: Sequence[GoldAnnotationNode]
) -> dict[int, int]:
    available: set[int] = set(range(len(predictions)))
    matches: dict[int, int] = {}
    for gold_index, gold in enumerate(gold_nodes):
        candidates = [
            prediction_index
            for prediction_index in sorted(available)
            if set(predictions[prediction_index].source_block_indices) == set(gold.source_block_indices)
            and _node_category(predictions[prediction_index]) == gold.kind
        ]
        if gold.scope_id is not None:
            candidates = [
                prediction_index
                for prediction_index in candidates
                if predictions[prediction_index].scope_id == gold.scope_id
            ]
        if candidates:
            prediction_index = candidates[0]
            matches[gold_index] = prediction_index
            available.remove(prediction_index)
    return matches
