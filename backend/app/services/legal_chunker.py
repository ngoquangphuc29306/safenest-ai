"""Hierarchical, deterministic chunk construction for validated parser DTOs."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable

from app.schemas.legal_chunker import (
    CHUNKER_VERSION,
    ChunkingResult,
    ChunkType,
    ChunkValidationStatus,
    EmbeddingEligibility,
    EmbeddingSegmentCandidate,
    HierarchyEntry,
    LegalChunk,
    ParentContext,
    SourceSpan,
)
from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.schemas.legal_parser import (
    AmendmentRole,
    BaseBlockKind,
    LegalNode,
    LegalNodeKind,
    ParsedLegalDocument,
    SourceBlock,
)
from app.services.legal_parser_readiness import audit_document


class ChunkingError(ValueError):
    """Input AST or generated chunk set failed a blocking integrity check."""

    def __init__(self, codes: list[str]) -> None:
        self.codes = codes
        super().__init__(", ".join(codes))


class LegalChunker:
    """Create Article parent contexts and source-preserving child candidates."""

    version = CHUNKER_VERSION

    def chunk(
        self, document: ParsedLegalDocument | ParsedMarkdownLegalDocument, *, corpus_revision: str | None = None
    ) -> ChunkingResult:
        if isinstance(document, ParsedMarkdownLegalDocument):
            from app.services.legal_markdown_chunker import chunk_markdown
            return chunk_markdown(document, corpus_revision=corpus_revision or "")
        readiness = audit_document(document)
        if not readiness["ready_for_experimental_chunking"]:
            codes = [item["code"] for item in readiness["blocking_errors"]]
            codes.extend(item["code"] for item in readiness["warnings"])
            if not codes:
                codes.append(f"PARSER_STATUS_{document.status.value.upper()}")
            raise ChunkingError(sorted(set(codes)))
        if not corpus_revision:
            raise ChunkingError(["CORPUS_REVISION_REQUIRED"])

        self.nodes = {node.node_id: node for node in document.nodes}
        self.blocks = {block.block_index: block for block in document.blocks}
        self.children: dict[str | None, list[LegalNode]] = defaultdict(list)
        for node in document.nodes:
            self.children[node.parent_id].append(node)
        for children in self.children.values():
            children.sort(key=lambda node: (node.order, node.node_id))

        self.document = document
        self.revision = corpus_revision
        self.claimed_blocks: set[int] = set()
        self.parents: list[ParentContext] = []
        self.chunks: list[LegalChunk] = []

        for article in sorted(
            (node for node in document.nodes if node.kind is LegalNodeKind.ARTICLE),
            key=lambda node: (node.order, node.scope_id, node.node_id),
        ):
            subtree = self._subtree(article.node_id)
            self._add_parent(article, subtree)
            self._add_amendment_units(article, subtree)
            self._add_article_children(article, subtree)

        self._add_preamble_and_structure()
        self._add_unclaimed_blocks()
        self.chunks.sort(key=lambda chunk: (chunk.order, chunk.scope_id, chunk.chunk_id))
        validation_codes = sorted(
            set(self._validate_chunks()).union(
                code for chunk in self.chunks for code in chunk.validation_codes
            )
        )
        status = (
            ChunkValidationStatus.NEEDS_REVIEW
            if validation_codes or any(chunk.validation_status is ChunkValidationStatus.NEEDS_REVIEW for chunk in self.chunks)
            else ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT
        )
        return ChunkingResult(
            document_id=document.source.document_id,
            source_sha256=document.source.raw_html_sha256,
            corpus_revision=corpus_revision,
            parent_contexts=self.parents,
            retrieval_chunks=self.chunks,
            validation_status=status,
            validation_codes=validation_codes,
        )

    def _subtree(self, node_id: str) -> list[LegalNode]:
        result: list[LegalNode] = []
        stack = [node_id]
        while stack:
            current = stack.pop()
            node = self.nodes[current]
            result.append(node)
            stack.extend(child.node_id for child in reversed(self.children.get(current, [])))
        return sorted(result, key=lambda node: (node.order, node.node_id))

    def _ancestors(self, node: LegalNode) -> list[LegalNode]:
        result: list[LegalNode] = []
        current = node
        while current.parent_id is not None:
            current = self.nodes[current.parent_id]
            result.append(current)
        return list(reversed(result))

    @staticmethod
    def _entry(node: LegalNode) -> HierarchyEntry:
        return HierarchyEntry(
            node_id=node.node_id,
            node_type=node.kind.value,
            label=node.label_raw,
            title=node.title_raw,
        )

    def _hierarchy_path(self, node: LegalNode) -> list[HierarchyEntry]:
        return [self._entry(item) for item in [*self._ancestors(node), node]]

    def _article_for(self, node: LegalNode) -> LegalNode | None:
        if node.kind is LegalNodeKind.ARTICLE:
            return node
        return next((item for item in reversed(self._ancestors(node)) if item.kind is LegalNodeKind.ARTICLE), None)

    def _text_and_blocks(self, nodes: Iterable[LegalNode]) -> tuple[str, list[SourceBlock]]:
        node_list = list(nodes)
        indexes = sorted({index for node in node_list for index in node.source_block_indices})
        blocks = [self.blocks[index] for index in indexes]
        return "\n\n".join(block.text for block in blocks), blocks

    def _add_parent(self, article: LegalNode, subtree: list[LegalNode]) -> None:
        source_text, blocks = self._text_and_blocks(subtree)
        context_id = self._id("parent", article.scope_id, [article.node_id])
        status = ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT
        self.parents.append(
            ParentContext(
                parent_context_id=context_id,
                document_id=self.document.source.document_id,
                scope_id=article.scope_id,
                article_node_id=article.node_id,
                source_node_ids=[node.node_id for node in subtree],
                source_text=source_text,
                source_block_indices=[block.block_index for block in blocks],
                source_spans=self._spans(blocks),
                hierarchy_path=self._hierarchy_path(article),
                order=min((block.block_index for block in blocks), default=article.order),
                source_sha256=self.document.source.raw_html_sha256,
                parser_version=self.document.parser_version,
                chunker_version=self.version,
                validation_status=status,
            )
        )

    def _add_amendment_units(self, article: LegalNode, subtree: list[LegalNode]) -> None:
        instructions = [node for node in subtree if node.amendment_role is AmendmentRole.INSTRUCTION]
        for instruction_index, instruction in enumerate(instructions):
            quoted = [
                node for node in subtree
                if node.amendment_role is AmendmentRole.QUOTED_PROVISION
                and self._has_ancestor(node, instruction.node_id)
            ]
            self._create_chunk(
                instruction,
                [article, instruction] if instruction_index == 0 else [instruction],
                ChunkType.AMENDMENT_INSTRUCTION,
                instruction.parent_id,
                [],
                "NOT_VERIFIED_AS_CONSOLIDATED_LAW",
            )
            if quoted:
                self._create_chunk(
                    quoted[0],
                    quoted,
                    ChunkType.QUOTED_PROVISION,
                    instruction.node_id,
                    [],
                    "NOT_VERIFIED_AS_CONSOLIDATED_LAW",
                    retrieval_context=instruction.raw_text,
                    context_nodes=[instruction],
                )

    def _has_ancestor(self, node: LegalNode, ancestor_id: str) -> bool:
        return any(item.node_id == ancestor_id for item in self._ancestors(node))

    def _add_article_children(self, article: LegalNode, subtree: list[LegalNode]) -> None:
        non_amendment = [
            node for node in subtree
            if node.node_id != article.node_id and node.amendment_role is None
        ]
        clauses = [node for node in non_amendment if node.kind is LegalNodeKind.CLAUSE]
        clauses = [node for node in clauses if self._article_for(node) == article]
        if clauses:
            for clause_index, clause in enumerate(clauses):
                members = [
                    node for node in non_amendment
                    if node == clause or self._has_ancestor(node, clause.node_id)
                ]
                if clause_index == 0 and article.amendment_role is None:
                    members.insert(0, article)
                self._create_chunk(
                    clause,
                    members,
                    ChunkType.TABLE if any(node.kind is LegalNodeKind.TABLE for node in members) and len(members) == 1 else ChunkType.CLAUSE,
                    article.node_id,
                    ["UNKNOWN_NODE_IN_CLAUSE"] if any(self._is_unresolved(node) for node in members) else [],
                    "ORIGINAL_OR_UNCLASSIFIED_SOURCE",
                    retrieval_context=article.raw_text,
                    context_nodes=[article],
                )
            consumed = {node.node_id for clause in clauses for node in non_amendment if node == clause or self._has_ancestor(node, clause.node_id)}
            for node in non_amendment:
                if node.node_id not in consumed and node.kind is not LegalNodeKind.ARTICLE:
                    self._create_unresolved(node, [node, *self._subtree(node.node_id)[1:]])
        elif non_amendment and all(
            node.kind is LegalNodeKind.UNKNOWN
            and all(self.blocks[index].kind is BaseBlockKind.TABLE for index in node.source_block_indices)
            for node in non_amendment
        ):
            for node_index, node in enumerate(non_amendment):
                self._create_chunk(
                    node, [article, node] if node_index == 0 else [node], ChunkType.TABLE, article.node_id, [],
                    "ORIGINAL_OR_UNCLASSIFIED_SOURCE",
                )
        elif non_amendment:
            codes: list[str] = []
            self._create_chunk(
                article,
                [article, *non_amendment],
                ChunkType.ARTICLE,
                self._parent_id(article),
                codes,
                "ORIGINAL_OR_UNCLASSIFIED_SOURCE",
            )
        else:
            self._create_chunk(
                article,
                [article],
                ChunkType.ARTICLE,
                self._parent_id(article),
                [],
                "ORIGINAL_OR_UNCLASSIFIED_SOURCE",
            )

    def _parent_id(self, article: LegalNode) -> str | None:
        return article.parent_id

    def _is_unresolved(self, node: LegalNode) -> bool:
        return node.kind is LegalNodeKind.UNKNOWN and any(
            self.blocks[index].kind is not BaseBlockKind.TABLE
            for index in node.source_block_indices
        )

    def _create_unresolved(self, primary: LegalNode, members: list[LegalNode]) -> None:
        self._create_chunk(
            primary,
            members,
            ChunkType.UNRESOLVED,
            primary.parent_id,
            ["UNRESOLVED_STRUCTURE"],
            "UNRESOLVED_STRUCTURE",
            forced_status=ChunkValidationStatus.NEEDS_REVIEW,
        )

    def _create_chunk(
        self,
        primary: LegalNode,
        members: list[LegalNode],
        chunk_type: ChunkType,
        parent_node_id: str | None,
        codes: list[str],
        legal_treatment: str,
        *,
        retrieval_context: str = "",
        context_nodes: list[LegalNode] | None = None,
        forced_status: ChunkValidationStatus | None = None,
    ) -> None:
        unique_members = {node.node_id: node for node in members}
        ordered_nodes = sorted(unique_members.values(), key=lambda node: (node.order, node.node_id))
        source_text, blocks = self._text_and_blocks(ordered_nodes)
        blocks = [block for block in blocks if block.block_index not in self.claimed_blocks]
        if not blocks:
            return
        # If a caller's subtree overlaps an already emitted special node, retain only
        # the remaining blocks so each source block has exactly one child owner.
        source_text = "\n\n".join(block.text for block in blocks)
        self.claimed_blocks.update(block.block_index for block in blocks)
        article = self._article_for(primary)
        parent_context_id = (
            self._id("parent", article.scope_id, [article.node_id]) if article is not None else None
        )
        path = self._hierarchy_path(primary)
        labels = [
            " ".join(part for part in (entry.node_type, entry.label, entry.title) if part)
            for entry in path
            if entry.label or entry.title
        ]
        context_parts = [" / ".join(labels)] if labels else []
        if retrieval_context:
            context_parts.append(retrieval_context)
        for block in blocks:
            if block.kind is BaseBlockKind.TABLE and block.table_rows:
                context_parts.extend(
                    f"Table row {row.row_index}: " + "; ".join(
                        f"column {cell.column_index}"
                        f" (rowspan={cell.rowspan}, colspan={cell.colspan}, header={str(cell.is_header).lower()}): {cell.text}"
                        for cell in row.cells
                    )
                    for row in block.table_rows
                )
        full_context = "\n".join(context_parts)
        retrieval_text = (f"[CONTEXT]\n{full_context}\n" if full_context else "") + f"[SOURCE]\n{source_text}"
        chunk_block_ids = {block.block_index for block in blocks}
        node_ids = [
            node.node_id
            for node in ordered_nodes
            if any(index in chunk_block_ids for index in node.source_block_indices)
        ]
        chunk_id = self._id("chunk", primary.scope_id, node_ids)
        segment_id = self._id("segment", primary.scope_id, node_ids)
        warning_codes = list(codes)
        status = forced_status or (
            ChunkValidationStatus.NEEDS_REVIEW if warning_codes else ChunkValidationStatus.VALID_FOR_OFFLINE_EXPERIMENT
        )
        eligibility = self._initial_embedding_eligibility(chunk_type, status)
        rows = [row for block in blocks for row in (block.table_rows or [])]
        chunk = LegalChunk(
            chunk_id=chunk_id,
            document_id=self.document.source.document_id,
            scope_id=primary.scope_id,
            source_node_ids=node_ids,
            parent_node_id=parent_node_id,
            parent_context_id=parent_context_id,
            chunk_type=chunk_type,
            hierarchy_path=path,
            source_text=source_text,
            retrieval_context=full_context,
            context_source_node_ids=[node.node_id for node in (context_nodes or [])],
            context_source_block_indices=sorted(
                {index for node in (context_nodes or []) for index in node.source_block_indices}
            ),
            context_source_spans=self._spans(
                [self.blocks[index] for index in sorted(
                    {index for node in (context_nodes or []) for index in node.source_block_indices}
                )]
            ),
            retrieval_text=retrieval_text,
            source_block_indices=[block.block_index for block in blocks],
            source_spans=self._spans(blocks),
            table_rows=rows,
            order=min(block.block_index for block in blocks),
            article_number=article.label_raw if article else None,
            clause_number=primary.label_raw if primary.kind is LegalNodeKind.CLAUSE else None,
            point_label=primary.label_raw if primary.kind is LegalNodeKind.POINT else None,
            amendment_role=primary.amendment_role.value if primary.amendment_role else None,
            legal_treatment=legal_treatment,
            source_sha256=self.document.source.raw_html_sha256,
            corpus_revision=self.revision,
            parser_version=self.document.parser_version,
            serializer_version=self.document.serializer_version,
            chunker_version=self.version,
            validation_status=status,
            validation_codes=warning_codes,
            embedding_eligibility=eligibility,
            production_citation_eligible=False,
            embedding_segment_candidates=[
                EmbeddingSegmentCandidate(
                    segment_id=segment_id,
                    text=retrieval_text,
                    eligibility=eligibility,
                )
            ],
        )
        self.chunks.append(chunk)

    @staticmethod
    def _initial_embedding_eligibility(
        chunk_type: ChunkType, status: ChunkValidationStatus
    ) -> EmbeddingEligibility:
        if status in {ChunkValidationStatus.NEEDS_REVIEW, ChunkValidationStatus.REJECTED}:
            return EmbeddingEligibility.NEEDS_REVIEW
        if chunk_type in {ChunkType.PREAMBLE, ChunkType.STRUCTURAL_CONTEXT}:
            return EmbeddingEligibility.CONTEXT_ONLY
        if chunk_type is ChunkType.AMENDMENT_INSTRUCTION:
            return EmbeddingEligibility.BLOCKED_UNVERIFIED_AMENDMENT
        if chunk_type is ChunkType.QUOTED_PROVISION:
            return EmbeddingEligibility.BLOCKED_UNVERIFIED_QUOTED_PROVISION
        return EmbeddingEligibility.NOT_ASSESSED

    def _add_unclaimed_blocks(self) -> None:
        owners = {
            index: node
            for node in self.document.nodes
            for index in node.source_block_indices
        }
        for block in self.document.blocks:
            if block.block_index in self.claimed_blocks:
                continue
            node = owners[block.block_index]
            self._create_unresolved(node, [node])

    def _add_preamble_and_structure(self) -> None:
        by_scope: dict[str, list[LegalNode]] = defaultdict(list)
        structural_kinds = {
            LegalNodeKind.PART,
            LegalNodeKind.CHAPTER,
            LegalNodeKind.SECTION,
            LegalNodeKind.SUBSECTION,
            LegalNodeKind.APPENDIX,
        }
        for node in self.document.nodes:
            if set(node.source_block_indices).issubset(self.claimed_blocks):
                continue
            if node.kind is LegalNodeKind.PREAMBLE:
                by_scope[node.scope_id].append(node)
            elif node.kind in structural_kinds:
                self._create_chunk(
                    node, [node], ChunkType.STRUCTURAL_CONTEXT, node.parent_id, [],
                    "STRUCTURAL_HEADING_CONTEXT",
                )
        for _scope_id, nodes in sorted(by_scope.items()):
            nodes.sort(key=lambda node: (node.order, node.node_id))
            self._create_chunk(
                nodes[0], nodes, ChunkType.PREAMBLE, None, [], "PREAMBLE_CONTEXT"
            )

    def _spans(self, blocks: list[SourceBlock]) -> list[SourceSpan]:
        return [
            SourceSpan(
                block_index=block.block_index,
                start=block.canonical_text_span[0],
                end=block.canonical_text_span[1],
            )
            for block in blocks
        ]

    def _id(self, kind: str, scope_id: str, node_ids: list[str]) -> str:
        payload = {
            "kind": kind,
            "document_id": self.document.source.document_id,
            "source_sha256": self.document.source.raw_html_sha256,
            "corpus_revision": self.revision,
            "parser_version": self.document.parser_version,
            "serializer_version": self.document.serializer_version,
            "chunker_version": self.version,
            "scope_id": scope_id,
            "node_ids": node_ids,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return f"{kind}:{hashlib.sha256(encoded).hexdigest()}"

    def _validate_chunks(self) -> list[str]:
        codes: list[str] = []
        identifiers = [chunk.chunk_id for chunk in self.chunks]
        if len(identifiers) != len(set(identifiers)):
            codes.append("DUPLICATE_CHUNK_ID")
        parents = {parent.parent_context_id: parent for parent in self.parents}
        for parent in self.parents:
            indexes = parent.source_block_indices
            if indexes != [span.block_index for span in parent.source_spans]:
                codes.append("PARENT_SOURCE_SPAN_INDEX_MISMATCH")
            if any(index not in self.blocks for index in indexes):
                codes.append("PARENT_SOURCE_BLOCK_MISSING")
                continue
            if parent.source_text != "\n\n".join(self.blocks[index].text for index in indexes):
                codes.append("PARENT_SOURCE_TEXT_MISMATCH")
            if any(
                self.blocks[span.block_index].canonical_text_span != (span.start, span.end)
                for span in parent.source_spans
                if span.block_index in self.blocks
            ):
                codes.append("PARENT_SOURCE_SPAN_MISMATCH")
            article = self.nodes.get(parent.article_node_id)
            if article is None or article.scope_id != parent.scope_id:
                codes.append("PARENT_ARTICLE_REFERENCE_INVALID")
            if any(
                node_id not in self.nodes or self.nodes[node_id].scope_id != parent.scope_id
                for node_id in parent.source_node_ids
            ):
                codes.append("PARENT_SOURCE_NODE_INVALID")
        ownership: list[int] = []
        for chunk in self.chunks:
            ownership.extend(chunk.source_block_indices)
            if chunk.parent_context_id is not None and chunk.parent_context_id not in parents:
                codes.append("INVALID_PARENT_CONTEXT_REFERENCE")
            elif chunk.parent_context_id is not None and parents[chunk.parent_context_id].scope_id != chunk.scope_id:
                codes.append("CROSS_SCOPE_PARENT_CONTEXT")
            for node_id in chunk.source_node_ids:
                node = self.nodes.get(node_id)
                if node is None:
                    codes.append("MISSING_SOURCE_NODE")
                elif node.scope_id != chunk.scope_id:
                    codes.append("CROSS_SCOPE_SOURCE_NODE")
            if chunk.parent_node_id is not None:
                parent_node = self.nodes.get(chunk.parent_node_id)
                if parent_node is None:
                    codes.append("INVALID_PARENT_NODE_REFERENCE")
                elif parent_node.scope_id != chunk.scope_id:
                    codes.append("CROSS_SCOPE_PARENT_NODE")
            if any(span.block_index not in self.blocks for span in chunk.source_spans):
                codes.append("SOURCE_SPAN_BLOCK_MISSING")
            if any(node_id not in self.nodes for node_id in chunk.context_source_node_ids):
                codes.append("CONTEXT_SOURCE_NODE_MISSING")
            if any(index not in self.blocks for index in chunk.context_source_block_indices):
                codes.append("CONTEXT_SOURCE_BLOCK_MISSING")
            for node_id in chunk.context_source_node_ids:
                context_node = self.nodes.get(node_id)
                if context_node is not None and context_node.scope_id != chunk.scope_id:
                    codes.append("CROSS_SCOPE_CONTEXT_SOURCE")
            if any(self.blocks[index].canonical_text_span != (span.start, span.end)
                   for index, span in zip(
                       chunk.context_source_block_indices, chunk.context_source_spans, strict=True
                   )):
                codes.append("CONTEXT_SOURCE_SPAN_MISMATCH")
            if any(self.blocks[index].canonical_text_span != (span.start, span.end)
                   for index, span in zip(chunk.source_block_indices, chunk.source_spans, strict=True)):
                codes.append("SOURCE_SPAN_MISMATCH")
            expected_text = "\n\n".join(self.blocks[index].text for index in chunk.source_block_indices)
            if expected_text != chunk.source_text:
                codes.append("SOURCE_TEXT_MISMATCH")
            if any(self.blocks[index].kind.value == "table" for index in chunk.source_block_indices) and not chunk.table_rows:
                codes.append("TABLE_STRUCTURE_MISSING")
        counts = Counter(ownership)
        if sorted(counts) != sorted(self.blocks):
            codes.append("SOURCE_BLOCK_COVERAGE_INCOMPLETE")
        if any(count != 1 for count in counts.values()):
            codes.append("DUPLICATE_SOURCE_BLOCK_OWNERSHIP")
        if any(chunk.validation_status is ChunkValidationStatus.REJECTED for chunk in self.chunks):
            codes.append("REJECTED_CHUNK_PRESENT")
        return sorted(set(codes))
