"""Unit test cho kiểm tra Supabase Storage bucket (mock, không gọi Supabase thật)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.integrations.supabase.storage import check_bucket_private


def test_check_bucket_private_missing_config(monkeypatch):
    """Khi thiếu cấu hình, trả về error_type='missing_config'."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    result = check_bucket_private("my-bucket")
    assert result["ok"] is False
    assert result["error_type"] == "missing_config"
    assert result["is_private"] is None


def test_check_bucket_private_not_found(monkeypatch):
    """Khi bucket không tồn tại, trả về error_type='missing_bucket'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.return_value.execute.return_value = MagicMock(
        data=[{"name": "other-bucket", "public": False}]
    )

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("my-bucket")

    assert result["ok"] is False
    assert result["error_type"] == "missing_bucket"
    assert result["bucket"] == "my-bucket"
    assert result["is_private"] is None


def test_check_bucket_private_exists_and_private(monkeypatch):
    """Khi bucket tồn tại và là private, trả về ok=True, is_private=True."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.return_value.execute.return_value = MagicMock(
        data=[{"name": "contracts", "public": False}]
    )

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is True
    assert result["error_type"] is None
    assert result["bucket"] == "contracts"
    assert result["is_private"] is True


def test_check_bucket_private_exists_but_public(monkeypatch):
    """Khi bucket tồn tại nhưng là public, trả về is_private=False."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.return_value.execute.return_value = MagicMock(
        data=[{"name": "listing-images", "public": True}]
    )

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("listing-images")

    assert result["ok"] is True
    assert result["is_private"] is False


def test_check_bucket_private_connection_error(monkeypatch):
    """Khi Supabase ném ngoại lệ mạng, trả về error_type='connection_error'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.side_effect = Exception("network down")

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is False
    assert result["error_type"] == "connection_error"
    assert "network down" not in result["error"]  # Không chi tiết lỗi intern
    assert "Lỗi kết nối Supabase Storage" in result["error"]


def test_check_bucket_private_auth_error(monkeypatch):
    """Khi Supabase trả lỗi 403, trả về error_type='auth_error' và không rò rỉ chi tiết."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.side_effect = Exception("403 Forbidden: invalid api key")

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is False
    assert result["error_type"] == "auth_error"
    assert "invalid api key" not in result["error"]  # Không rò rỉ chi tiết lỗi
    assert "Kiểm tra SUPABASE_SERVICE_ROLE_KEY" in result["error"]
