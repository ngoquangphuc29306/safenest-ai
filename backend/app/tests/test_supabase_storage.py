"""Unit test cho kiểm tra Supabase Storage bucket (mock, không gọi Supabase thật)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from storage3._sync.file_api import SyncBucket

from app.integrations.supabase.storage import check_bucket_private


def _make_mock_bucket(name: str, public: bool = False) -> SyncBucket:
    return SyncBucket(
        id=name, name=name, owner="test", public=public,
        created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
        file_size_limit=None, allowed_mime_types=None,
    )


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
    mock_client.storage.list_buckets.return_value = [_make_mock_bucket("other-bucket", False)]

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
    mock_client.storage.list_buckets.return_value = [_make_mock_bucket("contracts", False)]

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is True
    assert result["error_type"] is None
    assert result["bucket"] == "contracts"
    assert result["is_private"] is True


def test_check_bucket_private_exists_but_public(monkeypatch):
    """Khi bucket tồn tại nhưng là public, trả về ok=False, error_type='bucket_not_private'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.return_value = [_make_mock_bucket("listing-images", True)]

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("listing-images")

    assert result["ok"] is False
    assert result["error_type"] == "bucket_not_private"
    assert result["is_private"] is False
    assert result["bucket"] == "listing-images"


def test_check_bucket_private_public_attribute_missing(monkeypatch):
    """Khi bucket tồn tại nhưng không xác định được thuộc tính public, trả về lỗi api_error."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    bucket = MagicMock()
    bucket.name = "contracts"
    del bucket.public
    mock_client.storage.list_buckets.return_value = [bucket]

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is False
    assert result["error_type"] == "api_error"
    assert result["is_private"] is None


def test_check_bucket_private_connection_error(monkeypatch):
    """Khi Supabase ném ngoại lệ mạng, trả về error_type='connection_error'."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    mock_client.storage.list_buckets.side_effect = ConnectionError("network down")

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is False
    assert result["error_type"] == "connection_error"
    assert "network down" not in result["error"]
    assert "Lỗi kết nối Supabase Storage" in result["error"]


def test_check_bucket_private_auth_error_with_code(monkeypatch):
    """Khi Supabase trả lỗi có mã 403, trả về error_type='auth_error' và có error_code."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    exc = Exception("403 Forbidden")
    exc.code = "403"
    mock_client.storage.list_buckets.side_effect = exc

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is False
    assert result["error_type"] == "auth_error"
    assert result["error_code"] == "403"
    assert "Kiểm tra SUPABASE_SERVICE_ROLE_KEY" in result["error"]


def test_check_bucket_private_unknown_api_error_not_connection(monkeypatch):
    """Lỗi API chưa xác định (có mã) không bị nhầm thành connection_error."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()

    mock_client = MagicMock()
    exc = Exception("Lỗi API không xác định")
    exc.code = "PGRST999"
    mock_client.storage.list_buckets.side_effect = exc

    with patch("app.integrations.supabase.storage.get_supabase_client", return_value=mock_client):
        result = check_bucket_private("contracts")

    assert result["ok"] is False
    assert result["error_type"] == "api_error"
    assert result["error_type"] != "connection_error"
    assert result["error_code"] == "PGRST999"
