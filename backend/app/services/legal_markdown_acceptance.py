"""Pure shadow evaluator for Markdown legal AST structural acceptance."""

from __future__ import annotations

from collections import Counter

from app.schemas.legal_acceptance import AcceptanceUnitDecision, ShadowAcceptanceDecision
from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.schemas.legal_parser import (
    AmendmentRole,
    AnnotationReviewStatus,
    GoldAnnotation,
    LegalNode,
    LegalNodeKind,
)

POLICY_VERSION = "legal-parser-acceptance-v0.1"
LEGAL_ONLY_ISSUES = {"amendment_instruction_target_unverified"}


def evaluate_document(
    document: ParsedMarkdownLegalDocument,
    *,
    gold_fixture: GoldAnnotation | None = None,
) -> ShadowAcceptanceDecision:
    """Evaluate invariants without mutating AST, legacy status, or gold labels."""
    gold_fixture_status = "NONE" if gold_fixture is None else gold_fixture.review_status.value.upper()
    approved_gold = bool(
        gold_fixture is not None
        and gold_fixture.review_status is AnnotationReviewStatus.APPROVED
        and gold_fixture.source_sha256 == document.source.source_sha256
        and bool(gold_fixture.reviewed_by and gold_fixture.reviewed_at)
    )
    if gold_fixture is not None and gold_fixture.source_sha256 != document.source.source_sha256:
        gold_fixture_status = "DRAFT"
    nodes = document.nodes
    by_id = {node.node_id: node for node in nodes}
    scopes = {scope.scope_id: scope for scope in document.scopes}
    descendants: dict[str, list[str]] = {node.node_id: [] for node in nodes}
    for node in nodes:
        current = by_id.get(node.parent_id) if node.parent_id else None
        seen: set[str] = set()
        while current and current.node_id not in seen:
            seen.add(current.node_id)
            descendants[current.node_id].append(node.node_id)
            current = by_id.get(current.parent_id) if current.parent_id else None
    issues = document.issues
    block_owners: Counter[int] = Counter(
        block_index for node in nodes for block_index in node.source_block_indices
    )
    reasons: dict[str, set[str]] = {node.node_id: set() for node in nodes}
    global_reasons: set[str] = set()

    expected = set(range(len(document.blocks)))
    if set(block_owners) != expected or any(count != 1 for count in block_owners.values()):
        global_reasons.add("SOURCE_BLOCK_COVERAGE")
    if len(by_id) != len(nodes):
        global_reasons.add("DUPLICATE_NODE_ID")
    if len({node.order for node in nodes}) != len(nodes):
        global_reasons.add("DUPLICATE_NODE_ORDER")
    if [node.order for node in nodes] != sorted(node.order for node in nodes):
        global_reasons.add("NODE_ORDER_NOT_DETERMINISTIC")
    document_scopes = [scope for scope in document.scopes if scope.scope_type == "document"]
    if len(document_scopes) != 1 or document_scopes[0].scope_id != "main":
        global_reasons.add("DOCUMENT_SCOPE_ROOT_INTEGRITY")

    for node in nodes:
        start, end = node.canonical_text_span
        if start < 0 or end < start or end > len(document.canonical_text) or document.canonical_text[start:end] != node.raw_text:
            reasons[node.node_id].add("SOURCE_SPAN_MISMATCH")
        if node.scope_id not in scopes:
            reasons[node.node_id].add("UNKNOWN_SCOPE")
        for block_index in node.source_block_indices:
            if block_index not in expected:
                reasons[node.node_id].add("INVALID_SOURCE_BLOCK")
            elif document.blocks[block_index].canonical_text_span != node.canonical_text_span:
                reasons[node.node_id].add("BLOCK_SPAN_MISMATCH")
        if node.parent_id:
            parent = by_id.get(node.parent_id)
            if parent is None:
                reasons[node.node_id].add("MISSING_PARENT")
            elif parent.order >= node.order:
                reasons[node.node_id].add("INVALID_PARENT_ORDER")
            elif parent.scope_id != node.scope_id:
                scope = scopes.get(node.scope_id)
                allowed_quote_edge = bool(
                    scope and scope.scope_type == "amendment_quote"
                    and scope.parent_scope_id == parent.scope_id
                    and scope.source_node_id == parent.node_id
                    and node.amendment_role is AmendmentRole.QUOTED_PROVISION
                    and parent.amendment_role is AmendmentRole.INSTRUCTION
                )
                if not allowed_quote_edge:
                    reasons[node.node_id].add("CROSS_SCOPE_PARENT")

    for node in nodes:
        seen: set[str] = set()
        current: LegalNode | None = node
        while current and current.parent_id:
            if current.node_id in seen:
                reasons[node.node_id].add("PARENT_CYCLE")
                break
            seen.add(current.node_id)
            current = by_id.get(current.parent_id)
            if current is None:
                break

    # Structural warnings are localized to the owning node and its ancestor context.
    for issue in issues:
        if issue.code in LEGAL_ONLY_ISSUES:
            continue
        if issue.node_id in by_id:
            current = by_id[issue.node_id]
            while current:
                reasons[current.node_id].add(f"ISSUE:{issue.code}")
                current = by_id.get(current.parent_id) if current.parent_id else None
        elif issue.block_index is not None:
            owners = [n for n in nodes if issue.block_index in n.source_block_indices]
            if len(owners) == 1:
                current = owners[0]
                while current:
                    reasons[current.node_id].add(f"ISSUE:{issue.code}")
                    current = by_id.get(current.parent_id) if current.parent_id else None
            else:
                global_reasons.add(f"UNLOCALIZED_ISSUE:{issue.code}")
        else:
            global_reasons.add(f"DOCUMENT_ISSUE:{issue.code}")

    # Scope roots and declared scope links must be internally consistent.
    for scope in document.scopes:
        if scope.parent_scope_id and scope.parent_scope_id not in scopes:
            global_reasons.add("MISSING_PARENT_SCOPE")
        if scope.source_node_id and scope.source_node_id not in by_id:
            global_reasons.add("MISSING_SCOPE_SOURCE_NODE")
        scope_nodes = [node for node in nodes if node.scope_id == scope.scope_id]
        if scope.scope_type == "appendix":
            roots = [node for node in scope_nodes if node.kind is LegalNodeKind.APPENDIX and node.parent_id is None]
            if len(roots) != 1:
                global_reasons.add("APPENDIX_SCOPE_ROOT_INTEGRITY")
        if scope.scope_type == "amendment_quote":
            source = by_id.get(scope.source_node_id or "")
            if not source or source.amendment_role is not AmendmentRole.INSTRUCTION:
                global_reasons.add("QUOTE_SCOPE_INSTRUCTION_INTEGRITY")

    def mk(unit_type: str, node: LegalNode | None, affected: list[str], local: set[str], *, global_unit=False):
        combined = set(local) | (global_reasons if global_unit or not node else set())
        structural = "STRUCTURAL_NEEDS_REVIEW" if combined else "STRUCTURAL_ACCEPTED"
        # Parser-side target labels and conversion_status are not legal-effect approval.
        # This shadow evaluator has no trusted legal-review input; parser metadata
        # must never be able to grant authoritative effect verification.
        legal = "LEGAL_EFFECT_UNVERIFIED"
        excluded = structural != "STRUCTURAL_ACCEPTED" or legal != "LEGAL_EFFECT_VERIFIED" or bool(
            node and node.amendment_role in {AmendmentRole.INSTRUCTION, AmendmentRole.QUOTED_PROVISION}
        )
        if node and node.amendment_role in {AmendmentRole.INSTRUCTION, AmendmentRole.QUOTED_PROVISION}:
            combined.add("AMENDMENT_OR_QUOTED_TEXT_NOT_STANDALONE_LAW")
        refs = [f"source:{document.source.source_path}#sha256={document.source.source_sha256}"]
        if node:
            refs.append(f"node:{node.node_id}:span={node.canonical_text_span[0]}-{node.canonical_text_span[1]}")
            refs.extend(f"block:{i}" for i in node.source_block_indices)
        return AcceptanceUnitDecision(
            unit_type=unit_type, node_id=node.node_id if node else None,
            structural_status=structural, legal_effect_status=legal,
            retrieval_status="RETRIEVAL_EXCLUDED" if excluded else "RETRIEVAL_CANDIDATE",
            decision_reasons=sorted(combined), affected_node_ids=sorted(set(affected)),
            evidence_refs=refs, review_required=structural != "STRUCTURAL_ACCEPTED" or legal != "LEGAL_EFFECT_VERIFIED",
        )

    node_decisions = [mk("node", node, [node.node_id], reasons[node.node_id]) for node in nodes]
    subtree_decisions = [
        mk("subtree", node, [node.node_id, *descendants[node.node_id]], reasons[node.node_id])
        for node in nodes
    ]
    articles = [node for node in nodes if node.kind is LegalNodeKind.ARTICLE]
    article_decisions = []
    for article in articles:
        child_nodes = descendants[article.node_id]
        local = set().union(*(reasons[node_id] for node_id in [article.node_id, *child_nodes]))
        article_decisions.append(mk("article", article, [article.node_id, *child_nodes], local))

    all_reasons = set(global_reasons)
    for value in reasons.values():
        all_reasons.update(value)
    document_decision = mk("document", None, [n.node_id for n in nodes], all_reasons, global_unit=True)
    return ShadowAcceptanceDecision(
        policy_version=POLICY_VERSION, parser_version=document.parser_version,
        source_hash=document.source.source_sha256, source_path=document.source.source_path,
        legacy_validator_status=document.status.value, document=document_decision,
        nodes=node_decisions, subtrees=subtree_decisions, articles=article_decisions,
        gold_fixture_status=gold_fixture_status,
        approved_gold_used=approved_gold,
    )


def _is_descendant(node: LegalNode, ancestor: LegalNode, by_id: dict[str, LegalNode]) -> bool:
    current = node
    seen: set[str] = set()
    while current.parent_id and current.node_id not in seen:
        seen.add(current.node_id)
        parent = by_id.get(current.parent_id)
        if parent is None:
            return False
        if parent.node_id == ancestor.node_id:
            return True
        current = parent
    return False
