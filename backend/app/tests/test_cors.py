"""Configured browser origins, exposed backoff/location headers, no wildcard trust."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import AppSettings, get_app_settings
from app.main import create_app


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://user:password@example.invalid",
        "https://example.invalid/path",
        "javascript:bad",
        "https://example.invalid?q=1",
    ],
)
def test_invalid_cors_origin_fails_during_app_creation(monkeypatch, origin):
    monkeypatch.setenv("CORS_ORIGINS", origin)
    get_app_settings.cache_clear()
    try:
        with pytest.raises(ValueError):
            create_app()
    finally:
        get_app_settings.cache_clear()


def test_configured_origin_preflight_and_rejection_exposes_retry_after(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")
    monkeypatch.setenv("PREAUTH_IP_REQUESTS", "1")
    get_app_settings.cache_clear()
    try:
        with TestClient(create_app(), client=("127.0.0.1", 40000)) as client:
            headers = {"Origin": "http://localhost:5173"}
            response = client.options(
                "/api/v1/contracts",
                headers={
                    **headers,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Authorization, Content-Type",
                },
            )
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
            assert client.post("/api/v1/contracts", headers=headers).status_code == 401
            response = client.post("/api/v1/contracts", headers=headers)
            assert response.status_code == 429
            assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
            exposed = response.headers["access-control-expose-headers"].lower()
            assert "retry-after" in exposed and "location" in exposed
            assert "access-control-allow-credentials" not in response.headers
            response = client.get("/health", headers={"Origin": "https://untrusted.invalid"})
            assert "access-control-allow-origin" not in response.headers
    finally:
        get_app_settings.cache_clear()


def test_empty_origin_list_does_not_enable_cross_origin_access(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "")
    assert AppSettings().allowed_origins == []
