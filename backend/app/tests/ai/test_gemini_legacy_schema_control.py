"""Offline-only checks for the isolated legacy-schema request control."""

import copy
import hashlib
import json
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from google import genai
from google.genai import types

from app.integrations.ai.gemini_legal_queries import _Candidate
from app.integrations.ai.gemini_semantic_query_planner import SemanticPlanProposal
from app.integrations.ai.runtime import GeminiRuntime
from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from scripts.gemini_legacy_schema_control import (
    COUNT_OPERATION,
    GENERATION_OPERATION,
    MODEL,
    capture_envelopes,
    execute_control,
)


def clause():
    text = "Bên thuê phải thông báo trước 20 ngày khi chấm dứt hợp đồng."
    return ContractClause(
        contract_id=UUID(int=1), clause_id="synthetic-legacy-control", source_text=text,
        page_number=1, block_index=0, start_offset=0, end_offset=len(text),
        clause_type="unclassified", legal_issues=[], review_flags=[],
        source_segments=[ClauseSourceSegment(
            page_number=1, block_index=0, start_offset=0, end_offset=len(text),
            source_text=text, source_sha256=hashlib.sha256(text.encode()).hexdigest(),
        )],
    )


def sdk_client(handle):
    return genai.Client(
        vertexai=False, api_key="offline-placeholder",
        http_options=types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com/", api_version="v1beta",
            timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"transport": httpx.MockTransport(handle)},
        ),
    )


def test_actual_sdk_wire_diff_is_only_response_json_schema():
    records = []
    baseline, control = capture_envelopes(clause())
    original = SemanticPlanProposal.model_json_schema()

    def handle(request):
        assert str(request.url) == f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
        records.append(json.loads(request.content))
        return httpx.Response(200, json={"candidates": []})

    with sdk_client(handle) as client:
        client.models.generate_content(**baseline)
        client.models.generate_content(**control)
    expected = copy.deepcopy(records[0])
    assert expected["generationConfig"]["responseJsonSchema"] != _Candidate.model_json_schema()
    expected["generationConfig"]["responseJsonSchema"] = _Candidate.model_json_schema()
    assert records[1] == expected
    assert baseline["contents"] == control["contents"]
    assert records[1]["generationConfig"]["maxOutputTokens"] == 384
    assert records[1]["generationConfig"]["responseMimeType"] == "application/json"
    assert "responseSchema" not in records[1]["generationConfig"]
    assert "temperature" not in records[1]["generationConfig"]
    assert SemanticPlanProposal.model_json_schema() == original


@pytest.mark.parametrize(("http_status", "count", "text", "finish", "expected"), [
    (200, 423, '{"status":"ready","legal_issues":["termination"],"queries":["Cần thông báo chấm dứt như thế nào?"]}', "STOP", "legacy_dto_valid"),
    (400, 423, None, None, "request_failed"),
    (503, 423, None, None, "request_failed"),
    (200, 1025, None, None, "request_failed"),
    (200, 423, '{"status":', "MAX_TOKENS", "output_budget_exhausted"),
    (200, 423, '{"status":', "STOP", "legacy_response_invalid"),
    (200, 423, '{"status":"ready","legal_issues":[],"queries":["a","b","c","d"]}', "STOP", "legacy_response_invalid"),
])
def test_control_uses_only_legacy_validator_and_bounded_calls(
    monkeypatch, http_status, count, text, finish, expected,
):
    operations, reservations, events, wire_inputs = [], [], [], []

    def forbidden_v2_validation(*_args, **_kwargs):
        pytest.fail("Legacy response must never enter SemanticPlanProposal validation")

    monkeypatch.setattr(SemanticPlanProposal, "model_validate", forbidden_v2_validation)

    def handle(request):
        operation = request.url.path.rsplit(":", 1)[-1]
        operations.append(operation)
        body = json.loads(request.content)
        wire_inputs.append(body["contents"])
        if operation == "countTokens":
            return httpx.Response(200, json={"totalTokens": count})
        assert operation == "generateContent"
        assert body["generationConfig"]["responseJsonSchema"] == _Candidate.model_json_schema()
        if http_status != 200:
            return httpx.Response(http_status, json={"error": {
                "code": http_status, "status": "INVALID_ARGUMENT" if http_status == 400 else "UNAVAILABLE",
                "message": "private provider payload must not escape",
            }})
        return httpx.Response(200, json={
            "candidates": [{"content": {"role": "model", "parts": [{"text": text}]},
                            "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 430, "candidatesTokenCount": 100},
        })

    with sdk_client(handle) as client:
        result = execute_control(clause(), client=client, runtime=GeminiRuntime(event_sink=events.append),
                                 reserve_request=reservations.append)
    assert result["status"] == expected
    expected_calls = ["countTokens"] if count > 1024 else ["countTokens", "generateContent"]
    assert operations == expected_calls
    assert reservations == [COUNT_OPERATION, GENERATION_OPERATION][:len(expected_calls)]
    assert result["request_count"] == len(expected_calls) == len(events)
    assert all(event.attempt == 1 for event in events)
    assert all(value == wire_inputs[0] for value in wire_inputs)
    assert result["semantic_plan_validation"] == "not_run_by_design"
    assert result["human_semantic_correctness"] is None
    assert result["whole_clause_completeness"] is None
    if expected == "request_failed":
        assert not result["transport_accepted"]
        assert result["legacy_dto_validation"] == "not_run"
        assert result["private_response_text"] is None
        assert "private provider payload" not in json.dumps(result)
        assert result["error"]["operation"] == (COUNT_OPERATION if count > 1024 else GENERATION_OPERATION)
    else:
        assert result["transport_accepted"]
        assert result["finish_reasons"] == [finish]
        assert result["error"] is None
        assert events[-1].input_token_count == 430 and events[-1].output_token_count == 100


def test_blocked_source_never_reaches_control_client():
    blocked = clause().model_copy(update={"review_flags": ["CLAUSE_CONTINUATION_UNRESOLVED"]})
    with pytest.raises(Exception, match="clause_blocked"):
        execute_control(blocked, client=SimpleNamespace(), runtime=GeminiRuntime(),
                        reserve_request=lambda _op: pytest.fail("No request allowed"))


def test_default_cli_prepares_offline_without_credentials_or_live_client(monkeypatch, tmp_path, capsys):
    from scripts import gemini_legacy_schema_control as control

    monkeypatch.setattr(control, "ARTIFACT_DIRECTORY", tmp_path)
    monkeypatch.setattr(control.logging, "disable", lambda _level: None)
    monkeypatch.setattr(control, "load_reviewed_clause", lambda _path: (clause(), {"source_preflight": "pass"}))
    monkeypatch.setattr("sys.argv", ["gemini_legacy_schema_control"])
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: pytest.fail("No live client allowed"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    control.main()
    result = json.loads(capsys.readouterr().out)
    assert result["request_count"] == 0
    assert result["status"] == "PENDING_NEW_EXPLICIT_AUTHORIZATION"
    assert not list(tmp_path.glob("*ledger*"))
    assert not list(tmp_path.glob("*result*"))


def test_live_guard_refuses_an_existing_ledger_before_client_creation(monkeypatch, tmp_path):
    from scripts import gemini_legacy_schema_control as control

    monkeypatch.setattr(control, "ARTIFACT_DIRECTORY", tmp_path)
    monkeypatch.setattr(control.logging, "disable", lambda _level: None)
    monkeypatch.setattr(control, "load_reviewed_clause", lambda _path: (clause(), {}))
    monkeypatch.setattr("sys.argv", ["gemini_legacy_schema_control", "--execute-live-authorized"])
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: pytest.fail("No second client allowed"))
    (tmp_path / f"{control.PREFIX}_ledger.jsonl").touch()
    with pytest.raises(ValueError, match="diagnostic_already_reserved"):
        control.main()


def test_live_cli_with_mock_transport_records_statuses_and_keeps_output_private(
    monkeypatch, tmp_path, capsys,
):
    import dotenv

    from scripts import gemini_legacy_schema_control as control

    monkeypatch.setattr(control, "ARTIFACT_DIRECTORY", tmp_path)
    monkeypatch.setattr(control.logging, "disable", lambda _level: None)
    monkeypatch.setattr(control, "load_reviewed_clause", lambda _path: (clause(), {}))
    monkeypatch.setattr("sys.argv", ["gemini_legacy_schema_control", "--execute-live-authorized"])
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "offline-placeholder")
    # Restore the test environment even though the authorized CLI clears this flag.
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    original_client = genai.Client

    def handle(request):
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 423})
        return httpx.Response(200, json={"candidates": [{
            "finishReason": "STOP", "content": {"role": "model", "parts": [{
                "text": '{"status":"ready","legal_issues":["termination"],"queries":["private synthetic query"]}',
            }]},
        }]})

    def client(**kwargs):
        assert kwargs["vertexai"] is False
        assert kwargs["api_key"] == "offline-placeholder"
        options = kwargs["http_options"]
        assert options.api_version == "v1beta" and options.timeout == 30_000
        assert options.retry_options.attempts == 1
        options.client_args["transport"] = httpx.MockTransport(handle)
        return original_client(**kwargs)

    monkeypatch.setattr(genai, "Client", client)
    control.main()
    printed = capsys.readouterr().out
    assert "private synthetic query" not in printed and "offline-placeholder" not in printed
    result = json.loads((tmp_path / f"{control.PREFIX}_result.json").read_text(encoding="utf-8"))
    assert result["observed_http_status_codes"] == [200, 200]
    assert result["transport_accepted"] and result["http_status"] == 200
    assert result["legacy_dto_validation"] == "pass"
    assert result["semantic_plan_validation"] == "not_run_by_design"
    assert result["request_count"] == 2
    assert len((tmp_path / f"{control.PREFIX}_ledger.jsonl").read_text().splitlines()) == 2
