"""Deterministic, source-preserving parser for the checked-in legal Markdown corpus."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from app.schemas.legal_markdown_parser import (
    AmendmentTargetResolution,
    MarkdownCorpusParseReport,
    MarkdownLegalScope,
    MarkdownNodeEligibility,
    MarkdownSourceProvenance,
    ParsedMarkdownLegalDocument,
)
from app.schemas.legal_parser import (
    AmendmentRole,
    BaseBlockKind,
    IntegrityReport,
    IssueSeverity,
    LegalNode,
    LegalNodeKind,
    ParserIssue,
    ParserStatus,
    SourceBlock,
    TableCell,
    TableRow,
)
from app.services.legal_parser import (
    APPENDIX_RE,
    ARTICLE_RE,
    CHAPTER_RE,
    CLAUSE_RE,
    PART_RE,
    POINT_RE,
    SECTION_RE,
    SUBSECTION_RE,
    LegalStructureValidator,
)

PARSER_VERSION = "legal-markdown-parser-v0.2.6"
SERIALIZER_VERSION = "legal-markdown-source-blocks-v2"
FRONTMATTER_RE = re.compile(r"\A---\r?\n(?P<meta>.*?)\r?\n---\r?\n(?P<body>.*)\Z", re.DOTALL)
AMENDMENT_ACTION_RE = re.compile(r"\b(sửa đổi|bổ sung|thay thế|bãi bỏ)\b", re.IGNORECASE)
AMENDMENT_TARGET_RE = re.compile(r"\b(Điều|Khoản|Điểm|Phụ lục|Mẫu)\b", re.IGNORECASE)
INSTRUCTION_LEAD_RE = re.compile(
    r"^\s*(?:(?:\d{1,3}[.)]|[a-zđ]\))\s+)?(?:sửa đổi|bổ sung|thay thế|bãi bỏ)\b.*"
    r"(?:như sau\s*:?|được\s+(?:sửa đổi|bổ sung|thay thế)|bãi bỏ\s+.+)$",
    re.IGNORECASE | re.DOTALL,
)
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
MARKDOWN_PART_RE = re.compile(
    r"^(Phần\s+thứ\s+(?:nhất|hai|ba|tư|năm|sáu|bảy|tám|chín|mười)|Phần\s+[IVXLCDM]+)\b\.?\s*(.*)$",
    re.IGNORECASE,
)
NUMBERED_TITLE_RE = re.compile(r"^\d{1,3}[.)]\s+(.+)$", re.DOTALL)
APPENDIX_LIST_RE = re.compile(r"^\d{1,3}[.)]\s+.+", re.DOTALL)
COMPOSITE_MUC_HEADING_RE = re.compile(
    r"^(?P<title>.+?)\s+Mục(?:\s+(?P<number>\d+)[.)]?)?\.?$", re.IGNORECASE,
)


def _instruction_target_evidence(text: str, legal_context: bool) -> str:
    """Classify the object of an action, not incidental legal citations or its own Article label."""
    subject = re.sub(r"^(?:\d+[.)]|[a-zđ]\))\s+", "", text, flags=re.I)
    subject = re.sub(
        r"^(?:(?:sửa đổi|bổ sung|thay thế|bãi bỏ|hủy bỏ)[,\s]*)+", "", subject, flags=re.I,
    )
    if re.match(
        r"^(?:(?:điều|khoản|điểm)\s+\w+\s+(?:của\s+)?)?(?:hợp đồng|di chúc|đề nghị)\b",
        subject, re.I,
    ):
        return "civil"
    # A citation introduced by 'theo' does not by itself identify the amended object.
    target = re.split(r"\btheo\b", subject, maxsplit=1, flags=re.I)[0]
    if re.search(
        r"\b(?:điều|khoản)\s+\d|\bđiểm\s+[a-zđ]\b|"
        r"\b(?:bộ luật|luật|nghị định|thông tư|phụ lục|biểu mẫu)\b", target, re.I,
    ):
        return "legal"
    if legal_context and re.search(r"\b(?:cụm từ|nội dung|quy định|tên điều|đoạn)\b", target, re.I):
        return "legal"
    return "unresolved"


class MarkdownParseError(ValueError):
    """The Markdown source/frontmatter cannot be safely interpreted."""


class _UniqueKeySafeLoader(yaml.SafeLoader):
    pass


def _construct_mapping(loader: _UniqueKeySafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise MarkdownParseError(f"duplicate YAML metadata key: {key}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeySafeLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _metadata_value(value: Any) -> Any:
    """Keep YAML values JSON-compatible without rewriting their meaning."""
    if isinstance(value, dict):
        return {str(key): _metadata_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_metadata_value(item) for item in value]
    if hasattr(value, "isoformat") and not isinstance(value, str):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise MarkdownParseError("YAML metadata contains a non-JSON value")


def _parse_frontmatter(raw_markdown: bytes) -> tuple[dict[str, Any], str]:
    try:
        markdown = raw_markdown.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MarkdownParseError("Markdown source is not valid UTF-8") from exc
    match = FRONTMATTER_RE.match(markdown)
    if not match:
        raise MarkdownParseError("Markdown frontmatter is missing or malformed")
    try:
        metadata = yaml.load(match.group("meta"), Loader=_UniqueKeySafeLoader)
    except MarkdownParseError:
        raise
    except yaml.YAMLError as exc:
        raise MarkdownParseError("Markdown YAML frontmatter is invalid") from exc
    if not isinstance(metadata, dict):
        raise MarkdownParseError("Markdown frontmatter must be a YAML mapping")
    return _metadata_value(metadata), match.group("body")


def _split_blocks(body: str) -> list[tuple[str, int, int, int, int]]:
    """Return non-empty Markdown paragraphs with body offsets and line locations."""
    blocks: list[tuple[str, int, int, int, int]] = []
    cursor = 0
    line_number = 1
    start: int | None = None
    start_line = 1
    parts: list[str] = []
    previous_was_table = False
    previous_was_heading = False

    def flush(end_line: int) -> None:
        nonlocal start, parts
        if start is None:
            return
        raw = "".join(parts).rstrip("\r\n")
        blocks.append((raw, start, start + len(raw), start_line, end_line))
        start, parts = None, []

    for line in body.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        if content.strip():
            is_table_line = content.lstrip().startswith("|")
            is_heading_line = bool(re.match(r"^\s*#{1,6}\s+", content))
            is_list_item = bool(re.match(r"^\s*[-+*]\s+", content))
            is_boundary = (
                is_heading_line
                or is_list_item
                or _classify(content)[0] in {"chapter", "section", "subsection", "appendix", "article", "clause", "point"}
                or is_table_line
            )
            if start is not None and (is_boundary or previous_was_heading) and not (is_table_line and previous_was_table):
                flush(line_number - 1)
            if start is None:
                start = cursor
                start_line = line_number
            parts.append(line)
            previous_was_table = is_table_line
            previous_was_heading = is_heading_line
        elif start is not None:
            flush(line_number - 1)
            previous_was_table = False
            previous_was_heading = False
        cursor += len(line)
        line_number += 1
    if start is not None:
        flush(line_number - 1)
    return blocks


def _lexical_text(text: str) -> str:
    value = re.sub(r"^\s*#{1,6}\s+", "", text, count=1)
    value = re.sub(r"^\s*[-+*]\s+", "", value, count=1)
    value = re.sub(r"\*\*|__|(?<!\\)\*|(?<!\\)_", "", value)
    return value.strip()


def _heading_level(text: str) -> int | None:
    match = re.match(r"^\s*(#{1,6})\s+", text)
    return len(match.group(1)) if match else None


def _classify(text: str) -> tuple[str, str | None, str | None]:
    lexical = _lexical_text(text).lstrip("“”\"' ")
    level = _heading_level(text)
    for kind, pattern in (
        ("part", MARKDOWN_PART_RE),
        ("part", PART_RE),
        ("chapter", CHAPTER_RE),
        ("section", SECTION_RE),
        ("subsection", SUBSECTION_RE),
        ("appendix", APPENDIX_RE),
        ("article", ARTICLE_RE),
        ("point", POINT_RE),
        ("clause", CLAUSE_RE),
    ):
        if kind in {"part", "chapter", "section", "subsection"} and level is None:
            continue
        match = pattern.match(lexical)
        if match:
            return kind, match.group(1), (match.group(2) or None) if match.lastindex and match.lastindex > 1 else None
    return "unknown", None, None


def _node_kind(kind: str) -> LegalNodeKind:
    return {
        "part": LegalNodeKind.PART,
        "chapter": LegalNodeKind.CHAPTER,
        "section": LegalNodeKind.SECTION,
        "subsection": LegalNodeKind.SUBSECTION,
        "appendix": LegalNodeKind.APPENDIX,
        "article": LegalNodeKind.ARTICLE,
        "clause": LegalNodeKind.CLAUSE,
        "point": LegalNodeKind.POINT,
    }.get(kind, LegalNodeKind.UNKNOWN)


def _table_rows(text: str) -> list[TableRow] | None:
    lines = text.splitlines()
    if len(lines) < 2 or not lines[0].lstrip().startswith("|") or not TABLE_SEPARATOR_RE.match(lines[1]):
        return None
    rows: list[TableRow] = []
    for line_index, line in enumerate(lines):
        if line_index == 1:
            continue
        values = [cell.strip() for cell in line.strip().strip("|").split("|")]
        cells = [
            TableCell(
                text=value.replace("\\|", "|"),
                row_index=len(rows),
                column_index=column,
                rowspan=1,
                colspan=1,
                is_header=line_index == 0,
            )
            for column, value in enumerate(values)
        ]
        rows.append(TableRow(row_index=len(rows), cells=cells))
    return rows


def _link_for_document(links: list[dict[str, Any]], number: str) -> list[dict[str, Any]]:
    return [
        {"policy": "bundle_amendment_wins", **link}
        for link in links
        if str(link.get("base_document")) == number or str(link.get("amendment_document")) == number
    ]


class LegalMarkdownParser:
    """Parse only source documents gated by ``ingest: true``; never consolidate law."""

    def parse_file(
        self,
        path: Path,
        *,
        version_links: list[dict[str, Any]] | None = None,
        corpus_root: Path | None = None,
        corpus_document_numbers: set[str] | None = None,
    ) -> ParsedMarkdownLegalDocument | None:
        resolved = path.resolve()
        raw = resolved.read_bytes()
        relative_to = corpus_root.resolve() if corpus_root is not None else Path.cwd().resolve()
        try:
            relative_path = resolved.relative_to(relative_to).as_posix()
        except ValueError:
            relative_path = resolved.name
        metadata, _body = _parse_frontmatter(raw)
        document_id = str(metadata.get("document_id") or metadata.get("document_number") or resolved.stem)
        return self.parse_text(
            raw,
            document_id=document_id,
            source_path=relative_path,
            metadata=metadata,
            version_links=version_links,
            corpus_document_numbers=corpus_document_numbers,
        )

    def parse_text(
        self,
        raw_markdown: bytes,
        *,
        document_id: str,
        source_path: str,
        metadata: dict[str, Any] | None = None,
        version_links: list[dict[str, Any]] | None = None,
        corpus_document_numbers: set[str] | None = None,
    ) -> ParsedMarkdownLegalDocument | None:
        parsed_metadata, body = _parse_frontmatter(raw_markdown)
        if metadata is not None and metadata != parsed_metadata:
            raise MarkdownParseError("provided metadata does not match source frontmatter")
        metadata = parsed_metadata
        if metadata.get("ingest") is False:
            return None
        if metadata.get("ingest") is not True:
            raise MarkdownParseError("ingest must be YAML boolean true or false")
        if not str(metadata.get("document_number", "")).strip():
            raise MarkdownParseError("ingested document is missing document_number")
        if not body.strip():
            raise MarkdownParseError("ingested Markdown document has an empty body")

        document_id = str(metadata.get("document_id") or metadata["document_number"] or document_id)
        raw_hash = hashlib.sha256(raw_markdown).hexdigest()
        canonical_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        links = version_links or []
        relevant_links = _link_for_document(links, str(metadata["document_number"]))
        blocks: list[SourceBlock] = []
        for index, (text, start, end, line_start, line_end) in enumerate(_split_blocks(body)):
            rows = _table_rows(text)
            blocks.append(
                SourceBlock(
                    block_index=index,
                    kind=BaseBlockKind.TABLE if rows is not None else BaseBlockKind.TEXT,
                    text=text,
                    source_dom_path=f"markdown:line:{line_start}-{line_end}",
                    canonical_text_span=(start, end),
                    table_rows=rows,
                )
            )
        nodes, issues, scopes = self._build_nodes(document_id, blocks, metadata, relevant_links, raw_hash)
        resolutions = self._resolve_amendment_targets(
            nodes, relevant_links, str(metadata["document_number"]),
        )
        corpus_numbers = corpus_document_numbers or {str(metadata["document_number"])}
        resolutions = [
            self._classify_target_evidence(item, nodes, corpus_numbers)
            for item in resolutions
        ]
        resolved_ids = {
            item.instruction_node_id for item in resolutions if item.status == "RESOLVED_ARTICLE"
        }
        if resolved_ids:
            issues = [
                issue for issue in issues
                if not (issue.code == "amendment_instruction_target_unverified" and issue.node_id in resolved_ids)
            ]
        parsed = ParsedMarkdownLegalDocument(
            source=MarkdownSourceProvenance(
                document_id=document_id,
                source_sha256=raw_hash,
                source_path=source_path,
            ),
            document_metadata=metadata,
            parser_version=PARSER_VERSION,
            serializer_version=SERIALIZER_VERSION,
            canonical_text=body,
            canonical_text_sha256=canonical_hash,
            status=ParserStatus.NEEDS_REVIEW,
            blocks=blocks,
            nodes=nodes,
            scopes=scopes,
            issues=issues,
            integrity=IntegrityReport(
                source_coverage_ratio=0,
                deterministic_artifact_sha256="0" * 64,
            ),
            version_links=relevant_links,
            amendment_resolutions=resolutions,
            node_eligibility=self._node_eligibility(nodes, resolutions, metadata),
        )
        return LegalStructureValidator().validate(parsed)  # type: ignore[arg-type,return-value]

    def parse_corpus(self, corpus_root: Path) -> MarkdownCorpusParseReport:
        root = corpus_root.resolve()
        source_root = root / "source"
        if not source_root.is_dir():
            raise MarkdownParseError("corpus source/ directory does not exist")
        links_path = root / "version-links.json"
        try:
            links_payload = json.loads(links_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MarkdownParseError("version-links.json is missing or invalid") from exc
        if links_payload.get("policy") != "bundle_amendment_wins" or not isinstance(
            links_payload.get("links"), list
        ):
            raise MarkdownParseError("version-links.json does not match corpus policy")

        paths = sorted(source_root.glob("*.md"))
        corpus_document_numbers: set[str] = set()
        for path in paths:
            metadata, _ = _parse_frontmatter(path.read_bytes())
            if metadata.get("ingest") is True and metadata.get("document_number"):
                corpus_document_numbers.add(str(metadata["document_number"]))
        documents: list[ParsedMarkdownLegalDocument] = []
        skipped_paths: list[str] = []
        for path in paths:
            document = self.parse_file(
                path,
                version_links=links_payload["links"],
                corpus_root=root,
                corpus_document_numbers=corpus_document_numbers,
            )
            if document is None:
                skipped_paths.append(path.relative_to(root).as_posix())
            else:
                documents.append(document)

        return MarkdownCorpusParseReport(
            parser_version=PARSER_VERSION,
            source_documents_discovered=len(paths),
            documents_parsed=len(documents),
            documents_skipped=len(skipped_paths),
            documents=documents,
            skipped_paths=skipped_paths,
            status_counts=dict(Counter(document.status.value for document in documents)),
            node_type_counts=dict(
                Counter(node.kind.value for document in documents for node in document.nodes)
            ),
            issue_code_counts=dict(
                Counter(issue.code for document in documents for issue in document.issues)
            ),
        )

    @staticmethod
    def _classify_target_evidence(
        resolution: AmendmentTargetResolution,
        nodes: list[LegalNode],
        corpus_document_numbers: set[str],
    ) -> AmendmentTargetResolution:
        node = next(item for item in nodes if item.node_id == resolution.instruction_node_id)
        expression = node.amendment_target_expression or node.raw_text
        document_refs = list(re.finditer(
            r"\b(?:Luật|Bộ luật|Nghị định|Thông tư|Quyết định)\s+số\s+([0-9]+/[^\s,;:()]+)",
            expression, re.IGNORECASE,
        ))
        explicit_targets = {match.group(1).rstrip(".") for match in document_refs}
        mapped_targets = set(resolution.target_documents)
        all_targets = mapped_targets | explicit_targets
        conflict = bool(mapped_targets and explicit_targets and not mapped_targets.intersection(explicit_targets))
        in_corpus = all_targets & corpus_document_numbers
        outside = all_targets - corpus_document_numbers
        detail = resolution.target_detail_status == "unverified"
        if conflict:
            classification = "UNRESOLVED"
        elif detail:
            classification = "PARTIALLY_RESOLVED"
        elif all_targets and in_corpus and not outside:
            classification = "TARGET_IN_CORPUS"
        elif all_targets and outside and not in_corpus and not mapped_targets:
            classification = "TARGET_OUTSIDE_CORPUS"
        elif all_targets and (in_corpus or outside):
            classification = "PARTIALLY_RESOLVED"
        else:
            classification = "UNRESOLVED"

        start, _ = node.canonical_text_span
        spans = [
            (start + node.raw_text.find(match.group(1)), start + node.raw_text.find(match.group(1)) + len(match.group(1)))
            for match in document_refs
            if node.raw_text.find(match.group(1)) >= 0
        ]
        evidence = list(resolution.mapping_sources)
        if document_refs:
            evidence.append("amendment_instruction_source_text")
        if all_targets:
            evidence.append("corpus_document_number_membership")
        return resolution.model_copy(update={
            "target_classification": classification,
            "target_reference_spans": spans,
            "classification_evidence": sorted(set(evidence)),
        })

    @staticmethod
    def _node_eligibility(
        nodes: list[LegalNode], resolutions: list[AmendmentTargetResolution], metadata: dict[str, Any],
    ) -> list[MarkdownNodeEligibility]:
        by_node = {item.instruction_node_id: item for item in resolutions}
        base_effect_unverified = bool(metadata.get("corpus_amended_by"))
        return [
            MarkdownNodeEligibility(
                node_id=node.node_id,
                structural_eligibility=(
                    "NEEDS_REVIEW" if "amendment_target_deferred_to_parent" in node.flags or (
                    node.node_id in by_node and
                    by_node[node.node_id].target_classification in {"UNRESOLVED", "PARTIALLY_RESOLVED"})
                    else "ELIGIBLE"
                ),
                legal_effect_verification=(
                    "UNVERIFIED" if node.amendment_role is not None or base_effect_unverified
                    else "NOT_APPLICABLE"
                ),
                retrieval_eligibility=(
                    "EXCLUDED_FROM_RETRIEVAL"
                    if node.amendment_role is not None or base_effect_unverified else "ELIGIBLE"
                ),
                reason_codes=(
                    ["INLINE_AMENDMENT_TARGET_UNVERIFIED"]
                    if "amendment_target_deferred_to_parent" in node.flags else
                    [by_node[node.node_id].target_classification]
                    if node.node_id in by_node else
                    ["AMENDMENT_EFFECT_UNVERIFIED"] if base_effect_unverified else []
                ),
            )
            for node in nodes
        ]

    @staticmethod
    def _resolve_amendment_targets(
        nodes: list[LegalNode], version_links: list[dict[str, Any]], amendment_document: str,
    ) -> list[AmendmentTargetResolution]:
        """Join explicit article mappings without inferring sub-article/legal status."""
        by_id = {node.node_id: node for node in nodes}
        results: list[AmendmentTargetResolution] = []
        for instruction in (node for node in nodes if node.amendment_role is AmendmentRole.INSTRUCTION):
            # Inline child directives retain their own text, but an ancestor Article map
            # does not prove their specific target. Keep them excluded pending review.
            if "amendment_target_deferred_to_parent" in instruction.flags:
                continue
            current = instruction if instruction.kind is LegalNodeKind.ARTICLE else (
                by_id.get(instruction.parent_id) if instruction.parent_id else None
            )
            seen: set[str] = set()
            while current and current.node_id not in seen and current.scope_id == instruction.scope_id:
                if current.kind is LegalNodeKind.ARTICLE and current.scope_id == "main":
                    break
                seen.add(current.node_id)
                current = by_id.get(current.parent_id) if current.parent_id else None
            article = current if current and current.kind is LegalNodeKind.ARTICLE and current.scope_id == "main" else None
            matches: list[tuple[int, int, dict[str, Any], dict[str, Any]]] = []
            if article and article.label_raw is not None:
                for link_index, link in enumerate(version_links):
                    if str(link.get("amendment_document")) != amendment_document:
                        continue
                    for item_index, item in enumerate(link.get("article_map", [])):
                        if str(item.get("amendment_article")) == article.label_raw:
                            matches.append((link_index, item_index, link, item))
            documents = sorted({str(item[2]["base_document"]) for item in matches if item[2].get("base_document")})
            articles = sorted({str(target) for item in matches for target in item[3].get("base_articles", [])})
            sources = [f"version-links.json#/links/{li}/article_map/{mi}" for li, mi, _, _ in matches]
            conflict = len(documents) > 1
            detail = bool(re.search(r"\b(?:khoản|điểm|đoạn|cụm từ|tên)\b", instruction.raw_text, re.I))
            expression = instruction.title_raw or instruction.raw_text
            expression = re.sub(r"^\s*#{1,6}\s*Điều\s+\d+[a-z]?\s*\.\s*", "", expression, flags=re.I)
            stated_articles = {
                match.group(1) for match in re.finditer(r"\bĐiều\s+(\d+[a-z]?)\b", expression, re.I)
                if not re.search(r"\b(?:sau|trước|tại|của)\s*$", expression[max(0, match.start() - 16):match.start()], re.I)
            }
            target_conflict = bool(stated_articles and set(articles) != stated_articles and not detail)
            fully_resolved = bool(matches and articles and not conflict and not target_conflict and not detail)
            results.append(AmendmentTargetResolution(
                instruction_node_id=instruction.node_id,
                status="UNRESOLVED" if not matches or conflict or target_conflict else "RESOLVED_ARTICLE" if fully_resolved else "PARTIALLY_RESOLVED",
                target_documents=documents,
                target_articles=articles,
                resolution_level="unresolved" if not matches or conflict or target_conflict else "document" if not articles else "document_article",
                mapping_sources=sources,
                source_instruction=instruction.raw_text,
                target_detail_status="unresolved" if not matches or conflict or target_conflict else "unverified" if detail else "not_stated",
            ))
        return results

    def _build_nodes(
        self,
        document_id: str,
        blocks: list[SourceBlock],
        metadata: dict[str, Any],
        version_links: list[dict[str, Any]],
        source_sha256: str,
    ) -> tuple[list[LegalNode], list[ParserIssue], list[MarkdownLegalScope]]:
        del version_links  # Links are provenance; they never resolve amendment targets.
        nodes: list[LegalNode] = []
        issues: list[ParserIssue] = []
        scopes = [MarkdownLegalScope(scope_id="main", scope_type="document", target_resolution_status="not_applicable")]
        scope_map = {"main": scopes[0]}
        chains: dict[str, dict[str, str | None]] = {}
        pending_heading: dict[str, str | None] = {"main": None}
        article_labels: dict[str, set[str]] = {}
        appendix_groups = metadata.get("chunking_strategy") == "appendix_groups"
        version_identity = hashlib.sha256(
            f"{PARSER_VERSION}|{document_id}|{metadata.get('document_number')}|{source_sha256}".encode()
        ).hexdigest()[:16]

        def chain_for(scope_id: str) -> dict[str, str | None]:
            return chains.setdefault(scope_id, {
                "part": None, "chapter": None, "section": None, "subsection": None,
                "article": None, "clause": None, "appendix": None,
            })

        def add_node(index: int, kind: LegalNodeKind, scope_id: str, *, label=None, title=None,
                     parent_id=None, flags=None, amendment_role=None, target=None) -> str:
            block = blocks[index]
            node_id = hashlib.sha256(
                f"{version_identity}|{scope_id}|{kind.value}|{index}".encode()
            ).hexdigest()[:24]
            node_id = f"mdlegal-{version_identity}-{node_id}"
            nodes.append(LegalNode(
                node_id=node_id, kind=kind, label_raw=label, title_raw=title,
                scope_id=scope_id, parent_id=parent_id, order=index,
                source_block_indices=[index], canonical_text_span=block.canonical_text_span,
                raw_text=block.text, flags=flags or [], amendment_role=amendment_role,
                amendment_target_expression=target,
            ))
            return node_id

        def issue(code: str, index: int, message: str, node_id: str | None = None) -> None:
            issues.append(ParserIssue(code=code, severity=IssueSeverity.WARNING,
                                      block_index=index, node_id=node_id, message=message))

        active_scope = "main"
        active_instruction: str | None = None
        active_instruction_order: int | None = None
        quote_close: str | None = None
        quote_open_index: int | None = None
        appendix_heading_stack: dict[str, list[tuple[int, str]]] = {}
        appendix_sequence_parent: dict[str, str | None] = {}
        appendix_sequence_last: dict[str, int | None] = {}
        appendix_list_item_parent: dict[str, str | None] = {}
        appendix_nested_parent: dict[str, str | None] = {}
        appendix_group_heading_nodes: dict[str, dict[str, str]] = {}

        for block in blocks:
            index, text = block.block_index, block.text
            level = _heading_level(text)
            lexical = _lexical_text(text)
            lexical_plain = lexical.lstrip("“”\"' ")
            detected, label, title = _classify(text)
            if level == 1:
                detected, label, title = "preamble", None, lexical

            # A closing delimiter is paired with the actual opener and may precede sentence punctuation.
            quote_closed = False
            mixed_quote_boundary_ambiguous = False
            if quote_close is not None:
                quote_match = re.search(re.escape(quote_close), lexical)
                quoted = True
                quote_closed = quote_match is not None
                if quote_closed and quote_match:
                    trailing = lexical[quote_match.end():]
                    if trailing.strip(" \t.,;:!?)]}”»\""):
                        mixed_quote_boundary_ambiguous = True
                        issue("mixed_quote_boundary", index, "Text follows the closing quote in the same block; boundary needs review.")
            else:
                quote_match = None
                opener = re.match(r"^\s*(“|«|\")", lexical)
                starts_quote = opener is not None
                quoted = bool(
                    starts_quote and active_instruction is not None and
                    active_instruction_order is not None and index - active_instruction_order <= 3
                )
                if quoted:
                    quote_close = {"“": "”", "«": "»", '"': '"'}[opener.group(1)]
                    quote_open_index = index
                    quote_match = re.search(re.escape(quote_close), lexical[opener.end():])
                    if quote_match:
                        close_index = lexical.find(quote_close, opener.end())
                        trailing = lexical[close_index + len(quote_close):]
                        if trailing.strip(" \t.,;:!?)]}”»\""):
                            mixed_quote_boundary_ambiguous = True
                            issue("mixed_quote_boundary", index, "Text follows the closing quote in the same block; boundary needs review.")
                        quote_closed = True
            if mixed_quote_boundary_ambiguous:
                # One source block cannot be split without breaking source ownership.
                # Keep it unresolved instead of assigning the outside-quote suffix to the quote.
                quoted = False

            marker = None
            if not quoted:
                if detected == "article" and re.match(r"^(?:sửa đổi|bổ sung|thay thế|bãi bỏ)\b", title or "", re.I):
                    marker = AmendmentRole.INSTRUCTION
                elif INSTRUCTION_LEAD_RE.match(lexical_plain) and AMENDMENT_TARGET_RE.search(lexical_plain):
                    marker = AmendmentRole.INSTRUCTION
                elif re.match(
                    r"^(?:Khoản|Điều|Điểm)\s+.+\s+được\s+(?:sửa đổi|bổ sung|thay thế).*như sau\s*:\s*$",
                    lexical_plain, re.I,
                ):
                    marker = AmendmentRole.INSTRUCTION
                elif re.match(r"^\s*(?:sửa đổi|bổ sung|thay thế|bãi bỏ)\b", lexical_plain, re.I) and AMENDMENT_TARGET_RE.search(lexical_plain):
                    marker = AmendmentRole.INSTRUCTION

            if marker is AmendmentRole.INSTRUCTION:
                article_id = chain_for(active_scope)["article"]
                parent_instruction = any(
                    n.node_id == article_id and n.amendment_role is AmendmentRole.INSTRUCTION
                    for n in nodes
                ) if detected != "article" else False
                document_context = (
                    metadata.get("document_role") == "amendment"
                    and bool(re.search(r"\b(?:luật|nghị định|thông tư)\b", str(metadata.get("title", "")), re.I))
                )
                evidence = _instruction_target_evidence(
                    title or "" if detected == "article" else lexical_plain,
                    parent_instruction or document_context,
                )
                if evidence != "legal":
                    marker = None
                    if evidence == "unresolved":
                        issue("amendment_instruction_context_unresolved", index,
                              "Action wording lacks a sufficiently evidenced legal target/context; no instruction role assigned.")

            if marker is AmendmentRole.INSTRUCTION:
                scope_id = active_scope
                chain = chain_for(scope_id)
                kind = _node_kind(detected) if detected in {"article", "clause"} else LegalNodeKind.UNKNOWN
                parent_id = (
                    self._structural_parent(detected, chain, pending_heading.get(scope_id))
                    if detected in {"article", "clause"}
                    else chain["clause"] or chain["article"] or pending_heading.get(scope_id)
                )
                # An amendment-bearing Chapter title remains heading context for
                # the following Articles; its instruction role is independent.
                heading_context = bool(
                    detected == "unknown" and level is not None and lexical_plain.isupper()
                    and nodes and nodes[-1].scope_id == scope_id
                    and nodes[-1].kind in {LegalNodeKind.PART, LegalNodeKind.CHAPTER, LegalNodeKind.SECTION}
                    and not nodes[-1].title_raw
                    and _heading_level(nodes[-1].raw_text) == level - 1
                )
                if heading_context:
                    parent_id = nodes[-1].node_id
                node_id = add_node(index, kind, scope_id, label=label, title=title,
                                   parent_id=parent_id, flags=["amendment_instruction"] + (["heading_context"] if heading_context else []),
                                   amendment_role=marker, target=text)
                if heading_context:
                    pending_heading[scope_id] = node_id
                if detected in {"article", "clause"}:
                    self._advance(chain, detected, node_id)
                active_instruction, active_instruction_order = node_id, index
                issue("amendment_instruction_target_unverified", index,
                      "Amendment instruction is retained; its target is not legally verified.", node_id)
                continue

            if not quoted:
                active_instruction = None
                active_instruction_order = None

            # Create a distinct quote scope linked only to the instruction evidenced by this quote.
            if quoted and active_instruction is not None and active_scope == "main":
                quote_scope_id = f"quote:{active_instruction}"
                if quote_scope_id not in scope_map:
                    scope = MarkdownLegalScope(
                        scope_id=quote_scope_id, scope_type="amendment_quote", parent_scope_id="main",
                        source_node_id=active_instruction, target_expression=next(
                            node.raw_text for node in nodes if node.node_id == active_instruction
                        ), target_resolution_status="unresolved",
                    )
                    scopes.append(scope)
                    scope_map[quote_scope_id] = scope
                else:
                    chains.pop(quote_scope_id, None)
                    pending_heading[quote_scope_id] = None
                active_scope = quote_scope_id

            if block.kind is BaseBlockKind.TABLE:
                chain = chain_for(active_scope)
                parent_id = chain["article"] or chain["appendix"]
                node_id = add_node(index, LegalNodeKind.TABLE, active_scope, parent_id=parent_id,
                                   amendment_role=AmendmentRole.QUOTED_PROVISION if quoted else None)
                issue("table_parse_uncertain", index, "Markdown table cells are retained; legal table interpretation needs review.", node_id)
                continue

            flags: list[str] = []
            if mixed_quote_boundary_ambiguous:
                detected, label, title = "unknown", None, None
                flags.append("mixed_quote_boundary_unresolved")
            if appendix_groups and level is not None and re.fullmatch(r"\d+(?:\.\d+)*", lexical_plain):
                label = lexical_plain
                if level == 3:
                    detected, label = "appendix", lexical_plain
                elif level == 4:
                    detected = "section"
                elif level == 5:
                    detected = "subsection"
                else:
                    detected = "unknown"
                    flags = ["unclassified_heading", "heading_context"]
            if appendix_groups and detected == "point" and level is None:
                detected = "unknown"

            chain = chain_for(active_scope)
            in_appendix = active_scope.startswith("appendix:") or chain["appendix"] is not None
            structured_appendix = in_appendix and not appendix_groups and not quoted
            numbered = NUMBERED_TITLE_RE.match(lexical_plain)
            appendix_parent_id: str | None = None
            appendix_number: int | None = None
            if structured_appendix and level is not None and detected not in {
                "part", "chapter", "section", "subsection", "appendix", "article",
            }:
                detected, flags = "unknown", [
                    "unclassified_heading", "heading_context", "appendix_heading",
                ]
                numbered_heading = re.match(r"^(\d+(?:\.\d+)*)[.)]?\s+", lexical_plain)
                if numbered_heading:
                    label = numbered_heading.group(1)
            elif structured_appendix and detected == "clause" and numbered:
                try:
                    appendix_number = int(label or "")
                except ValueError:
                    appendix_number = None
                previous = nodes[-1] if nodes and nodes[-1].scope_id == active_scope else None
                sequence_parent = appendix_sequence_parent.get(active_scope)
                sequence_last = appendix_sequence_last.get(active_scope)
                starts_list = bool(
                    appendix_number == 1
                    and previous
                    and previous.raw_text.rstrip().endswith(":")
                )
                continues_list = bool(
                    appendix_number is not None
                    and sequence_parent
                    and sequence_last is not None
                    and appendix_number == sequence_last + 1
                )
                if starts_list or continues_list:
                    detected, flags = "unknown", ["appendix_item"]
                    appendix_parent_id = previous.node_id if starts_list and previous else sequence_parent
                    if starts_list and appendix_parent_id:
                        appendix_sequence_parent[active_scope] = appendix_parent_id
                    appendix_sequence_last[active_scope] = appendix_number
                else:
                    detected, flags = "unknown", ["appendix_numbered_unresolved"]
                    issue("appendix_numbered_structure_unresolved", index,
                          "Numbered appendix content lacks an explicit lead-in or continuous list sequence.")
            elif structured_appendix and detected == "point":
                list_parent = appendix_list_item_parent.get(active_scope)
                if list_parent and re.match(r"^\s*[-+*]\s+", text):
                    detected, flags = "unknown", ["appendix_item"]
                    appendix_parent_id = list_parent
                else:
                    # Keep a legal Point label distinct when no appendix-list parent is evidenced.
                    pass
            elif structured_appendix and re.match(
                r"^(?:Nhóm\s+\d+\s*:|Ghi chú\s*:)", lexical_plain, re.IGNORECASE,
            ):
                heading_stack = appendix_heading_stack.get(active_scope, [])
                appendix_parent_id = heading_stack[-1][1] if heading_stack else chain["appendix"]
                detected, flags = "unknown", ["appendix_item"]
            elif structured_appendix and re.match(r"^\s*[-+*]\s+", text):
                nested_parent = appendix_nested_parent.get(active_scope)
                if nested_parent:
                    detected, flags = "unknown", ["appendix_item"]
                    appendix_parent_id = nested_parent
            elif detected == "clause" and numbered and numbered.group(1).strip() and numbered.group(1).strip().isupper():
                detected, flags = "unknown", ["numbered_heading"]

            if detected == "unknown" and level is not None and not flags:
                previous = nodes[-1] if nodes else None
                context_parent = self._structural_parent(
                    detected, chain, pending_heading.get(active_scope),
                )
                composite_muc = COMPOSITE_MUC_HEADING_RE.fullmatch(lexical_plain)
                following_numbered_heading = bool(
                    index + 1 < len(blocks)
                    and re.match(r"^\s*1[.)]\s+.+$", _lexical_text(blocks[index + 1].text))
                    and _lexical_text(blocks[index + 1].text).split(maxsplit=1)[-1].isupper()
                )
                composite_muc_context = bool(
                    composite_muc
                    and composite_muc.group("title").isupper()
                    and (
                        following_numbered_heading
                        or (
                            composite_muc.group("number") is not None
                            and lexical_plain.rstrip().endswith(".")
                        )
                    )
                    # In prose such as "các quy định về Mục 1", Mục is part of
                    # the heading text rather than a structural suffix.
                    and not re.search(
                        r"\b(?:về|theo|tại|trong|của|đến)\s+Mục\s+\d+\b",
                        lexical_plain,
                        re.IGNORECASE,
                    )
                )
                recognized_context = bool(
                    previous
                    and previous.kind in {
                        LegalNodeKind.PART, LegalNodeKind.CHAPTER,
                        LegalNodeKind.SECTION, LegalNodeKind.SUBSECTION,
                    }
                    and previous.order == index - 1
                    and previous.scope_id == active_scope
                    and previous.node_id == context_parent
                    and not previous.title_raw
                    and _heading_level(previous.raw_text) == level - 1
                    and "\n" not in text and "\r" not in text
                    and (
                        composite_muc_context
                        or (
                            lexical_plain.isupper()
                            and not re.search(
                                r"\b(?:PHẦN|CHƯƠNG|MỤC|ĐIỀU|KHOẢN|ĐIỂM)\s+(?:\d|[IVXLCDM]+\b)",
                                lexical_plain,
                            )
                        )
                    )
                    and not quoted
                )
                # Keep the legacy UNKNOWN heading-family flag for validator/DTO compatibility.
                # The explicit heading_context flag distinguishes recognized title context;
                # unresolved headings retain their warning and lack this flag.
                flags = ["unclassified_heading"]
                if recognized_context:
                    flags.append("heading_context")
                else:
                    issue("unclassified_markdown_heading", index, "Markdown heading is retained without a legal structural type.")

            # Appendix roots and appendix_groups have independent structural chains.
            if detected == "appendix" and not quoted:
                appendix_scope_id = f"appendix:{index}:{label or 'unnumbered'}"
                scopes.append(MarkdownLegalScope(
                    scope_id=appendix_scope_id, scope_type="appendix", parent_scope_id="main",
                    source_label=label or lexical_plain, target_resolution_status="not_applicable",
                ))
                scope_id = appendix_scope_id
                scope_map[scope_id] = scopes[-1]
                chain = chain_for(scope_id)
                if appendix_groups:
                    appendix_group_heading_nodes[scope_id] = {}
                appendix_heading_stack[scope_id] = []
                appendix_sequence_parent[scope_id] = None
                appendix_sequence_last[scope_id] = None
                appendix_list_item_parent[scope_id] = None
                appendix_nested_parent[scope_id] = None
                active_scope = scope_id
            else:
                scope_id = active_scope

            kind = LegalNodeKind.PREAMBLE if detected == "preamble" else _node_kind(detected)
            parent_id = self._structural_parent(detected, chain, pending_heading.get(scope_id))
            if appendix_groups and level is not None and label is not None:
                code_nodes = appendix_group_heading_nodes.get(scope_id, {})
                parent_code = label.rsplit(".", 1)[0] if "." in label else None
                if parent_code in code_nodes:
                    parent_id = code_nodes[parent_code]
            if structured_appendix:
                if "appendix_heading" in flags and level is not None:
                    heading_stack = appendix_heading_stack.setdefault(scope_id, [])
                    while heading_stack and heading_stack[-1][0] >= level:
                        heading_stack.pop()
                    appendix_parent_id = heading_stack[-1][1] if heading_stack else chain["appendix"]
                elif detected == "unknown" and not quoted:
                    heading_stack = appendix_heading_stack.get(scope_id, [])
                    if appendix_parent_id is None and heading_stack:
                        appendix_parent_id = heading_stack[-1][1]
                    elif appendix_parent_id is None:
                        appendix_parent_id = chain["appendix"]
                if appendix_parent_id is not None:
                    parent_id = appendix_parent_id
            if quoted and active_instruction is not None:
                if detected == "point" and chain["clause"] is None:
                    parent_id = active_instruction
                elif detected == "clause" and chain["article"] is None:
                    parent_id = active_instruction
                elif detected in {"article", "part", "chapter", "section", "subsection", "appendix"}:
                    parent_id = active_instruction

            if detected == "clause" and chain["article"] is None and not quoted:
                issue("orphan_clause", index, "Numbered clause has no detected Article parent.")
            if detected == "point" and chain["clause"] is None:
                if quoted and active_instruction is not None:
                    parent_id = active_instruction
                else:
                    parent_id = None
                    issue("orphan_point", index, "Point has no evidenced clause parent; retained as an orphan.")

            if detected == "article" and label is not None:
                labels = article_labels.setdefault(active_scope, set())
                if label in labels:
                    issue("duplicate_article_number_within_scope", index, "Article number repeats in this Markdown scope.")
                labels.add(label)

            role = AmendmentRole.QUOTED_PROVISION if quoted else None
            if not quoted and detected in {"clause", "point"} and parent_id:
                parent_node = next((item for item in nodes if item.node_id == parent_id), None)
                action_text = re.sub(r"^(?:\d+[.)]|[a-zđ]\))\s+", "", lexical_plain, flags=re.I)
                if (
                    parent_node is not None
                    and parent_node.scope_id == scope_id
                    and parent_node.amendment_role is AmendmentRole.INSTRUCTION
                    and AMENDMENT_ACTION_RE.match(action_text)
                    and AMENDMENT_TARGET_RE.search(action_text)
                    and _instruction_target_evidence(lexical_plain, True) == "legal"
                ):
                    role = AmendmentRole.INSTRUCTION
                    flags.append("amendment_target_deferred_to_parent")
            node_id = add_node(index, kind, scope_id, label=label, title=title, parent_id=parent_id,
                               flags=flags, amendment_role=role,
                               target=text if role is AmendmentRole.INSTRUCTION else None)
            if (
                appendix_groups
                and level is not None
                and label is not None
                and re.fullmatch(r"\d+(?:\.\d+)*", label)
            ):
                appendix_group_heading_nodes.setdefault(scope_id, {})[label] = node_id
            if detected == "appendix" and not quoted:
                if level is not None:
                    appendix_heading_stack[scope_id] = [(level, node_id)]
            elif structured_appendix:
                if "appendix_heading" in flags and level is not None:
                    appendix_heading_stack.setdefault(scope_id, []).append((level, node_id))
                    appendix_sequence_parent[scope_id] = None
                    appendix_sequence_last[scope_id] = None
                    numbered_heading = re.match(r"^\d+(?:\.\d+)*[.)]?\s+", lexical_plain)
                    appendix_list_item_parent[scope_id] = node_id if numbered_heading else None
                    appendix_nested_parent[scope_id] = node_id if lexical_plain.rstrip().endswith(":") else None
                elif "appendix_item" in flags:
                    is_numbered_item = bool(NUMBERED_TITLE_RE.match(lexical_plain))
                    is_point_item = bool(POINT_RE.match(lexical_plain))
                    if is_numbered_item:
                        appendix_list_item_parent[scope_id] = node_id if lexical_plain.rstrip().endswith(":") else None
                        appendix_nested_parent[scope_id] = None
                    elif is_point_item:
                        appendix_nested_parent[scope_id] = node_id if lexical_plain.rstrip().endswith(":") else None
                    elif appendix_nested_parent.get(scope_id) is None:
                        appendix_list_item_parent.setdefault(scope_id, None)
                elif detected == "unknown" and not level and not re.match(
                    r"^\s*[-+*]\s+", text,
                ) and text.rstrip().endswith(":"):
                    appendix_sequence_parent[scope_id] = node_id
                    appendix_sequence_last[scope_id] = None
                    appendix_list_item_parent[scope_id] = node_id
                    appendix_nested_parent[scope_id] = None
            if detected in {"part", "chapter", "section", "subsection", "article", "clause"}:
                self._advance(chain, detected, node_id)
                if detected in {"part", "chapter", "section", "subsection"}:
                    pending_heading[scope_id] = None
            elif detected == "appendix":
                chain["appendix"] = node_id
                chain.update({"section": None, "subsection": None, "article": None, "clause": None})
                pending_heading[scope_id] = None
            elif detected == "unknown" and level is not None:
                pending_heading[scope_id] = node_id

            if quote_closed:
                quote_close = None
                quote_open_index = None
                active_scope = "main"
                # Only an immediately following quote may reuse this instruction.
                active_instruction_order = index

        if quote_close is not None and quote_open_index is not None:
            issue("unclosed_amendment_quote", quote_open_index, "Amendment quote did not close in the source.")
        if not any(node.kind is LegalNodeKind.ARTICLE for node in nodes) and not appendix_groups:
            issue("no_article_detected", 0, "No Article heading was detected; source remains preserved for review.")
        return nodes, issues, scopes

    @staticmethod
    def _structural_parent(
        detected: str, chains: dict[str, str | None], pending_heading: str | None
    ) -> str | None:
        if detected == "part":
            return None
        if detected == "chapter":
            return chains["part"]
        if detected == "section":
            return pending_heading or chains["appendix"] or chains["chapter"] or chains["part"]
        if detected == "subsection":
            return pending_heading or chains["section"] or chains["appendix"] or chains["chapter"] or chains["part"]
        if detected == "appendix":
            return None
        if detected == "article":
            return chains["subsection"] or chains["section"] or pending_heading or chains["chapter"] or chains["part"]
        if detected == "clause":
            return chains["article"]
        if detected == "point":
            return chains["clause"]
        return chains["clause"] or chains["article"] or chains["subsection"] or chains["section"] or chains["appendix"] or chains["chapter"] or pending_heading or chains["part"]

    @staticmethod
    def _advance(chains: dict[str, str | None], detected: str, node_id: str) -> None:
        if detected == "part":
            chains.update({"part": node_id, "chapter": None, "section": None, "subsection": None, "article": None, "clause": None})
        elif detected == "chapter":
            chains.update({"chapter": node_id, "section": None, "subsection": None, "article": None, "clause": None})
        elif detected == "section":
            chains.update({"section": node_id, "subsection": None, "article": None, "clause": None})
        elif detected == "subsection":
            chains.update({"subsection": node_id, "article": None, "clause": None})
        elif detected == "article":
            chains.update({"article": node_id, "clause": None})
        elif detected == "clause":
            chains["clause"] = node_id
