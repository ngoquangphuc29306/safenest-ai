"""Unit test cho Supabase client (mock, không gọi Supabase thật)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.integrations.supabase.client import get_supabase_client, reset_client


def test_get_supabase_client_missing_config(monkeypatch):
    """Khi thiếu cấu hình, get_supabase_client phải ném RuntimeError."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()
    reset_client()

    try:
        get_supabase_client()
        raise AssertionError("Phải ném RuntimeError khi thiếu cấu hình")
    except RuntimeError as exc:
        assert "Thiếu cấu hình Supabase" in str(exc)
        assert "SUPABASE_URL" in str(exc)
        # Không in giá trị khóa
        assert "https://" not in str(exc)


def test_get_supabase_client_creates_client(monkeypatch):
    """Khi đủ cấu hình, get_supabase_client gọi create_client đúng tham số."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()
    reset_client()

    with patch("app.integrations.supabase.client.create_client") as mock_create:
        mock_client = MagicMock()
        mock_create.return_value = mock_client

        client = get_supabase_client()
        assert client is mock_client
        mock_create.assert_called_once_with("https://example.supabase.co", "fake-service-key")

    reset_client()


def test_get_supabase_client_singleton(monkeypatch):
    """Gọi nhiều lần trả về cùng một instance (lazy singleton)."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    from app.core.config import get_supabase_settings

    get_supabase_settings.cache_clear()
    reset_client()

    with patch("app.integrations.supabase.client.create_client") as mock_create:
        mock_client = MagicMock()
        mock_create.return_value = mock_client

        c1 = get_supabase_client()
        c2 = get_supabase_client()
        assert c1 is c2
        # create_client chỉ được gọi một lần
        assert mock_create.call_count == 1

    reset_client()
