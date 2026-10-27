"""Regression tests using real SDK exceptions and mocked I/O only."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from postgrest.exceptions import APIError
from storage3.exceptions import StorageApiError

from app.core.config import get_supabase_settings
from app.integrations.supabase.errors import classify_error, error_metadata
from app.integrations.supabase.storage import check_bucket_private
from check_supabase_connection import check_database, main


@pytest.mark.parametrize("storage", [False, True])
@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (RuntimeError("table jwt 403 network secret"), "unknown_error"),
        (AttributeError("secret"), "programming_error"),
        (httpx.ConnectError("secret"), "connection_error"),
        (httpx.ReadTimeout("secret"), "connection_error"),
        (APIError({"code": "PGRST999", "message": "403 secret"}), "api_error"),
        (StorageApiError("secret", "unknown", 403), "auth_error"),
        (APIError({"code": "42501", "message": "secret"}), "auth_error"),
        (APIError({"code": "PGRST116", "message": "table"}), "api_error"),
    ],
)
def test_error_categories(storage, exc, expected):
    kind, message, _ = classify_error(exc, storage=storage)
    assert kind == expected
    assert "secret" not in message


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("42P01", "missing_table"),
        ("PGRST205", "missing_table"),
        ("42703", "programming_error"),
        ("404", "api_error"),
    ],
)
def test_database_codes(code, expected):
    assert classify_error(APIError({"code": code}))[0] == expected


def test_storage_missing_bucket_code():
    assert (
        classify_error(StorageApiError("secret", "NoSuchBucket", 404), storage=True)[0]
        == "missing_bucket"
    )
    assert (
        classify_error(StorageApiError("secret", "InternalError", 404), storage=True)[0]
        == "api_error"
    )


@pytest.mark.parametrize(
    "code", ["https://private/key", "secret-token", "403\nsecret", True, {}, "eyJhbGciOi"]
)
def test_untrusted_codes_are_not_exposed(code):
    exc = APIError({"code": code, "message": "private"})
    assert error_metadata(exc)["error_code"] is None
    assert classify_error(exc)[2] is None


def test_http_status_from_response():
    response = httpx.Response(403, request=httpx.Request("GET", "https://example.invalid"))
    exc = httpx.HTTPStatusError("secret", request=response.request, response=response)
    assert classify_error(exc)[0] == "auth_error"
    assert error_metadata(exc)["status_code"] == "403"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-test-key")
    monkeypatch.setenv("SUPABASE_PRIVATE_BUCKET", "contracts")
    get_supabase_settings.cache_clear()
    yield
    get_supabase_settings.cache_clear()


@pytest.mark.parametrize("public", [None, 0, "false", "", []])
def test_invalid_public_cannot_succeed(configured, public):
    client = MagicMock()
    client.storage.list_buckets.return_value = [SimpleNamespace(name="contracts", public=public)]
    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=client):
        result = check_bucket_private()
    assert result["ok"] is False
    assert result["is_private"] is None


def test_database_and_storage_diagnostics_in_cli(configured, capsys):
    client = MagicMock()
    exc = StorageApiError("secret-body https://private.invalid?key=secret", "secret-key", 503)
    client.storage.list_buckets.side_effect = exc
    client.table.return_value.select.return_value.limit.return_value.execute.side_effect = exc
    with (
        patch("check_supabase_connection.get_supabase_client", return_value=client),
        patch("app.integrations.supabase.storage.get_supabase_client", return_value=client),
    ):
        assert check_database()["exception_type"] == "StorageApiError"
        assert check_bucket_private()["status_code"] == "503"
        assert main() == 1
    output = capsys.readouterr().out
    assert "StorageApiError" in output
    assert "503" in output
    assert "secret" not in output
    assert "https://" not in output


def test_database_success_with_sdk_response(configured):
    from postgrest.base_request_builder import APIResponse

    client = MagicMock()
    client.table.return_value.select.return_value.limit.return_value.execute.return_value = (
        APIResponse(data=[])
    )
    with patch("check_supabase_connection.get_supabase_client", return_value=client):
        result = check_database()
    assert result["ok"] is True
    assert result["row_count"] == 0
