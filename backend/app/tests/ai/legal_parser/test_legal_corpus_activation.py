"""Activation is source-bound; document approval never clears structural review."""

from copy import deepcopy

import pytest

from app.services.legal_chunker import ChunkingError
from app.services.legal_corpus_activation import evaluate_corpus_activation
from app.services.legal_embedding_input import build_document_embedding_input
from app.tests.ai.legal_parser.activation_fixtures import approved_corpus


def test_ordinary_verified_provision_activates_without_mutating_parser_or_chunker(tmp_path):
    doc, result, approval = approved_corpus(tmp_path)
    original = deepcopy((doc, result))
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    assert activation.verification_errors == activation.integrity_errors == []
    chunk = result.retrieval_chunks[0]
    request = build_document_embedding_input(doc, result, chunk.chunk_id, activation=activation)
    assert request.eligibility == request.retrieval_eligibility == "ELIGIBLE"
    assert request.legal_effect_verification == "VERIFIED"
    assert request.token_count_status == "TOKEN_COUNT_UNVERIFIED"
    assert (doc, result) == original
    assert activation == evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)


@pytest.mark.parametrize("defect,reason", [
    ("file", "SOURCE_FILE_HASH_MISMATCH"),
    ("hash", "SOURCE_SNAPSHOT_MISMATCH"),
    ("document", "DOCUMENT_NOT_APPROVED"),
    ("version", "LEGAL_VERSION_METADATA_MISMATCH"),
    ("links", "VERSION_LINKS_MISMATCH"),
    ("algorithm", "ALGORITHM_VERSION_MISMATCH"),
])
def test_mismatched_evidence_blocks(tmp_path, defect, reason):
    doc, result, approval = approved_corpus(tmp_path)
    if defect == "file":
        (tmp_path / "source/test.md").write_bytes(b"changed")
    elif defect == "hash":
        doc.source.source_sha256 = "0" * 64
    elif defect == "document":
        doc.source.document_id = "unknown"
    elif defect == "version":
        doc.document_metadata["effective_from"] = "2025-01-01"
    elif defect == "links":
        (tmp_path / "version-links.json").write_text("{}")
    else:
        doc.parser_version = "unsupported"
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    assert reason in activation.verification_errors
    assert all(d.embedding_eligibility == "BLOCKED" for d in activation.decisions.values())


def test_structural_tampering_and_stale_decisions_fail_closed(tmp_path):
    doc, result, approval = approved_corpus(tmp_path)
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    result.retrieval_chunks[0] = result.retrieval_chunks[0].model_copy(update={"clause_number": "99"})
    with pytest.raises(ChunkingError, match="ACTIVATION_EVIDENCE_MISMATCH"):
        build_document_embedding_input(doc, result, result.retrieval_chunks[0].chunk_id, activation=activation)
    invalid = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    assert "CROSS_SCOPE_OR_WRONG_CLAUSE_NUMBER" in invalid.integrity_errors
    assert all(d.embedding_eligibility == "BLOCKED" for d in invalid.decisions.values())


def test_affected_base_article_requires_bundle_but_sibling_stays_eligible(tmp_path):
    links = [{"base_document": "TEST", "amendment_document": "AMEND", "effective_from": "2026-01-01",
              "article_map": [{"amendment_article": "1", "base_articles": ["1"]}]}]
    doc, result, approval = approved_corpus(tmp_path, links=links, body=(
        "### Điều 1. Đã sửa\n\n1. Quy định gốc.\n\n### Điều 2. Khác\n\n1. Không bị sửa.\n"
    ))
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    for chunk in result.retrieval_chunks:
        decision = activation.decisions[chunk.chunk_id]
        if chunk.article_number == "1":
            assert "AMENDED_PROVISION_REQUIRES_VERSION_BUNDLE" in decision.citation_blocked_reason_codes
            assert decision.amendment_bundle_requirements
        else:
            assert decision.embedding_eligibility == "ELIGIBLE"


def test_review_flags_are_preserved_and_heading_is_not_evidence(tmp_path):
    doc, result, approval = approved_corpus(tmp_path, body=(
        "### Điều 1. Điều kiện\n\n1. Bên thuê đáp ứng:\n\na) Không trả chậm.\n\nb) Trả đúng hạn.\n"
    ))
    chunk = result.retrieval_chunks[0]
    changed = chunk.model_copy(update={"validation_codes": ["UNKNOWN_CONTEXT_REVIEW"]})
    result.retrieval_chunks[0] = changed
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    decision = activation.decisions[chunk.chunk_id]
    assert decision.review_flags == decision.blocking_review_flags == ["UNKNOWN_CONTEXT_REVIEW"]
    assert decision.indexing_eligible
    assert not decision.independent_citation_eligible


def test_quote_and_instruction_are_never_consolidated(tmp_path):
    doc, result, approval = approved_corpus(tmp_path, body=(
        '### Điều 1. Sửa đổi Điều 2 của Luật số 99/2020/QH14\n\n'
        '1. Sửa đổi khoản 1 Điều 2 như sau:\n\n“1. Không được thu tiền.\n\n'
        'a) Trừ trường hợp có thỏa thuận.”\n'
    ))
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    quoted = [c for c in result.retrieval_chunks if c.scope_category == "amendment_quote"]
    assert quoted
    for c in quoted:
        d = activation.decisions[c.chunk_id]
        assert d.indexing_eligible
        assert not d.independent_citation_eligible
        assert "QUOTED_PROVISION_NOT_CONSOLIDATED" in d.citation_blocked_reason_codes
        assert c.amendment_context_node_ids
    assert all(d.indexing_eligible for d in activation.decisions.values())


def test_split_child_keeps_parent_expansion_and_heading_only_is_blocked(tmp_path):
    from app.schemas.legal_chunker import MarkdownChunkingPolicy
    from app.services.legal_markdown_chunker import chunk_markdown

    doc, _, approval = approved_corpus(tmp_path, body=(
        "### Điều 1. Điều kiện\n\n1. Không thu quá mức.\n\n2. Trừ trường hợp đặc biệt.\n"
    ))
    result = chunk_markdown(doc, corpus_revision="synthetic", policy=MarkdownChunkingPolicy(
        min_tokens=1, target_tokens=2, soft_max_tokens=3, hard_max_tokens=900,
    ))
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    heading = next(c for c in result.retrieval_chunks if c.context_only)
    assert "HEADING_ONLY_CONTEXT" in activation.decisions[heading.chunk_id].citation_blocked_reason_codes
    child = next(c for c in result.retrieval_chunks if c.clause_number == "1")
    prepared = build_document_embedding_input(doc, result, child.chunk_id, activation=activation)
    assert prepared.eligibility == "ELIGIBLE"
    assert prepared.review_flags == ["SOFT_LIMIT_EXCEEDED"]
    assert prepared.activation_decision.parent_expansion_required
    assert prepared.activation_decision.required_parent_context_ids == [child.parent_context_id]
    assert any("Trừ trường hợp" in f.text for f in prepared.generation_context)


@pytest.mark.parametrize("update", [
    {"source_text": "invented law"},
    {"parent_context_id": "missing"},
    {"scope_id": "missing-scope"},
])
def test_source_parent_and_scope_corruption_cannot_activate(tmp_path, update):
    doc, result, approval = approved_corpus(tmp_path)
    result.retrieval_chunks[0] = result.retrieval_chunks[0].model_copy(update=update)
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    assert activation.integrity_errors
    assert all(d.embedding_eligibility == "BLOCKED" for d in activation.decisions.values())


def test_review_in_expanded_parent_is_local_and_not_silently_ignored(tmp_path):
    from app.schemas.legal_chunker import MarkdownChunkingPolicy
    from app.services.legal_markdown_chunker import chunk_markdown

    doc, _, approval = approved_corpus(tmp_path, body=(
        "### Điều 1. Chung\n\n1. Không trả chậm.\n\n2. Ngoại lệ cần review.\n\n"
        "### Điều 2. Độc lập\n\n1. Được nhận bàn giao.\n"
    ))
    result = chunk_markdown(doc, corpus_revision="synthetic", policy=MarkdownChunkingPolicy(
        min_tokens=1, target_tokens=2, soft_max_tokens=3, hard_max_tokens=900,
    ))
    affected = next(i for i, c in enumerate(result.retrieval_chunks) if c.article_number == "1" and c.clause_number == "2")
    result.retrieval_chunks[affected] = result.retrieval_chunks[affected].model_copy(
        update={"validation_codes": ["UNKNOWN_CONTEXT_REVIEW"]}
    )
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    for chunk in result.retrieval_chunks:
        decision = activation.decisions[chunk.chunk_id]
        if chunk.article_number == "1":
            assert "CONTEXT_REVIEW:UNKNOWN_CONTEXT_REVIEW" in decision.citation_blocked_reason_codes
        elif not chunk.context_only:
            assert decision.embedding_eligibility == "ELIGIBLE"


def test_malformed_ast_cycle_fails_closed_without_traversal_hang(tmp_path):
    doc, result, approval = approved_corpus(tmp_path)
    doc.nodes[-1].parent_id = doc.nodes[-1].node_id
    decision = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    assert "PARENT_CYCLE" in decision.integrity_errors
    assert all(d.embedding_eligibility == "BLOCKED" for d in decision.decisions.values())


def test_empty_amendment_map_does_not_declare_all_base_articles_unaffected(tmp_path):
    doc, result, approval = approved_corpus(tmp_path, links=[{
        "base_document": "TEST", "amendment_document": "AMEND",
        "effective_from": "2026-01-01", "article_map": [],
    }])
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    assert "AMENDED_DOCUMENT_MAPPING_INCOMPLETE" in activation.verification_errors
    assert all(d.embedding_eligibility == "BLOCKED" for d in activation.decisions.values())


def test_evidence_boundary_requires_expansion_and_never_promotes_navigation(tmp_path):
    from app.schemas.legal_chunker import MarkdownChunkingPolicy
    from app.services.legal_corpus_activation import validate_evidence_candidate
    from app.services.legal_markdown_chunker import chunk_markdown

    doc, _, approval = approved_corpus(tmp_path, body=(
        "### Điều 1. Quyền\n\n1. Được nhận nhà.\n\n2. Trừ trường hợp đặc biệt.\n"
    ))
    result = chunk_markdown(doc, corpus_revision="synthetic", policy=MarkdownChunkingPolicy(
        min_tokens=1, target_tokens=2, soft_max_tokens=3, hard_max_tokens=900,
    ))
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    for c in result.retrieval_chunks:
        d = activation.decisions[c.chunk_id]
        assert d.indexing_eligible and d.retrieval_candidate_eligible
        assert not d.independent_citation_eligible
        if c.context_only:
            with pytest.raises(ChunkingError, match="HEADING_ONLY_CONTEXT"):
                validate_evidence_candidate(doc, result, activation, c.chunk_id)
        else:
            fragments = validate_evidence_candidate(doc, result, activation, c.chunk_id)
            assert any("Trừ trường hợp" in f.text for f in fragments)
            assert len({(f.scope_id, f.span.start, f.span.end) for f in fragments}) == len(fragments)
            with pytest.raises(ChunkingError, match="PARENT_EXPANSION_REQUIRED"):
                validate_evidence_candidate(doc, result, activation, c.chunk_id, independent_citation=True)


def test_unknown_review_code_is_not_silently_indexed(tmp_path):
    doc, result, approval = approved_corpus(tmp_path)
    result.retrieval_chunks[0] = result.retrieval_chunks[0].model_copy(
        update={"validation_codes": ["FUTURE_AMBIGUOUS_SCOPE"]}
    )
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    d = activation.decisions[result.retrieval_chunks[0].chunk_id]
    assert not d.indexing_eligible
    assert "UNSUPPORTED_REVIEW:FUTURE_AMBIGUOUS_SCOPE" in d.blocked_reason_codes


def test_citation_permission_cannot_be_promoted_by_copy(tmp_path):
    from app.schemas.legal_activation import ChunkActivationDecision

    doc, result, approval = approved_corpus(tmp_path)
    activation = evaluate_corpus_activation(doc, result, approval=approval, corpus_root=tmp_path)
    decision = activation.decisions[result.retrieval_chunks[0].chunk_id]
    assert decision.indexing_eligible
    assert not decision.independent_citation_eligible
    promoted = decision.model_copy(update={"independent_citation_eligible": True})
    with pytest.raises(ValueError, match="independent citation"):
        ChunkActivationDecision.model_validate(promoted.model_dump())
