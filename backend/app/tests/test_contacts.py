"""Contact disclosure HTTP semantics with mocked Auth/RPC; no real consent/RLS proof."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from supabase import ClientOptions, create_client

from app.core.config import RateLimitSettings, get_supabase_settings
from app.core.rate_limit import MemoryRateLimiter
from app.main import app

USER = "12000000-0000-4000-8000-000000000001"
LISTING = "22000000-0000-4000-8000-000000000001"
AUTH = {"Authorization": "Bearer fake-user"}


@pytest.fixture
def api(monkeypatch):
    state = {"available": True, "calls": [], "clock": [0.0], "error": False}
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    get_supabase_settings.cache_clear()

    def handle(request):
        if request.url.path == "/auth/v1/user":
            if request.headers["authorization"] == "Bearer invalid":
                return httpx.Response(
                    401, json={"msg": "private-provider-error", "code": "bad_jwt"}
                )
            return httpx.Response(
                200,
                json={
                    "id": USER,
                    "role": "authenticated",
                    "aud": "authenticated",
                    "created_at": "2026-10-29T00:00:00Z",
                    "app_metadata": {},
                    "user_metadata": {},
                },
            )
        assert request.url.path == "/rest/v1/rpc/get_listing_contact"
        assert request.headers["authorization"] == "Bearer fake-service-key"
        payload = json.loads(request.content)
        state["calls"].append(payload)
        assert payload == {"p_actor_id": USER, "p_listing_id": LISTING}
        if state["error"]:
            raise httpx.ConnectError("private-provider-error", request=request)
        if not state["available"]:
            return httpx.Response(
                400,
                json={
                    "code": "P0002",
                    "message": "private-provider-error",
                    "details": None,
                    "hint": None,
                },
            )
        return httpx.Response(200, json={"listing_id": LISTING, "phone": "0900000000"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        sdk = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http, auto_refresh_token=False, persist_session=False
            ),
        )
        for module in ("app.core.security", "app.repositories.contacts"):
            monkeypatch.setattr(module + ".get_supabase_client", lambda: sdk)
        with TestClient(app, client=("127.0.0.1", 40000)) as client:
            app.state.rate_limiter = MemoryRateLimiter(
                RateLimitSettings(preauth_ip_requests=1000), clock=lambda: state["clock"][0]
            )
            yield client, state
    get_supabase_settings.cache_clear()


def test_contact_requires_auth_and_uses_verified_actor(api):
    client, state = api
    assert client.get(f"/api/v1/rooms/{LISTING}/contact").status_code == 401
    assert (
        client.get(
            f"/api/v1/rooms/{LISTING}/contact", headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
    response = client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH)
    assert response.status_code == 200 and response.json()["phone"] == "0900000000"
    assert len(state["calls"]) == 1


def test_missing_consent_or_nonpublic_room_is_same_404_and_not_counted(api):
    client, state = api
    state["available"] = False
    response = client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_ACCESSIBLE"
    assert "private-provider-error" not in response.text
    state["available"] = True
    for _ in range(20):
        assert client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH).status_code == 200
    assert client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH).status_code == 429


def test_success_quota_shared_across_rotated_tokens_and_exact_window_boundary(api):
    client, state = api
    for n in range(20):
        response = client.get(
            f"/api/v1/rooms/{LISTING}/contact", headers={"Authorization": f"Bearer rotated-{n}"}
        )
        assert response.status_code == 200
    denied = client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH)
    assert denied.status_code == 429 and int(denied.headers["retry-after"]) == 3600
    assert len(state["calls"]) == 20  # Rejection must precede the privileged RPC.
    state["clock"][0] = 3600
    assert client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH).status_code == 200


def test_dependency_failure_is_safe_503_not_missing_consent(api):
    client, state = api
    state["error"] = True
    response = client.get(f"/api/v1/rooms/{LISTING}/contact", headers=AUTH)
    assert response.status_code == 503 and "private-provider-error" not in response.text


def test_bad_listing_uuid_has_validation_envelope(api):
    client, _ = api
    response = client.get("/api/v1/rooms/abc/contact", headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
