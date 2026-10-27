"""Unit test cho cấu hình Supabase (mock, không gọi Supabase thật)."""

from __future__ import annotations

from app.core.config import SupabaseSettings, get_supabase_settings


def test_settings_missing_url(monkeypatch):
    """Khi thiếu SUPABASE_URL thì is_configured phải False và missing_fields chứa SUPABASE_URL."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    # Clear lru_cache để lấy giá trị mới
    get_supabase_settings.cache_clear()

    settings = SupabaseSettings()
    assert settings.is_configured is False
    assert "SUPABASE_URL" in settings.missing_fields
    assert "SUPABASE_SERVICE_ROLE_KEY" not in settings.missing_fields


def test_settings_missing_service_role_key(monkeypatch):
    """Khi thiếu SUPABASE_SERVICE_ROLE_KEY thì is_configured phải False."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    get_supabase_settings.cache_clear()

    settings = SupabaseSettings()
    assert settings.is_configured is False
    assert "SUPABASE_SERVICE_ROLE_KEY" in settings.missing_fields


def test_settings_configured(monkeypatch):
    """Khi đủ cấu hình thì is_configured phải True và missing_fields rỗng."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    get_supabase_settings.cache_clear()

    settings = SupabaseSettings()
    assert settings.is_configured is True
    assert settings.missing_fields == []


def test_settings_no_secret_leaked(monkeypatch, capsys):
    """Thông báo lỗi không in giá trị khóa bí mật (chỉ liệt kê tên trường)."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    get_supabase_settings.cache_clear()

    settings = SupabaseSettings()
    msg = ", ".join(settings.missing_fields)
    # Tên trường được liệt kê, nhưng giá trị thực không được in ra
    assert "SUPABASE_URL" in msg
    assert "SUPABASE_SERVICE_ROLE_KEY" in msg
    assert "https://" not in msg
    assert "fake-service-key" not in msg
    assert "example.supabase.co" not in msg
