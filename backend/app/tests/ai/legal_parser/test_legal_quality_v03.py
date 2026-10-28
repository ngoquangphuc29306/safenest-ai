"""Source-anchored regressions from the pinned 1,000-row corpus trial."""

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from app.schemas.legal_chunker import ChunkValidationStatus
from app.schemas.legal_parser import LegalHtmlSource, LegalNodeKind, ParserStatus
from app.services.legal_chunker import LegalChunker
from app.services.legal_corpus_pipeline import LegalCorpusPipeline, PipelineConfigurationError
from app.services.legal_parser import PARSER_VERSION, LegalHtmlParser

FIXTURES = Path(__file__).parent / "fixtures" / "real_html"
REVISION = "8977887f17be2defae4c5171d55562e1cde7d695"
SOURCE_HASHES = {
    "0b4449c0-7697-11f1-8932-e3b9843b9274": "ad2229f8d0802401b2e01eff8526de422a6e26abe2f7f70d9b40533c28057b17",
    "103223": "ff84e18d75593a0dd31ea5cc3da29300d594d97f7dce216eb279944c849d930a",
    "100019": "c950ef663f54c1d5f49c7cf87b9da8b2e75d79bc159697660aea0c9e4ba66e7e",
    "100164": "fa74346d4780f8670953dc7501db17e231c8dbb9a33aeb7288bb7d62b168cb6f",
    "119330": "54edcf0645d88edbb7c253c1d893fe1cd0d673a8f1033fc65fe30ea51f572f75",
}


def source_document(document_id: str):
    raw = (FIXTURES / f"{document_id}.html").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SOURCE_HASHES[document_id]
    return LegalHtmlParser().parse(
        LegalHtmlSource(document_id=document_id, raw_html=raw, dataset_revision=REVISION)
    )


def test_named_attached_regulation_has_separate_scope_but_stays_under_review() -> None:
    document = source_document("103223")
    articles = [node for node in document.nodes if node.kind is LegalNodeKind.ARTICLE]
    article_ones = [node for node in articles if node.label_raw == "1"]
    assert len(article_ones) == 2
    assert len({node.scope_id for node in article_ones}) == 2
    assert "duplicate_article_number_within_scope" not in {issue.code for issue in document.issues}
    assert "multiple_document_scopes_detected" in {issue.code for issue in document.issues}
    assert document.status is ParserStatus.NEEDS_REVIEW


def test_real_numeric_table_remains_structured_and_under_review() -> None:
    document = source_document("0b4449c0-7697-11f1-8932-e3b9843b9274")
    tables = [block for block in document.blocks if block.table_rows]
    assert tables
    assert any("0,3" in cell.text for block in tables for row in block.table_rows for cell in row.cells)
    assert "table_parse_uncertain" in {issue.code for issue in document.issues}
    assert document.status is ParserStatus.NEEDS_REVIEW


def test_direct_quoted_point_stays_unresolved_without_invented_clause() -> None:
    document = source_document("119330")
    assert "quoted_point_parent_unresolved" in {issue.code for issue in document.issues}
    assert document.status is ParserStatus.NEEDS_REVIEW
    assert any("15 ngày" in block.text for block in document.blocks)


def test_unclassified_roman_headings_and_prose_remain_quarantined() -> None:
    document = source_document("100019")
    assert document.status is ParserStatus.ACCEPTED_FOR_CHUNKING
    result = LegalChunker().chunk(document, corpus_revision=REVISION)
    assert result.validation_status is ChunkValidationStatus.NEEDS_REVIEW
    assert "UNRESOLVED_STRUCTURE" in result.validation_codes
    assert "UNKNOWN_NODE_IN_CLAUSE" in result.validation_codes
    owned = [index for chunk in result.retrieval_chunks for index in chunk.source_block_indices]
    assert sorted(owned) == list(range(len(document.blocks)))
    assert any("I. Đối tượng áp dụng" in chunk.source_text for chunk in result.retrieval_chunks)


def test_real_bulleted_clause_preserves_numbers_and_stays_under_review() -> None:
    document = source_document("100164")
    result = LegalChunker().chunk(document, corpus_revision=REVISION)
    assert result.validation_status is ChunkValidationStatus.NEEDS_REVIEW
    text = "\n".join(chunk.source_text for chunk in result.retrieval_chunks)
    for value in ("20,3", "18,6", "17,6", "không quá 22 người", "Riêng năm 2015"):
        assert value in text
    assert all(not chunk.production_citation_eligible for chunk in result.retrieval_chunks)


def test_parent_context_tampering_is_detected_against_real_source_blocks() -> None:
    document = source_document("100164")

    class CorruptingChunker(LegalChunker):
        def _add_parent(self, article, subtree):
            super()._add_parent(article, subtree)
            parent = self.parents[-1]
            self.parents[-1] = parent.model_copy(
                update={"source_text": parent.source_text.replace("20,3", "20,8")}
            )

    result = CorruptingChunker().chunk(document, corpus_revision=REVISION)
    assert "PARENT_SOURCE_TEXT_MISMATCH" in result.validation_codes
    assert result.validation_status is ChunkValidationStatus.NEEDS_REVIEW


def test_pipeline_rejects_prior_version_checkpoint_without_overwriting_output(tmp_path) -> None:
    metadata = tmp_path / "metadata.jsonl"
    content = tmp_path / "content.jsonl"
    output = tmp_path / "output"
    metadata.write_text(json.dumps({"id": "one"}) + "\n", encoding="utf-8")
    content.write_text(
        json.dumps({"id": "one", "content_html": "<p>Điều 1. A</p>"}) + "\n",
        encoding="utf-8",
    )
    LegalCorpusPipeline(output, source="local", revision="local:test").run(
        metadata_file=metadata, content_file=content
    )
    assert json.loads((output / "run_manifest.json").read_text(encoding="utf-8"))[
        "parser_version"
    ] == PARSER_VERSION
    exported = (output / "documents.jsonl").read_bytes()
    with sqlite3.connect(output / "checkpoint.sqlite") as db:
        db.execute(
            "UPDATE run_info SET value=? WHERE key='pipeline_fingerprint'", ("prior-version",)
        )
        db.commit()
    with pytest.raises(PipelineConfigurationError, match="pipeline version differs"):
        LegalCorpusPipeline(output, source="local", revision="local:test", resume=True).run(
            metadata_file=metadata, content_file=content
        )
    assert (output / "documents.jsonl").read_bytes() == exported
