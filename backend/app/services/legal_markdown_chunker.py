"""Markdown AST planning using shared chunk DTOs; no raw Markdown parsing."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable

from app.schemas.legal_chunker import (
    ChunkType,
    ChunkValidationStatus,
    EmbeddingEligibility,
    HierarchyEntry,
    MarkdownChunkingPolicy,
    MarkdownChunkingResult,
    MarkdownLegalChunk,
    ParentContext,
    SourceSpan,
)
from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.schemas.legal_parser import LegalNode
from app.services.legal_markdown_acceptance import evaluate_document

VERSION = "legal-markdown-chunker-v0.1.1"


def estimate_tokens(text: str) -> int:
    """UTF-8 bytes/4 estimate, explicitly not an embedding tokenizer."""
    return (len(text.encode("utf-8")) + 3) // 4


def chunk_markdown(
    document: ParsedMarkdownLegalDocument,
    *,
    corpus_revision: str,
    policy: MarkdownChunkingPolicy | None = None,
    token_counter: Callable[[str], int] = estimate_tokens,
    token_counter_id: str = "utf8-bytes-div4-estimate-v1",
) -> MarkdownChunkingResult:
    from app.services.legal_chunker import ChunkingError

    policy = policy or MarkdownChunkingPolicy()
    if not corpus_revision or not token_counter_id:
        raise ChunkingError(["REVISION_AND_COUNTER_ID_REQUIRED"])
    if (
        document.serializer_version != "legal-markdown-source-blocks-v2"
        or document.parser_version != "legal-markdown-parser-v0.2.6"
    ):
        raise ChunkingError(["UNSUPPORTED_INPUT_VERSION"])
    nodes = {n.node_id: n for n in document.nodes}
    # Guard cycles before evaluator traversal, including malformed issue-bearing cycles.
    for n in document.nodes:
        seen = set()
        current = n
        while current:
            if current.node_id in seen:
                raise ChunkingError(["PARENT_CYCLE"])
            seen.add(current.node_id)
            current = nodes.get(current.parent_id)
    if not document.blocks or not document.canonical_text.strip():
        raise ChunkingError(["EMPTY_SOURCE"])
    if len({s.scope_id for s in document.scopes}) != len(document.scopes):
        raise ChunkingError(["DUPLICATE_SCOPE"])
    if [b.block_index for b in document.blocks] != list(range(len(document.blocks))):
        raise ChunkingError(["BLOCK_ORDER"])
    previous_end = -1
    for b in document.blocks:
        start, end = b.canonical_text_span
        if start < previous_end or end < start or document.canonical_text[start:end] != b.text:
            raise ChunkingError(["BLOCK_SOURCE_FIDELITY"])
        previous_end = end
    if (
        hashlib.sha256(document.canonical_text.encode()).hexdigest()
        != document.canonical_text_sha256
    ):
        raise ChunkingError(["CANONICAL_HASH_MISMATCH"])
    decision = evaluate_document(document)
    if decision.document.structural_status != "STRUCTURAL_ACCEPTED":
        # A typed, source-owned table may be preserved offline without interpreting
        # its legal meaning. All other structural reasons still reject the input.
        table_only = set(decision.document.decision_reasons) == {"ISSUE:table_parse_uncertain"}
        table_issues = [i for i in document.issues if i.code == "table_parse_uncertain"]
        if (
            not table_only
            or not table_issues
            or any(
                i.node_id not in nodes
                or nodes[i.node_id].kind.value != "table"
                or not all(
                    document.blocks[b].table_rows for b in nodes[i.node_id].source_block_indices
                )
                for i in table_issues
            )
        ):
            raise ChunkingError(["STRUCTURAL_NEEDS_REVIEW"])
    scopes = {s.scope_id: s for s in document.scopes}
    blocks = {b.block_index: b for b in document.blocks}
    eligibility = {e.node_id: e for e in document.node_eligibility}
    if set(eligibility) != set(nodes) or len(eligibility) != len(document.node_eligibility):
        raise ChunkingError(["MISSING_OR_DUPLICATE_NODE_ELIGIBILITY"])

    def ancestors(n: LegalNode) -> list[LegalNode]:
        chain = []
        while n.parent_id:
            n = nodes[n.parent_id]
            chain.append(n)
        return list(reversed(chain))

    chains = {n.node_id: ancestors(n) for n in document.nodes}

    def subtree(root: LegalNode) -> list[LegalNode]:
        return [
            n
            for n in document.nodes
            if n.scope_id == root.scope_id
            and (
                n.node_id == root.node_id or root.node_id in {a.node_id for a in chains[n.node_id]}
            )
        ]

    def indexes(group: list[LegalNode]) -> list[int]:
        return sorted(i for n in group for i in n.source_block_indices)

    def text(group: list[LegalNode]) -> str:
        return "\n\n".join(blocks[i].text for i in indexes(group))

    def spans(group: list[LegalNode]) -> list[SourceSpan]:
        return [
            SourceSpan(
                block_index=i,
                start=blocks[i].canonical_text_span[0],
                end=blocks[i].canonical_text_span[1],
            )
            for i in indexes(group)
        ]

    def identity(kind: str, group: list[LegalNode]) -> str:
        payload = [
            VERSION,
            document.source.document_id,
            document.source.source_sha256,
            corpus_revision,
            policy.model_dump(),
            token_counter_id,
            kind,
            [(n.scope_id, n.node_id, n.canonical_text_span) for n in group],
        ]
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()

    def path(n: LegalNode) -> list[HierarchyEntry]:
        return [
            HierarchyEntry(
                node_id=a.node_id, node_type=a.kind.value, label=a.label_raw, title=a.title_raw
            )
            for a in chains[n.node_id]
        ]

    parents = []
    parent_by_article = {}
    for article in [n for n in document.nodes if n.kind.value == "article"]:
        group = subtree(article)
        parent = ParentContext(
            parent_context_id=identity("parent", group),
            document_id=document.source.document_id,
            scope_id=article.scope_id,
            article_node_id=article.node_id,
            source_node_ids=[n.node_id for n in group],
            source_text=text(group),
            source_block_indices=indexes(group),
            source_spans=spans(group),
            hierarchy_path=path(article),
            order=article.order,
            source_sha256=document.source.source_sha256,
            parser_version=document.parser_version,
            chunker_version=VERSION,
            validation_status=ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT,
        )
        parents.append(parent)
        parent_by_article[article.node_id] = parent

    groups = []
    claimed = set()

    def plan(root: LegalNode) -> None:
        group = [n for n in subtree(root) if n.node_id not in claimed]
        children = [
            n for n in group if n.parent_id == root.node_id and n.kind.value in {"clause", "point"}
        ]
        if token_counter(text(group)) > policy.soft_max_tokens and children:
            for child in children:
                plan(child)
            group = [n for n in group if n.node_id not in claimed]
        if group:
            groups.append(group)
            claimed.update(n.node_id for n in group)

    for article in [n for n in document.nodes if n.kind.value == "article"]:
        plan(article)
    for n in document.nodes:
        if n.node_id not in claimed:
            groups.append([n])
            claimed.add(n.node_id)

    chunks = []
    for group in sorted(groups, key=lambda g: g[0].order):
        first = group[0]
        lineage = [*chains[first.node_id], first]
        structural_lineage = [n for n in lineage if n.scope_id == first.scope_id]
        article = next(
            (
                n for n in reversed(structural_lineage) if n.kind.value == "article"
            ),
            None,
        )
        parent = parent_by_article.get(article.node_id) if article else None
        # Context references include all ancestor-owned text and Article residual units,
        # retaining shared conditions/exceptions without declaring a semantic dependency.
        context = {a.node_id: a for a in chains[first.node_id] if a.scope_id == first.scope_id}
        if article:
            for n in subtree(article):
                if n.parent_id == article.node_id and n.kind.value not in {
                    "clause",
                    "point",
                    "article",
                }:
                    context[n.node_id] = n
        for n in group:
            context.pop(n.node_id, None)
        context_nodes = sorted(context.values(), key=lambda n: n.order)
        roles = sorted({n.amendment_role.value for n in group if n.amendment_role})
        codes = []
        count = token_counter(text(group))
        if not isinstance(count, int) or count < 0:
            raise ChunkingError(["INVALID_TOKEN_COUNTER"])
        if count > policy.hard_max_tokens:
            codes.append("OVERSIZE_UNSPLITTABLE")
        elif count > policy.soft_max_tokens:
            codes.append("SOFT_LIMIT_EXCEEDED")
        if any(
            n.kind.value == "unknown"
            and not set(n.flags).intersection(
                {"heading_context", "appendix_list_item", "appendix_heading"}
            )
            for n in group
        ):
            codes.append("UNKNOWN_CONTEXT_REVIEW")
        if any(blocks[i].table_rows for i in indexes(group)):
            codes.append("TABLE_CONTEXT_REVIEW")
        if any(eligibility[n.node_id].structural_eligibility != "ELIGIBLE" for n in group):
            codes.append("PARSER_NODE_REVIEW")
        related = {a.node_id for a in lineage} | {n.node_id for n in group}
        amendment_context = []
        if scopes[first.scope_id].scope_type == "amendment_quote":
            instruction_id = scopes[first.scope_id].source_node_id
            if instruction_id not in nodes or nodes[instruction_id].scope_id == first.scope_id:
                codes.append("MISSING_AMENDMENT_SOURCE_CONTEXT")
            else:
                amendment_context = [instruction_id]
                related.update(a.node_id for a in chains[instruction_id])
                related.add(instruction_id)
        kind = (
            "quoted_provision"
            if "quoted_provision" in roles
            else "amendment_instruction"
            if "amendment_instruction" in roles
            else first.kind.value
        )
        if kind not in {t.value for t in ChunkType}:
            kind = "structural_context" if "heading_context" in first.flags else "unresolved"
        if any(eligibility[n.node_id].structural_eligibility != "ELIGIBLE" for n in context_nodes):
            codes.append("CONTEXT_DEPENDENCY_REVIEW")
        source_text = text(group)
        context_text = text(context_nodes)
        chunks.append(
            MarkdownLegalChunk(
                chunk_id=identity("child", group),
                parent_expansion_required=bool(parent),
                amendment_context_node_ids=amendment_context,
                context_only=(
                    text(group).strip().startswith("#")
                    and len(indexes(group)) == 1
                    and len(text(group).splitlines()) == 1
                ),
                document_id=document.source.document_id,
                scope_id=first.scope_id,
                scope_category=scopes[first.scope_id].scope_type,
                source_path=document.source.source_path,
                source_node_ids=[n.node_id for n in group],
                source_node_kinds=[n.kind.value for n in group],
                source_node_flags={n.node_id: n.flags for n in group},
                source_node_roles={
                    n.node_id: n.amendment_role.value if n.amendment_role else None for n in group
                },
                table_source_blocks=[blocks[i] for i in indexes(group) if blocks[i].table_rows],
                parent_node_id=first.parent_id,
                parent_context_id=parent.parent_context_id if parent else None,
                context_parent_ids=[a.node_id for a in chains[first.node_id]],
                chunk_type=kind,
                hierarchy_path=path(first),
                source_text=source_text,
                retrieval_context=context_text,
                retrieval_text="\n\n".join(filter(None, [context_text, source_text])),
                context_source_node_ids=[n.node_id for n in context_nodes],
                context_source_block_indices=indexes(context_nodes),
                context_source_spans=spans(context_nodes),
                source_block_indices=indexes(group),
                source_spans=spans(group),
                table_rows=[row for i in indexes(group) for row in (blocks[i].table_rows or [])],
                order=first.order,
                article_number=article.label_raw if article else None,
                clause_number=next(
                    (n.label_raw for n in reversed(structural_lineage) if n.kind.value == "clause"),
                    None,
                ),
                point_label=next(
                    (n.label_raw for n in reversed(structural_lineage) if n.kind.value == "point"),
                    None,
                ),
                amendment_role=roles[0] if len(roles) == 1 else None,
                amendment_roles=roles,
                amendment_target_expressions=[
                    n.amendment_target_expression for n in group if n.amendment_target_expression
                ],
                amendment_resolution_records=[
                    r.model_dump(mode="json")
                    for r in document.amendment_resolutions
                    if r.instruction_node_id in related
                ],
                node_eligibility_records=[
                    eligibility[n.node_id].model_dump(mode="json") for n in group
                ],
                legal_treatment="NOT_VERIFIED_AS_CONSOLIDATED_LAW" if roles else "SOURCE_ONLY",
                source_sha256=document.source.source_sha256,
                corpus_revision=corpus_revision,
                parser_version=document.parser_version,
                serializer_version=document.serializer_version,
                chunker_version=VERSION,
                validation_status="needs_review" if codes else "valid_for_offline_experiment",
                validation_codes=codes,
                structural_eligibility="NEEDS_REVIEW" if codes else "ELIGIBLE",
                embedding_eligibility=EmbeddingEligibility.NEEDS_REVIEW,
                token_count=count,
                token_counter=token_counter_id,
            )
        )
    ownership = Counter(i for c in chunks for i in c.source_block_indices)
    if set(ownership) != set(blocks) or any(v != 1 for v in ownership.values()):
        raise ChunkingError(["CHUNK_SOURCE_OWNERSHIP"])
    if len({c.chunk_id for c in chunks}) != len(chunks):
        raise ChunkingError(["DUPLICATE_CHUNK_ID"])
    result = MarkdownChunkingResult(
        document_id=document.source.document_id,
        source_sha256=document.source.source_sha256,
        corpus_revision=corpus_revision,
        parent_contexts=parents,
        retrieval_chunks=chunks,
        policy=policy,
        validation_status="needs_review"
        if any(c.validation_codes for c in chunks)
        else "valid_for_offline_experiment",
    )

    errors = validate_markdown_chunks(document, result)
    if errors:
        raise ChunkingError(errors)
    return result


def validate_markdown_chunks(
    document: ParsedMarkdownLegalDocument, result: MarkdownChunkingResult
) -> list[str]:
    """Validate ownership separately from intentionally duplicated context/parents."""
    errors = set()
    nodes = {n.node_id: n for n in document.nodes}
    blocks = {b.block_index: b for b in document.blocks}
    parents = {p.parent_context_id: p for p in result.parent_contexts}
    if len(parents) != len(result.parent_contexts):
        errors.add("DUPLICATE_PARENT_ID")
    chunks = result.retrieval_chunks
    if len({c.chunk_id for c in chunks}) != len(chunks):
        errors.add("DUPLICATE_CHUNK_ID")
    ownership = Counter(i for c in chunks for i in c.source_block_indices)
    if ownership != Counter({i: 1 for i in blocks}):
        errors.add("CHUNK_SOURCE_OWNERSHIP")
    for unit in [*parents.values(), *chunks]:
        if any(n not in nodes or nodes[n].scope_id != unit.scope_id for n in unit.source_node_ids):
            errors.add("INVALID_SOURCE_NODE_OR_SCOPE")
        expected = sorted(
            i for n in unit.source_node_ids if n in nodes for i in nodes[n].source_block_indices
        )
        if expected != unit.source_block_indices:
            errors.add("NODE_BLOCK_MISMATCH")
        if any(i not in blocks for i in unit.source_block_indices):
            errors.add("MISSING_BLOCK")
            continue
        spans = [
            SourceSpan(
                block_index=i,
                start=blocks[i].canonical_text_span[0],
                end=blocks[i].canonical_text_span[1],
            )
            for i in expected
        ]
        if unit.source_spans != spans or unit.source_text != "\n\n".join(
            blocks[i].text for i in expected
        ):
            errors.add("SOURCE_FIDELITY")
    for c in chunks:
        expected_context_only = (
            c.source_text.strip().startswith("#")
            and len(c.source_spans) == 1
            and len(c.source_text.splitlines()) == 1
        )
        if c.context_only != expected_context_only:
            errors.add("CONTEXT_ONLY_REQUIREMENT_MISMATCH")
        if c.parent_expansion_required != bool(c.parent_context_id):
            errors.add("PARENT_EXPANSION_REQUIREMENT_MISMATCH")
        scope = next((s for s in document.scopes if s.scope_id == c.scope_id), None)
        if scope and scope.scope_type == "amendment_quote":
            if c.amendment_context_node_ids != [scope.source_node_id]:
                errors.add("MISSING_AMENDMENT_SOURCE_CONTEXT")
        if any(nid not in nodes for nid in c.amendment_context_node_ids):
            errors.add("DANGLING_AMENDMENT_CONTEXT")
        if c.source_node_ids and c.source_node_ids[0] in nodes:
            first = nodes[c.source_node_ids[0]]
            lineage = [first]
            seen = {first.node_id}
            while lineage[-1].parent_id:
                parent_id = lineage[-1].parent_id
                if parent_id in seen or parent_id not in nodes:
                    break
                seen.add(parent_id)
                lineage.append(nodes[parent_id])
            scoped_lineage = [n for n in lineage if n.scope_id == c.scope_id]
            expected_numbers = {
                "article_number": next(
                    (n.label_raw for n in scoped_lineage if n.kind.value == "article"), None
                ),
                "clause_number": next(
                    (n.label_raw for n in scoped_lineage if n.kind.value == "clause"), None
                ),
                "point_label": next(
                    (n.label_raw for n in scoped_lineage if n.kind.value == "point"), None
                ),
            }
            for field, expected in expected_numbers.items():
                if getattr(c, field) != expected:
                    errors.add("CROSS_SCOPE_OR_WRONG_" + field.upper())
        if c.parent_context_id:
            parent = parents.get(c.parent_context_id)
            if (
                not parent
                or parent.scope_id != c.scope_id
                or not set(c.source_node_ids) <= set(parent.source_node_ids)
            ):
                errors.add("INVALID_PARENT_CONTEXT")
        if c.parent_node_id and c.parent_node_id not in nodes:
            errors.add("DANGLING_PARENT_NODE")
        context_indexes = sorted(
            i
            for n in c.context_source_node_ids
            if n in nodes
            for i in nodes[n].source_block_indices
        )
        context_spans = [
            SourceSpan(
                block_index=i,
                start=blocks[i].canonical_text_span[0],
                end=blocks[i].canonical_text_span[1],
            )
            for i in context_indexes
        ]
        if (
            c.context_source_block_indices != context_indexes
            or c.context_source_spans != context_spans
        ):
            errors.add("CONTEXT_SPAN_MISMATCH")
        if c.retrieval_context != "\n\n".join(blocks[i].text for i in context_indexes):
            errors.add("CONTEXT_TEXT_MISMATCH")
        if c.retrieval_text != "\n\n".join(filter(None, [c.retrieval_context, c.source_text])):
            errors.add("RETRIEVAL_TEXT_MISMATCH")
        if c.retrieval_eligibility != "EXCLUDED_FROM_RETRIEVAL" or c.production_citation_eligible:
            errors.add("ELIGIBILITY_ESCALATION")
        if any(
            n not in nodes or nodes[n].scope_id != c.scope_id for n in c.context_source_node_ids
        ):
            errors.add("CROSS_SCOPE_CONTEXT")
    if [c.order for c in chunks] != sorted(c.order for c in chunks):
        errors.add("CHUNK_ORDER")
    return sorted(errors)
