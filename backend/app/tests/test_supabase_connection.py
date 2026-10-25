"""Unit test cho phân loại lỗi kết nối database (mock, không gọi Supabase thật)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from postgrest.exceptions import APIError

from check_supabase_connection import check_database


def test_check_database_missing_table(monkeypatch):
    """Khi bảng không tồn tại trên Supabase, trả về error_type='missing_table'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.limit.return_value.execute.side_effect = APIError({"code": "42P01", "message": "private SQL"})

    with patch("check_supabase_connection.get_supabase_client", return_value=mock_client):
        result = check_database("nonexistent_table")

    assert result["ok"] is False
    assert result["error_type"] == "missing_table"
    assert "does not exist" not in result["error"]  # Không rò rỉ chi tiết SQL


def test_check_database_auth_error(monkeypatch):
    """Khi Supabase trả lỗi 401/403, trả về error_type='auth_error'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.limit.return_value.execute.side_effect = APIError({"code": "42501", "message": "private key"})

    with patch("check_supabase_connection.get_supabase_client", return_value=mock_client):
        result = check_database("listings")

    assert result["ok"] is False
    assert result["error_type"] == "auth_error"
    assert "invalid api key" not in result["error"]  # Không rò rỉ khóa
    assert "Kiểm tra SUPABASE_SERVICE_ROLE_KEY" in result["error"]


def test_check_database_connection_error(monkeypatch):
    """Khi lỗi mạng, trả về error_type='connection_error'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.limit.return_value.execute.side_effect = ConnectionError(
        "network unreachable"
    )

    with patch("check_supabase_connection.get_supabase_client", return_value=mock_client):
        result = check_database("listings")

    assert result["ok"] is False
    assert result["error_type"] == "connection_error"
    assert "network unreachable" not in result["error"]  # Không rò rỉ chi tiết lỗi intern
