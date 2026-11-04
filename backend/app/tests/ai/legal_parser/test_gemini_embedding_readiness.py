"""Deterministic offline integration checks for the Gemini readiness audit."""

import json

from scripts.evaluate_gemini_embedding_readiness import evaluate_corpus


def test_readiness_audit_is_deterministic_and_never_claims_live_tokens(tmp_path):
    corpus = tmp_path / "corpus"
    source = corpus / "source"
    source.mkdir(parents=True)
    (corpus / "version-links.json").write_text(
        json.dumps({"policy": "bundle_amendment_wins", "links": []}), encoding="utf-8"
    )
    (source / "test.md").write_text(
        "---\n"
        'document_number: "TEST/2026/NĐ-CP"\n'
        'title: "Nghị định thử nghiệm"\n'
        'document_type: "Nghị định"\n'
        "ingest: true\n"
        "---\n\n"
        "### Điều 1. Nghĩa vụ\n\n"
        "1. Bên thuê không được trả tiền thuê chậm.\n",
        encoding="utf-8",
    )

    first = evaluate_corpus(corpus)
    second = evaluate_corpus(corpus)

    assert first == second
    assert first["records"]["documents_parsed"] == 1
    assert first["records"]["candidate_inputs"] >= 1
    assert first["records"]["chunks_blocked_from_embedding"] == first["records"]["candidate_inputs"]
    assert first["records"]["retrieval_excluded"] == first["records"]["candidate_inputs"]
    assert first["records"]["token_count_unverified"] == first["records"]["candidate_inputs"]
    assert first["live_api_requests_made"] == 0
    assert first["token_counting"]["status"] == "TOKEN_COUNT_UNVERIFIED"
    assert first["token_counting"]["api_count_tokens_model_support"] == "NOT_TESTED_IN_THIS_OFFLINE_RUN"
    assert first["failures"] == []
