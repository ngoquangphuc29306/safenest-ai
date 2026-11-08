"""Exporter privacy/schema checks with fake HTTP responses; no network."""

import json
from uuid import uuid4

import httpx
import pytest

from scripts.local_api_examples import LocalApiExamples


def error_response(url="http://127.0.0.1:8000/api/v1/me"):
    return httpx.Response(
        401,
        request=httpx.Request("GET", url, headers={"Authorization": "Bearer fake-private-token"}),
        headers={"Set-Cookie": "private-cookie"},
        json={
            "error": {
                "code": "AUTHENTICATION_REQUIRED",
                "message": "Sign in.",
                "request_id": str(uuid4()),
                "details": {},
            }
        },
    )


def test_export_drops_auth_headers_and_normalizes_ids(tmp_path):
    examples = LocalApiExamples()
    for index in range(5):
        examples.record(str(index), "GET", "/api/v1/me", error_response(), "ErrorEnvelope")
    path = tmp_path / "examples.json"
    examples.write(path)
    text = path.read_text()
    assert "fake-private-token" not in text and "private-cookie" not in text
    assert (
        json.loads(text)["cases"][0]["response"]["body"]["error"]["request_id"]
        == "00000000-0000-4000-8000-000000000001"
    )


def test_export_rejects_cloud_and_nested_sensitive_fields():
    examples = LocalApiExamples()
    with pytest.raises(ValueError):
        examples.record(
            "invalid", "GET", "/me", error_response("https://example.supabase.co"), "ErrorEnvelope"
        )
    with pytest.raises(ValueError):
        examples.normalize({"error": {"details": {"access_token": "fake"}}})


def test_checked_in_observed_examples_match_runtime_response_schemas():
    from pathlib import Path

    from scripts.local_api_examples import MODELS

    artifact = (
        Path(__file__).resolve().parents[3] / "docs/api/examples/backend-local.synthetic.json"
    )
    data = json.loads(artifact.read_text(encoding="utf-8"))
    assert data["evidence"] == "observed_on_owned_disposable_local_stack"
    assert len(data["cases"]) == 5
    for case in data["cases"]:
        MODELS[case["response_schema"]].model_validate(case["response"]["body"])
        assert set(case["response"]["headers"]) <= {"content-type", "location", "retry-after"}
