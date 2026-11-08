"""Transport limits apply to actual bytes; raw exceptions and input never reach responses."""

from uuid import UUID

from fastapi.testclient import TestClient

from app.main import create_app
from app.middleware.http_safety import JSON_REQUEST_BYTES


def test_large_structured_request_header_rejected_before_auth(monkeypatch):
    def unexpected_auth(*args, **kwargs):
        raise AssertionError("Auth must not run after transport rejection")

    monkeypatch.setattr("app.core.security.get_supabase_client", unexpected_auth)
    with TestClient(create_app()) as client:
        response = client.patch(
            "/api/v1/me", content=b"{}", headers={"content-length": str(JSON_REQUEST_BYTES + 1)}
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"


def test_chunked_or_underreported_body_is_bounded_and_safe():
    def body():
        yield b'{"full_name":"'
        yield b"x" * (JSON_REQUEST_BYTES + 1)
        yield b'"}'

    with TestClient(create_app()) as client:
        response = client.patch(
            "/api/v1/me",
            content=body(),
            headers={"content-type": "application/json", "content-length": "1"},
        )
    assert response.status_code == 413
    UUID(response.json()["error"]["request_id"])


def test_malformed_content_length_is_safe_400():
    with TestClient(create_app()) as client:
        response = client.patch("/api/v1/me", content=b"{}", headers={"content-length": "invalid"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_unexpected_failure_is_enveloped_without_raw_exception_or_log(caplog):
    application = create_app()

    @application.get("/test-internal-failure")
    def fail():
        raise ValueError("private-provider-error private-contract-text")

    with TestClient(application) as client:
        response = client.get("/test-internal-failure")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "private-provider-error" not in response.text + caplog.text
    assert "private-contract-text" not in response.text + caplog.text


def test_unknown_route_and_method_share_error_envelope():
    with TestClient(create_app()) as client:
        response = client.get("/not-a-route")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "RESOURCE_NOT_ACCESSIBLE"
        response = client.delete("/health")
        assert response.status_code == 405
        UUID(response.json()["error"]["request_id"])
