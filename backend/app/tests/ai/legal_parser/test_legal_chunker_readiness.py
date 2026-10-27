from app.schemas.legal_parser import LegalHtmlSource, ParserStatus
from app.services.legal_parser import LegalHtmlParser
from scripts.legal_chunker_readiness import audit_document, audit_file


def parse(html: str):
    return LegalHtmlParser().parse(
        LegalHtmlSource(document_id="readiness-test", raw_html=html.encode("utf-8"))
    )


def test_clean_parser_artifact_is_structurally_ready_but_not_legally_approved() -> None:
    result = audit_document(parse("<p>Điều 1. Phạm vi</p><p>1. Nội dung.</p>"))

    assert result["assessment"] == "STRUCTURALLY_ACCEPTED"
    assert result["ready_for_experimental_chunking"] is True
    assert result["content_fidelity_verified"] is False
    assert result["legal_corpus_approved"] is False


def test_review_and_rejected_parser_statuses_fail_closed() -> None:
    reviewed = parse("<p>Điều 1. A</p><p>Điều 1. B</p>")
    rejected = parse("")

    assert reviewed.status is ParserStatus.NEEDS_REVIEW
    assert audit_document(reviewed)["ready_for_experimental_chunking"] is False
    assert audit_document(rejected)["assessment"] == "REJECTED"


def test_invalid_artifact_is_reported_without_acceptance(tmp_path) -> None:
    artifact = tmp_path / "bad.json"
    artifact.write_text('{"source": "invalid"}', encoding="utf-8")

    result = audit_file(artifact)

    assert result["assessment"] == "INSUFFICIENT_EVIDENCE"
    assert result["ready_for_experimental_chunking"] is False
    assert result["blocking_errors"][0]["code"] == "INVALID_PARSER_ARTIFACT"


def test_parent_cycle_is_detected_even_if_parser_status_claims_acceptance() -> None:
    document = parse("<p>Điều 1. A</p><p>1. B</p>")
    article, clause = document.nodes
    cycled = document.model_copy(
        update={
            "nodes": [
                article.model_copy(update={"parent_id": clause.node_id}),
                clause.model_copy(update={"parent_id": article.node_id}),
            ],
            "status": ParserStatus.ACCEPTED_FOR_CHUNKING,
            "issues": [],
        }
    )

    result = audit_document(cycled)

    assert result["assessment"] == "REJECTED"
    assert {item["code"] for item in result["blocking_errors"]} >= {"PARENT_CYCLE"}
