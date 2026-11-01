"""Deterministic activation overlay: owner approval never rewrites parser observations."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

from app.schemas.legal_activation import (
    ChunkActivationDecision,
    CorpusVerificationApproval,
    DocumentActivation,
    payload_hash,
)
from app.schemas.legal_chunker import MarkdownChunkingResult
from app.schemas.legal_markdown_parser import ParsedMarkdownLegalDocument
from app.services.legal_chunker import ChunkingError
from app.services.legal_markdown_acceptance import evaluate_document
from app.services.legal_markdown_chunker import validate_markdown_chunks
from app.services.legal_markdown_context import assemble_context

POLICY_VERSION = "legal-rag-eligibility-v2"
# This byte-based soft threshold is an engineering notice, not semantic approval.
# Review codes remain citation restrictions; validated source material may be indexed.
NONBLOCKING_NOTICES = frozenset({"SOFT_LIMIT_EXCEEDED"})
DEFAULT_APPROVAL_PATH = Path(__file__).resolve().parents[2] / "data/legal-corpus/verification-approval-v1.json"


def source_snapshot_hash(records: list) -> str:
    return payload_hash(sorted((r.source_path, r.source_sha256) for r in records))


def load_approval(path: Path = DEFAULT_APPROVAL_PATH) -> CorpusVerificationApproval:
    return CorpusVerificationApproval.model_validate_json(path.read_bytes())


def context_hash(fragments: list) -> str:
    return payload_hash([
        [f.document_id, f.source_sha256, f.scope_id, f.span.model_dump(), f.text]
        for f in fragments
    ])


def _verification_errors(
    document: ParsedMarkdownLegalDocument,
    result: MarkdownChunkingResult,
    approval: CorpusVerificationApproval,
    corpus_root: Path,
    links: dict,
) -> list[str]:
    errors = []
    records = [r for r in approval.documents if r.document_id == document.source.document_id]
    if len({r.document_id for r in approval.documents}) != len(approval.documents):
        errors.append("DUPLICATE_APPROVAL_DOCUMENT")
    if len({r.source_path for r in approval.documents}) != len(approval.documents):
        errors.append("DUPLICATE_APPROVAL_SOURCE")
    if source_snapshot_hash(approval.documents) != approval.snapshot_sha256:
        errors.append("APPROVAL_SNAPSHOT_INVALID")
    if len(records) != 1:
        return [*errors, "DOCUMENT_NOT_APPROVED"]
    record = records[0]
    if record.source_path != document.source.source_path:
        errors.append("SOURCE_PATH_MISMATCH")
    path = (corpus_root / record.source_path).resolve()
    if not path.is_relative_to((corpus_root / "source").resolve()):
        errors.append("SOURCE_PATH_OUTSIDE_CORPUS")
    elif not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != record.source_sha256:
        errors.append("SOURCE_FILE_HASH_MISMATCH")
    if (
        record.source_sha256 != document.source.source_sha256
        or result.source_sha256 != record.source_sha256
        or result.document_id != record.document_id
        or document.canonical_text_sha256 != record.canonical_sha256
        or hashlib.sha256(document.canonical_text.encode()).hexdigest() != record.canonical_sha256
    ):
        errors.append("SOURCE_SNAPSHOT_MISMATCH")
    metadata = document.document_metadata
    if payload_hash(metadata) != record.metadata_sha256:
        errors.append("LEGAL_VERSION_METADATA_MISMATCH")
    if metadata.get("document_number") != record.document_number:
        errors.append("DOCUMENT_NUMBER_MISMATCH")
    if (
        metadata.get("ingest") is not True or metadata.get("conversion_status") != "verified"
        or not metadata.get("verified_at") or metadata.get("legal_status") != "effective"
    ):
        errors.append("DOCUMENT_VERIFICATION_METADATA_MISSING")
    body_hash = hashlib.sha256(document.canonical_text.replace("\r\n", "\n").strip().encode()).hexdigest()
    if metadata.get("markdown_body_sha256") != body_hash:
        errors.append("VERIFIED_BODY_HASH_MISMATCH")
    try:
        if (
            metadata.get("effective_from") != record.effective_from
            or date.fromisoformat(record.effective_from) > approval.recorded_at.date()
        ):
            errors.append("LEGAL_VERSION_NOT_APPLICABLE")
    except ValueError:
        errors.append("INVALID_EFFECTIVE_DATE")
    if (
        document.parser_version != approval.parser_version
        or document.serializer_version != approval.serializer_version
        or result.chunker_version != approval.chunker_version
    ):
        errors.append("ALGORITHM_VERSION_MISMATCH")
    if payload_hash(links) != approval.version_links_sha256 or links.get("policy") != "bundle_amendment_wins":
        errors.append("VERSION_LINKS_MISMATCH")
    expected_links = [
        {"policy": "bundle_amendment_wins", **link} for link in links.get("links", [])
        if record.document_number in (link.get("base_document"), link.get("amendment_document"))
    ]
    if document.version_links != expected_links:
        errors.append("PARSED_VERSION_LINKS_MISMATCH")
    # Missing/incomplete base mappings cannot establish which original Articles are unaffected.
    base_links = [link for link in expected_links if link.get("base_document") == record.document_number]
    if set(metadata.get("corpus_amended_by", [])) - {link.get("amendment_document") for link in base_links}:
        errors.append("AMENDED_DOCUMENT_MAPPING_INCOMPLETE")
    if any(
        not link.get("article_map") or any(
            not mapping.get("amendment_article") or not mapping.get("base_articles")
            for mapping in link["article_map"]
        ) for link in base_links
    ):
        errors.append("AMENDED_DOCUMENT_MAPPING_INCOMPLETE")
    return sorted(set(errors))


def evaluate_corpus_activation(
    document: ParsedMarkdownLegalDocument,
    result: MarkdownChunkingResult,
    *,
    approval: CorpusVerificationApproval,
    corpus_root: Path,
) -> DocumentActivation:
    """Verify sources once per document and retain independent per-chunk decisions."""
    try:
        links = json.loads((corpus_root / "version-links.json").read_bytes())
    except (OSError, ValueError):
        links = {}
    verification_errors = _verification_errors(document, result, approval, corpus_root, links)
    nodes = {node.node_id: node for node in document.nodes}
    integrity_errors = []
    for node in document.nodes:
        seen = set()
        current = node
        while current is not None:
            if current.node_id in seen:
                integrity_errors.append("PARENT_CYCLE")
                break
            seen.add(current.node_id)
            current = nodes.get(current.parent_id)
    try:
        integrity_errors.extend(validate_markdown_chunks(document, result))
    except (KeyError, IndexError, ValueError):
        integrity_errors.append("MALFORMED_CHUNK_SOURCE")
    if not integrity_errors:
        structural = evaluate_document(document)
        if structural.document.structural_status != "STRUCTURAL_ACCEPTED":
            integrity_errors.append("AST_STRUCTURAL_NEEDS_REVIEW")
    owners = {i: n for n in document.nodes for i in n.source_block_indices}
    scopes = {s.scope_id: s for s in document.scopes}
    context_review_by_block: dict[int, set[str]] = {}
    for candidate in result.retrieval_chunks:
        context_flags = set(candidate.validation_codes) - NONBLOCKING_NOTICES - {"OVERSIZE_UNSPLITTABLE"}
        for index in candidate.source_block_indices:
            context_review_by_block.setdefault(index, set()).update(context_flags)
    decisions = {}
    for chunk in result.retrieval_chunks:
        reasons = [*verification_errors, *integrity_errors]
        blocking_flags = sorted(set(chunk.validation_codes) - NONBLOCKING_NOTICES)
        reasons.extend("REVIEW:" + code for code in blocking_flags)
        if chunk.structural_eligibility != "ELIGIBLE" and not chunk.validation_codes:
            reasons.append("UNEXPLAINED_STRUCTURAL_RESTRICTION")
        if chunk.validation_status.value == "rejected":
            reasons.append("CHUNK_REJECTED")
        if chunk.context_only:
            reasons.append("HEADING_ONLY_CONTEXT")
        if chunk.chunk_type.value not in {"article", "clause", "point"} and chunk.scope_category != "appendix":
            reasons.append("NON_PROVISION_UNIT")
        if chunk.scope_category == "amendment_quote" or "quoted_provision" in chunk.amendment_roles:
            reasons.append("QUOTED_PROVISION_NOT_CONSOLIDATED")
        if "amendment_instruction" in chunk.amendment_roles:
            reasons.append("AMENDMENT_INSTRUCTION_NOT_STANDALONE")
        if chunk.scope_id not in scopes or scopes[chunk.scope_id].scope_type != chunk.scope_category:
            reasons.append("SCOPE_IDENTITY_MISMATCH")
        fragments = []
        try:
            fragments = assemble_context(document, result, chunk.chunk_id)
        except (ChunkingError, KeyError, IndexError, ValueError):
            reasons.append("CONTEXT_INVALID")
        context_nodes = {owners[f.span.block_index].node_id for f in fragments if f.span.block_index in owners}
        dependency_flags = sorted({
            code for fragment in fragments
            for code in context_review_by_block.get(fragment.span.block_index, set())
        })
        reasons.extend("CONTEXT_REVIEW:" + code for code in dependency_flags)
        if any(nodes[n].amendment_role is not None for n in context_nodes):
            reasons.append("AMENDMENT_CONTEXT_REQUIRES_VERSION_BUNDLE")
        if chunk.parent_expansion_required and not chunk.parent_context_id:
            reasons.append("MISSING_REQUIRED_PARENT_CONTEXT")
        bundles = []
        number = document.document_metadata.get("document_number")
        for link in links.get("links", []):
            if link.get("base_document") != number:
                continue
            for mapping in link.get("article_map", []):
                targets = mapping.get("base_articles", [])
                article_match = chunk.scope_category == "document" and chunk.article_number in targets
                appendix_match = chunk.scope_category == "appendix" and any(
                    n in nodes and nodes[n].kind.value == "appendix"
                    and any(t in {nodes[n].title_raw, nodes[n].label_raw} for t in targets)
                    for n in [*chunk.context_parent_ids, *chunk.source_node_ids]
                )
                # Appendix title formats differ; conservatively block affected document appendices.
                appendix_match |= chunk.scope_category == "appendix" and any(t.startswith("Phụ lục") for t in targets)
                if article_match or appendix_match:
                    bundles.append({
                        "base_document": number, "base_articles": targets,
                        "amendment_document": link["amendment_document"],
                        "amendment_article": mapping["amendment_article"],
                        "effective_from": link["effective_from"],
                        "policy": "bundle_amendment_wins",
                    })
        if bundles:
            reasons.append("AMENDED_PROVISION_REQUIRES_VERSION_BUNDLE")
        citation_reasons = sorted(set(reasons))
        # Navigation and amendment material are searchable, never automatically answer evidence.
        indexing_reasons = [*verification_errors, *integrity_errors]
        indexing_reasons.extend(code for code in reasons if code in {
            "SCOPE_IDENTITY_MISMATCH", "CONTEXT_INVALID", "MISSING_REQUIRED_PARENT_CONTEXT",
            "CHUNK_REJECTED", "UNEXPLAINED_STRUCTURAL_RESTRICTION",
        })
        # Unknown future review codes fail closed until their indexing meaning is defined.
        known_review = NONBLOCKING_NOTICES | {
            "UNKNOWN_CONTEXT_REVIEW", "PARSER_NODE_REVIEW", "CONTEXT_DEPENDENCY_REVIEW",
            "OVERSIZE_UNSPLITTABLE",
        }
        indexing_reasons.extend("UNSUPPORTED_REVIEW:" + code for code in
                                set(blocking_flags + dependency_flags) - known_review)
        reasons = sorted(set(indexing_reasons))
        requires_amendment = bool(bundles or chunk.amendment_context_node_ids or any(
            nodes[n].amendment_role is not None for n in context_nodes
        ) or chunk.amendment_roles or chunk.scope_category == "amendment_quote")
        independent_reasons = list(citation_reasons)
        if chunk.parent_expansion_required:
            independent_reasons.append("PARENT_EXPANSION_REQUIRED")
        if requires_amendment:
            independent_reasons.append("AMENDMENT_CONTEXT_REQUIRED")
        decisions[chunk.chunk_id] = ChunkActivationDecision(
            indexing_eligible=not reasons, retrieval_candidate_eligible=not reasons,
            independent_citation_eligible=not independent_reasons,
            requires_parent_expansion=chunk.parent_expansion_required,
            requires_amendment_context=requires_amendment,
            review_required=bool(blocking_flags or dependency_flags or integrity_errors or verification_errors),
            blocked_reason_codes=reasons,
            citation_blocked_reason_codes=sorted(set(independent_reasons)),
            amendment_context_node_ids=list(chunk.amendment_context_node_ids),
            amendment_target_expressions=list(chunk.amendment_target_expressions),
            amendment_resolution_records=list(chunk.amendment_resolution_records),
            policy_version=POLICY_VERSION, approval_id=approval.approval_id,
            approval_sha256=payload_hash(approval.model_dump(mode="json")),
            document_id=chunk.document_id, source_sha256=chunk.source_sha256,
            chunk_id=chunk.chunk_id, scope_id=chunk.scope_id,
            scope_category=chunk.scope_category, chunk_type=chunk.chunk_type.value,
            amendment_roles=chunk.amendment_roles,
            source_text_sha256=hashlib.sha256(chunk.source_text.encode()).hexdigest(),
            source_spans_sha256=payload_hash([s.model_dump() for s in chunk.source_spans]),
            chunk_payload_sha256=payload_hash(chunk.model_dump(mode="json")),
            context_sha256=context_hash(fragments),
            legal_verification_status="UNVERIFIED" if verification_errors else "VERIFIED",
            structural_status="STRUCTURAL_NEEDS_REVIEW" if integrity_errors else "STRUCTURAL_ACCEPTED",
            embedding_eligibility="BLOCKED" if reasons else "ELIGIBLE",
            retrieval_eligibility="EXCLUDED_FROM_RETRIEVAL" if reasons else "ELIGIBLE",
            review_status=(
                "NEEDS_REVIEW" if blocking_flags or dependency_flags or integrity_errors or verification_errors
                else "TECHNICAL_NOTICE" if chunk.validation_codes else "CLEAR"
            ),
            review_flags=list(chunk.validation_codes), blocking_review_flags=blocking_flags,
            block_reasons=reasons, parent_expansion_required=chunk.parent_expansion_required,
            required_parent_context_ids=[chunk.parent_context_id] if chunk.parent_context_id else [],
            amendment_bundle_requirements=bundles,
            evidence_refs=[approval.decision_source, chunk.source_path, "version-links.json"],
        )
    return DocumentActivation(
        document_id=document.source.document_id, source_sha256=document.source.source_sha256,
        verification_errors=verification_errors, integrity_errors=sorted(set(integrity_errors)),
        decisions=decisions,
    )


def validate_evidence_candidate(
    document: ParsedMarkdownLegalDocument,
    result: MarkdownChunkingResult,
    activation: DocumentActivation,
    chunk_id: str,
    *,
    independent_citation: bool = False,
) -> list:
    """Final evidence boundary: search permission alone never authorizes legal evidence.

    Parent expansion is performed here, not accepted as a caller-supplied boolean.
    Amendment/version bundles remain unsupported and fail closed.
    """
    decision = activation.decisions.get(chunk_id)
    if decision is None:
        raise ChunkingError(["MISSING_ACTIVATION_DECISION"])
    decision = ChunkActivationDecision.model_validate(decision.model_dump())
    chunk = next((c for c in result.retrieval_chunks if c.chunk_id == chunk_id), None)
    if (
        chunk is None or activation.document_id != document.source.document_id
        or activation.source_sha256 != document.source.source_sha256
        or decision.chunk_payload_sha256 != payload_hash(chunk.model_dump(mode="json"))
    ):
        raise ChunkingError(["ACTIVATION_EVIDENCE_MISMATCH"])
    fragments = assemble_context(document, result, chunk_id)
    if decision.context_sha256 != context_hash(fragments):
        raise ChunkingError(["ACTIVATION_CONTEXT_MISMATCH"])
    blockers = set(decision.citation_blocked_reason_codes)
    if not independent_citation:
        blockers.discard("PARENT_EXPANSION_REQUIRED")
    if not decision.retrieval_candidate_eligible or blockers:
        raise ChunkingError(sorted(blockers or {"EVIDENCE_NOT_ELIGIBLE"}))
    if independent_citation and not decision.independent_citation_eligible:
        raise ChunkingError(["INDEPENDENT_CITATION_NOT_ELIGIBLE"])
    return fragments
