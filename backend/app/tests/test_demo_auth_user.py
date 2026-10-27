"""Auth preparation tests: mocked HTTP only, no accounts are created remotely."""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from supabase import ClientOptions, create_client

from scripts import create_demo_auth_user as script


def test_create_new_demo_user_uses_auth_admin_api_only():
    requests = []

    def handler(request):
        import json

        requests.append(request)
        assert request.method == "POST"
        assert request.url.path == "/auth/v1/admin/users"
        body = json.loads(request.content)
        assert body["app_metadata"] == {
            "safenest_demo_set": "safenest-rooms-v1",
            "safenest_demo_role": "landlord",
        }
        assert "role" not in body  # Never elevate Auth's own database/JWT role.
        return httpx.Response(
            200,
            json={
                "id": "10000000-0000-4000-8000-000000000001",
                "aud": "authenticated",
                "role": "authenticated",
                "email": "demo-landlord@example.invalid",
                "app_metadata": body["app_metadata"],
                "user_metadata": {},
                "created_at": "2026-10-25T00:00:00Z",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        client = create_client(
            "https://example.supabase.co",
            "fake-test-key",
            options=ClientOptions(
                httpx_client=http,
                auto_refresh_token=False,
                persist_session=False,
            ),
        )
        result = script.create_demo_user(
            client,
            email="demo-landlord@example.invalid",
            password="fake-test-password",
            role="landlord",
        )
        assert str(result.user.id) == "10000000-0000-4000-8000-000000000001"
    assert len(requests) == 1


def test_existing_account_is_never_selected_or_updated():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(422, json={"msg": "Already registered", "code": "email_exists"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        client = create_client(
            "https://example.supabase.co",
            "fake-test-key",
            options=ClientOptions(
                httpx_client=http,
                auto_refresh_token=False,
                persist_session=False,
            ),
        )
        from supabase_auth.errors import AuthApiError

        with pytest.raises(AuthApiError):
            script.create_demo_user(
                client,
                email="existing@example.invalid",
                password="fake-test-password",
                role="admin",
            )
    assert calls == [("POST", "/auth/v1/admin/users")]


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "create_demo_auth_user",
            "--email",
            "demo@example.invalid",
            "--role",
            "admin",
            "--expected-host",
            "example.supabase.co",
            "--confirm-new-demo-user",
        ],
    )
    settings = SimpleNamespace(is_configured=True, url="https://example.supabase.co")
    monkeypatch.setattr("app.core.config.get_supabase_settings", lambda: settings)
    client = MagicMock()
    getter = MagicMock(return_value=client)
    monkeypatch.setattr("app.integrations.supabase.client.get_supabase_client", getter)
    monkeypatch.setattr(script, "getpass", lambda _: "fake-test-password")
    return settings, client, getter


def test_cli_requires_confirmation_before_loading_config(monkeypatch):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "create_demo_auth_user",
            "--email",
            "demo@example.invalid",
            "--role",
            "landlord",
            "--expected-host",
            "example.supabase.co",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        script.main()
    assert caught.value.code == 2


def test_cli_wrong_host_does_not_prompt_or_connect(cli, monkeypatch, capsys):
    settings, _, getter = cli
    settings.url = "https://different.supabase.co"
    prompt = MagicMock()
    monkeypatch.setattr(script, "getpass", prompt)
    assert script.main() == 1
    prompt.assert_not_called()
    getter.assert_not_called()
    assert "different.supabase.co" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "passwords", [["short", "short"], ["fake-test-password", "different-password"]]
)
def test_cli_password_validation_does_not_connect(cli, monkeypatch, passwords):
    _, _, getter = cli
    values = iter(passwords)
    monkeypatch.setattr(script, "getpass", lambda _: next(values))
    assert script.main() == 1
    getter.assert_not_called()


def test_cli_failure_hides_raw_exception(cli, capsys):
    _, client, _ = cli
    client.auth.admin.create_user.side_effect = RuntimeError(
        "secret-password https://private.invalid"
    )
    assert script.main() == 1
    output = capsys.readouterr().out
    assert "secret-password" not in output and "https://" not in output
    client.auth.admin.update_user_by_id.assert_not_called()
    client.auth.admin.list_users.assert_not_called()


def test_cli_success_prints_only_demo_role_and_uuid(cli, capsys):
    _, client, _ = cli
    client.auth.admin.create_user.return_value = SimpleNamespace(
        user=SimpleNamespace(
            id="10000000-0000-4000-8000-000000000001",
        )
    )
    assert script.main() == 0
    output = capsys.readouterr().out
    assert "10000000-0000-4000-8000-000000000001" in output
    assert "fake-test-password" not in output
    assert "demo@example.invalid" not in output
