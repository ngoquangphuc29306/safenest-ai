"""Mock-SDK checks for the separately authorized Phase 1C diagnostic."""

import hashlib
import json
from uuid import UUID

import httpx
import pytest
from google import genai

from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from scripts import gemini_semantic_lite_phase1c as diagnostic


def clause():
    text = "Bên thuê phải báo trước 20 ngày nếu chấm dứt hợp đồng"
    return ContractClause(
        contract_id=UUID(int=1), clause_id="synthetic-phase1c", source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="unclassified", legal_issues=[], review_flags=[],
        source_segments=[ClauseSourceSegment(
            page_number=1, block_index=0, start_offset=0, end_offset=len(text),
            source_text=text, source_sha256=hashlib.sha256(text.encode()).hexdigest(),
        )],
    )


def binding():
    return {"contract_id": str(UUID(int=1)), "ocr_run_id": str(UUID(int=2)),
            "clause_id": "synthetic-phase1c", "source_identity_sha256": "a" * 64,
            "source_preflight": "pass", "evaluation_partition": {"is_held_out": False}}


def prepare(monkeypatch, tmp_path):
    monkeypatch.setattr(diagnostic, "ARTIFACT_DIRECTORY", tmp_path)
    monkeypatch.setattr(diagnostic, "load_reviewed_clause", lambda _path: (clause(), binding()))
    monkeypatch.setattr(diagnostic.logging, "disable", lambda _level: None)
    monkeypatch.setattr("sys.argv", ["gemini_semantic_lite_phase1c"])
    diagnostic.main()


def test_offline_preparation_serializes_real_sdk_without_live_client(monkeypatch, tmp_path, capsys):
    prepare(monkeypatch, tmp_path)
    printed = json.loads(capsys.readouterr().out)
    assert printed["sdk_mock"] == "pass" and printed["request_count"] == 0
    saved = json.loads((tmp_path / f"{diagnostic.PREFIX}_preparation.json").read_text())
    assert saved["limits"] == {"count_tokens": 1, "generate_content": 1, "retries": 0,
                               "input_tokens": 1024, "output_tokens": 1024, "timeout_ms": 30000}
    assert saved["sdk_mock"]["schema_sha256"] == saved["schema_sha256"]
    assert not list(tmp_path.glob("*ledger*")) and not list(tmp_path.glob("*result*"))
    review = json.loads((tmp_path / f"{diagnostic.PREFIX}_human_review.json").read_text())
    assert review["issues"] == review["queries"] == []
    assert review["whole_clause_completeness"] is None


@pytest.mark.parametrize(("generate_status", "count", "expected_calls", "status"), [
    (200, 423, 2, "validated"), (400, 423, 2, "failed"),
    (200, 1025, 1, "failed"),
])
def test_live_cli_with_mock_transport_enforces_budget_and_grounding(
    monkeypatch, tmp_path, capsys, generate_status, count, expected_calls, status,
):
    import dotenv

    prepare(monkeypatch, tmp_path)
    capsys.readouterr()
    monkeypatch.setattr("sys.argv", ["gemini_semantic_lite_phase1c", "--execute-live-authorized"])
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    original_client = genai.Client

    def handle(request):
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": count})
        if generate_status == 400:
            return httpx.Response(400, json={"error": {
                "code": 400, "status": "INVALID_ARGUMENT", "message": "private provider payload",
            }})
        text = clause().source_text
        query = f"Pháp luật quy định {text} như thế nào?"
        return httpx.Response(200, json={
            "candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [{
                "text": json.dumps({"status": "ready", "issues": [{
                    "issue_code": "termination_notice", "exact_quote": text,
                }], "queries": [{"text": query, "issue_indexes": [0]}]}, ensure_ascii=False),
            }]}}], "usageMetadata": {"promptTokenCount": 423,
                                      "candidatesTokenCount": 100, "totalTokenCount": 523},
        })

    def mocked_client(**kwargs):
        assert kwargs["vertexai"] is False
        assert kwargs["http_options"].api_version == "v1beta"
        assert kwargs["http_options"].retry_options.attempts == 1
        if "transport" not in kwargs["http_options"].client_args:
            kwargs["http_options"].client_args["transport"] = httpx.MockTransport(handle)
        return original_client(**kwargs)

    monkeypatch.setattr(genai, "Client", mocked_client)
    diagnostic.main()
    output = capsys.readouterr().out
    assert "offline-placeholder" not in output and "private provider payload" not in output
    assert clause().source_text not in output
    result = json.loads((tmp_path / f"{diagnostic.PREFIX}_result.json").read_text())
    assert result["status"] == status and result["request_count"] == expected_calls
    assert len((tmp_path / f"{diagnostic.PREFIX}_ledger.jsonl").read_text().splitlines()) == expected_calls
    assert result["http_statuses"] == ([200] if expected_calls == 1 else [200, generate_status])
    if status == "validated":
        assert result["lite_dto_validation"] == "pass"
        assert result["v2_grounding_status"] == "ready"
        assert result["quote_bindings"][0]["result"] == "unique_exact_match"
        review = json.loads((tmp_path / f"{diagnostic.PREFIX}_human_review.json").read_text())
        assert review["issues"][0]["decision"] is None
        assert review["queries"][0]["decision"] is None
    else:
        assert not result["http_schema_accepted"]
        assert "private provider payload" not in json.dumps(result)


def test_existing_ledger_blocks_second_execution_before_credentials(monkeypatch, tmp_path):
    prepare(monkeypatch, tmp_path)
    monkeypatch.setattr("sys.argv", ["gemini_semantic_lite_phase1c", "--execute-live-authorized"])
    (tmp_path / f"{diagnostic.PREFIX}_ledger.jsonl").touch()
    with pytest.raises(ValueError, match="already_reserved"):
        diagnostic.main()


def test_saved_blocked_proposal_still_gets_blank_private_review_rows(tmp_path):
    source = clause()
    bound = binding()
    saved = {**bound, "schema_sha256": "b" * 64, "lite_dto_validation": "pass",
             "status": "blocked", "plan": {"review_flags": ["LITE_QUOTE_GROUNDING_FAILED"]},
             "proposal": {"issues": [{"issue_code": "termination_notice",
                                      "exact_quote": "Bên thuê"}],
                          "queries": [{"text": "Pháp luật quy định Bên thuê phải báo trước "
                                               "20 ngày như thế nào?", "issue_indexes": [0]}]}}
    (tmp_path / f"{diagnostic.PREFIX}_result.json").write_text(json.dumps(saved), encoding="utf-8")
    summary = diagnostic.reconcile_saved_review(tmp_path, clause=source, binding=bound)
    review = json.loads((tmp_path / f"{diagnostic.PREFIX}_human_review.json").read_text())
    assert summary["request_count"] == 0 and summary["rejected_quote_count"] == 1
    assert review["issues"][0]["source_binding"]["reason_code"] == "quote_omits_source_qualifier"
    assert review["issues"][0]["decision"] is None
    assert review["queries"][0]["decision"] is None
    assert review["queries"][0]["issue_bindings_valid"]
