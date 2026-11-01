"""Version-link target resolution tests; source facts are never consolidated."""

from pathlib import Path

import pytest

from app.schemas.legal_parser import AmendmentRole, LegalNode, LegalNodeKind
from app.services.legal_markdown_parser import LegalMarkdownParser


def instruction(text="### Điều 1. Sửa đổi Điều 2"):
    return LegalNode(
        node_id="inst-1", kind=LegalNodeKind.ARTICLE, label_raw="1", title_raw=text,
        scope_id="main", parent_id=None, order=0, source_block_indices=[0],
        canonical_text_span=(0, len(text)), raw_text=text,
        flags=["amendment_instruction"], amendment_role=AmendmentRole.INSTRUCTION,
        amendment_target_expression=text,
    )


def link(amendment="A", target="B", articles=("2",)):
    return {
        "amendment_document": amendment,
        "base_document": target,
        "article_map": [{"amendment_article": "1", "base_articles": list(articles)}],
    }


def resolve(text, links, amendment="A"):
    return LegalMarkdownParser._resolve_amendment_targets([instruction(text)], links, amendment)[0]


def test_exact_article_mapping_resolves_with_json_pointer_provenance():
    result = resolve("### Điều 1. Thay thế Điều 2", [link()])
    assert result.status == "RESOLVED_ARTICLE"
    assert result.target_documents == ["B"]
    assert result.target_articles == ["2"]
    assert result.resolution_level == "document_article"
    assert result.mapping_sources == ["version-links.json#/links/0/article_map/0"]
    assert result.target_detail_status == "not_stated"


def test_clause_target_only_partially_resolves_to_mapped_article():
    result = resolve("Sửa đổi khoản 2 Điều 2 như sau:", [link()])
    assert result.status == "PARTIALLY_RESOLVED"
    assert result.target_articles == ["2"]
    assert result.target_detail_status == "unverified"


def test_missing_mapping_is_unresolved():
    result = resolve("### Điều 1. Sửa đổi Điều 2", [link(articles=("3",))])
    assert result.status == "UNRESOLVED"
    assert result.target_documents == ["B"]
    assert result.target_articles == ["3"]


def test_multiple_target_articles_are_preserved_without_selecting_first():
    result = resolve("### Điều 1. Thay thế một số Điều", [link(articles=("4", "5", "6"))])
    assert result.status == "RESOLVED_ARTICLE"
    assert result.target_articles == ["4", "5", "6"]


def test_multiple_target_documents_are_conflicting_and_unresolved():
    result = resolve("### Điều 1. Thay thế Điều 2", [link(target="B"), link(target="C")])
    assert result.status == "UNRESOLVED"
    assert result.target_documents == ["B", "C"]
    assert result.target_articles == ["2"]


def test_external_amendment_document_link_cannot_resolve_current_record():
    result = resolve("### Điều 1. Thay thế Điều 2", [link(amendment="other")], amendment="A")
    assert result.status == "UNRESOLVED"
    assert result.mapping_sources == []


def test_target_classification_uses_explicit_source_and_corpus_membership():
    node = instruction("Sửa đổi Điều 2 của Nghị định số 95/2024/NĐ-CP")
    result = LegalMarkdownParser._resolve_amendment_targets([node], [], "A")[0]
    classified = LegalMarkdownParser._classify_target_evidence(
        result, [node], {"95/2024/NĐ-CP"},
    )
    assert classified.target_classification == "TARGET_IN_CORPUS"
    start = node.raw_text.index("95/2024/NĐ-CP")
    assert classified.target_reference_spans == [(start, start + len("95/2024/NĐ-CP"))]
    assert "amendment_instruction_source_text" in classified.classification_evidence


def test_explicit_target_outside_corpus_is_not_treated_as_verified():
    node = instruction("Sửa đổi Điều 2 của Nghị định số 999/2099/NĐ-CP")
    result = LegalMarkdownParser._resolve_amendment_targets([node], [], "A")[0]
    classified = LegalMarkdownParser._classify_target_evidence(result, [node], {"95/2024/NĐ-CP"})
    assert classified.target_classification == "TARGET_OUTSIDE_CORPUS"
    assert classified.status == "UNRESOLVED"


def test_ambiguous_multiple_targets_remain_unresolved():
    node = instruction("Sửa đổi Điều 2 theo Nghị định số 95/2024/NĐ-CP và Nghị định số 999/2099/NĐ-CP")
    result = LegalMarkdownParser._resolve_amendment_targets([node], [], "A")[0]
    classified = LegalMarkdownParser._classify_target_evidence(result, [node], {"95/2024/NĐ-CP"})
    assert classified.target_classification == "PARTIALLY_RESOLVED"
    assert len(classified.target_reference_spans) == 2


def test_corpus_resolution_counts_and_warning_gate_are_consistent():

    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not corpus.exists():
        pytest.skip("requires legal corpus sources, excluded from clean MVP PR")

    report = LegalMarkdownParser().parse_corpus(corpus)
    assert report.parser_version == "legal-markdown-parser-v0.2.6"
    states = [r.status for d in report.documents for r in d.amendment_resolutions]
    assert states.count("RESOLVED_ARTICLE") == 29
    assert states.count("PARTIALLY_RESOLVED") == 91
    assert states.count("UNRESOLVED") == 130
    assert all(d.parser_version == report.parser_version for d in report.documents)
    warning_nodes = {
        issue.node_id
        for doc in report.documents
        for issue in doc.issues
        if issue.code == "amendment_instruction_target_unverified"
    }
    resolved_nodes = {
        resolution.instruction_node_id
        for doc in report.documents
        for resolution in doc.amendment_resolutions
        if resolution.status == "RESOLVED_ARTICLE"
    }
    assert not warning_nodes.intersection(resolved_nodes)
    assert len(warning_nodes) == 221
    assert sum(len(d.issues) for d in report.documents) == 221
    for doc in report.documents:
        node_ids = {node.node_id for node in doc.nodes}
        assert all(item.instruction_node_id in node_ids for item in doc.amendment_resolutions)
        assert all(
            source.startswith("version-links.json#/links/")
            for item in doc.amendment_resolutions
            for source in item.mapping_sources
        )


def test_v024_exported_issue_audit_remains_historical_and_unchanged():
    import json
    from collections import Counter
    from pathlib import Path

    audit_path = Path(__file__).parents[5] / "docs" / "ai" / "LEGAL_MARKDOWN_PARSER_V024_ISSUE_AUDIT.jsonl"
    if not audit_path.is_file():
        pytest.skip("historical parser audit artifact is excluded from clean MVP PR")
    exported = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]

    assert len(exported) == 283
    assert {record["parser_version"] for record in exported} == {
        "legal-markdown-parser-v0.2.4"
    }
    assert Counter(record["issue_code"] for record in exported) == {
        "amendment_instruction_target_unverified": 221,
        "unclassified_markdown_heading": 25,
        "orphan_point": 26,
        "appendix_numbered_structure_unresolved": 11,
    }


def test_v025_issue_audit_matches_current_parser_and_appendix_warning_delta():
    import json
    from collections import Counter
    from pathlib import Path

    audit_path = Path(__file__).parents[5] / "docs" / "ai" / "LEGAL_MARKDOWN_PARSER_V025_ISSUE_AUDIT.jsonl"
    if not audit_path.is_file():
        pytest.skip("historical parser audit artifact is excluded from clean MVP PR")
    exported = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
    assert len(exported) == 233
    assert {record["parser_version"] for record in exported} == {
        "legal-markdown-parser-v0.2.5"
    }
    assert Counter(record["issue_code"] for record in exported) == {
        "amendment_instruction_target_unverified": 221,
        "unclassified_markdown_heading": 7,
        "orphan_point": 5,
    }


def test_v026_issue_audit_matches_current_parser_and_structural_warning_delta():
    import json
    from collections import Counter
    from pathlib import Path

    audit_path = Path(__file__).parents[5] / "docs" / "ai" / "LEGAL_MARKDOWN_PARSER_V026_ISSUE_AUDIT.jsonl"
    corpus = Path(__file__).resolve().parents[4] / "data/legal-corpus"
    if not corpus.exists() or not audit_path.is_file():
        pytest.skip("requires legal corpus sources and audit artifacts, excluded from clean MVP PR")
    from scripts.export_markdown_parser_issue_audit import build_audit

    exported = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
    assert exported == build_audit(corpus)
    assert len(exported) == 221
    assert {record["parser_version"] for record in exported} == {
        "legal-markdown-parser-v0.2.6"
    }
    assert Counter(record["issue_code"] for record in exported) == {
        "amendment_instruction_target_unverified": 221,
    }


def test_resolver_provenance_points_to_version_links_and_keeps_verification_separate():
    result = resolve("### Điều 1. Thay thế Điều 2", [link()])

    assert result.mapping_sources == ["version-links.json#/links/0/article_map/0"]
    assert result.target_detail_status == "not_stated"
    assert result.status == "RESOLVED_ARTICLE"
