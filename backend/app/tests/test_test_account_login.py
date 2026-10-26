"""Interactive login safety checks; HTTP, prompts and Windows clipboard are mocked."""

import base64
import json
import logging
import subprocess
import sys
import warnings
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from supabase_auth.errors import AuthUnknownError

from scripts import login_test_user as script

HOST = "example.supabase.co"
PUBLIC_KEY = "sb_publishable_fake_test_key"
EMAIL = "existing-demo@example.invalid"
PASSWORD = "fake-test-password"
ACCESS = "fake-access-token"
REFRESH = "fake-refresh-token"


def settings(**values):
    return SimpleNamespace(
        **{"url": "https://" + HOST, "publishable_key": PUBLIC_KEY, "anon_key": "", **values}
    )


def legacy_key(role):
    payload = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode().rstrip("=")
    return "testheader." + payload + ".testsignature"


def auth_response():
    return {
        "access_token": ACCESS,
        "refresh_token": REFRESH,
        "token_type": "bearer",
        "expires_in": 3600,
        "expires_at": 4102444800,
        "user": {
            "id": "10000000-0000-4000-8000-000000000001",
            "aud": "authenticated",
            "role": "authenticated",
            "email": EMAIL,
            "app_metadata": {},
            "user_metadata": {},
            "created_at": "2026-10-26T00:00:00Z",
        },
    }


@pytest.fixture
def cli(monkeypatch):
    config = settings()
    monkeypatch.setattr("app.core.config.get_supabase_settings", lambda: config)
    monkeypatch.setattr(sys, "argv", ["login_test_user", "--expected-host", HOST])
    monkeypatch.setattr("builtins.input", MagicMock(return_value=EMAIL))
    monkeypatch.setattr(script, "getpass", MagicMock(return_value=PASSWORD))
    login = MagicMock(return_value=ACCESS)
    copy = MagicMock()
    service_getter = MagicMock(side_effect=AssertionError("Never use service singleton"))
    monkeypatch.setattr(script, "sign_in_existing_user", login)
    monkeypatch.setattr(script, "copy_access_token", copy)
    monkeypatch.setattr("app.integrations.supabase.client.get_supabase_client", service_getter)
    return config, login, copy, service_getter


def enable_clipboard(monkeypatch):
    monkeypatch.setattr(script.sys, "platform", "win32")
    monkeypatch.setattr(
        sys, "argv", ["login_test_user", "--expected-host", HOST, "--copy-access-token"]
    )


def assert_no_sensitive_output(capsys, caplog):
    captured = capsys.readouterr()
    output = captured.out + captured.err + caplog.text
    for value in (PASSWORD, ACCESS, REFRESH, PUBLIC_KEY, EMAIL, "https://", "raw-response"):
        assert value not in output
    return output


@pytest.mark.parametrize("key", [PUBLIC_KEY, legacy_key("anon")])
def test_accepts_public_key_without_service_configuration(key):
    config = settings(publishable_key=key)
    assert script.checked_config(config, HOST) == (config.url, key)


def test_legacy_anon_fallback_and_publishable_precedence():
    anon = legacy_key("anon")
    assert script.checked_config(settings(publishable_key="", anon_key=anon), HOST)[1] == anon
    assert (
        script.checked_config(settings(anon_key=legacy_key("service_role")), HOST)[1] == PUBLIC_KEY
    )


@pytest.mark.parametrize(
    "key", ["", "sb_secret_fake", legacy_key("service_role"), "a.b.c", "a.W10.c"]
)
def test_rejects_service_secret_and_malformed_keys(key):
    with pytest.raises(ValueError):
        script.checked_config(settings(publishable_key=key), HOST)


@pytest.mark.parametrize(
    "url",
    [
        "https://different.supabase.co",
        "http://" + HOST,
        "https://" + HOST + "/auth",
        "https://" + HOST + "?key=hidden",
        "https://user:password@" + HOST,
        "https://" + HOST + ":8443",
        "https://" + HOST + "#hidden",
        "https://" + HOST + ":invalid",
    ],
)
def test_unsafe_url_stops_before_prompts_or_network(cli, monkeypatch, url, capsys, caplog):
    config, login, copy, service_getter = cli
    config.url = url
    email_prompt = MagicMock()
    password_prompt = MagicMock()
    monkeypatch.setattr("builtins.input", email_prompt)
    monkeypatch.setattr(script, "getpass", password_prompt)
    assert script.main() == 1
    email_prompt.assert_not_called()
    password_prompt.assert_not_called()
    login.assert_not_called()
    copy.assert_not_called()
    service_getter.assert_not_called()
    assert_no_sensitive_output(capsys, caplog)


def install_mock_http(monkeypatch, handler):
    real_http_client = httpx.Client
    options_seen = []
    real_create_client = script.create_client

    def make_http(**kwargs):
        assert kwargs["follow_redirects"] is False
        return real_http_client(transport=httpx.MockTransport(handler), **kwargs)

    def make_sdk(*args, **kwargs):
        options = kwargs["options"]
        assert options.persist_session is False
        assert options.auto_refresh_token is False
        assert isinstance(options.storage, script.SyncMemoryStorage)
        options_seen.append(options)
        return real_create_client(*args, **kwargs)

    monkeypatch.setattr(script.httpx, "Client", make_http)
    monkeypatch.setattr(script, "create_client", make_sdk)
    return options_seen


@pytest.mark.parametrize("key", [PUBLIC_KEY, legacy_key("anon")])
def test_real_sdk_only_signs_in_existing_user_with_public_key(monkeypatch, key):
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.url.host == HOST
        assert request.url.path == "/auth/v1/token"
        assert request.url.params["grant_type"] == "password"
        assert request.headers["apikey"] == key
        body = json.loads(request.content)
        assert body["email"] == EMAIL and body["password"] == PASSWORD
        return httpx.Response(200, json=auth_response())

    options = install_mock_http(monkeypatch, handler)
    assert script.sign_in_existing_user("https://" + HOST, key, EMAIL, PASSWORD) == ACCESS
    assert len(requests) == 1  # No sign-up, user update, refresh, DB or Storage calls.
    assert options[0].storage.get_item("supabase.auth.token") is None


def test_redirect_never_forwards_credentials_to_another_host(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://other.invalid/auth/v1/token"})

    install_mock_http(monkeypatch, handler)
    with pytest.raises(AuthUnknownError):
        script.sign_in_existing_user("https://" + HOST, PUBLIC_KEY, EMAIL, PASSWORD)
    assert len(requests) == 1 and requests[0].url.host == HOST


@pytest.mark.parametrize("bad_session", ["no-session", "wrong-role", "bad-token"])
def test_invalid_auth_response_does_not_return_a_token(monkeypatch, bad_session):
    body = auth_response()
    if bad_session == "no-session":
        body = body["user"]
    elif bad_session == "wrong-role":
        body["user"]["role"] = "service_role"
    else:
        body["access_token"] = "unsafe\nvalue"
    install_mock_http(monkeypatch, lambda _: httpx.Response(200, json=body))
    with pytest.raises(
        ValueError, match="No authenticated user session|Invalid access token response"
    ):
        script.sign_in_existing_user("https://" + HOST, PUBLIC_KEY, EMAIL, PASSWORD)


def test_cli_copies_access_only_and_keeps_service_client_untouched(
    cli, monkeypatch, capsys, caplog
):
    _, login, copy, service_getter = cli
    enable_clipboard(monkeypatch)
    before = logging.root.manager.disable
    assert script.main() == 0
    login.assert_called_once_with("https://" + HOST, PUBLIC_KEY, EMAIL, PASSWORD)
    copy.assert_called_once_with(ACCESS)
    service_getter.assert_not_called()
    assert logging.root.manager.disable == before
    assert "Access token copied" in assert_no_sensitive_output(capsys, caplog)


def test_without_copy_flag_token_is_not_exposed(cli, capsys, caplog):
    _, login, copy, _ = cli
    assert script.main() == 0
    login.assert_called_once()
    copy.assert_not_called()
    assert_no_sensitive_output(capsys, caplog)


@pytest.mark.parametrize("stage", ["auth", "clipboard"])
def test_errors_hide_secrets_and_raw_provider_details(cli, monkeypatch, stage, capsys, caplog):
    _, login, copy, _ = cli
    enable_clipboard(monkeypatch)
    failure = login if stage == "auth" else copy
    failure.side_effect = RuntimeError(
        f"raw-response {PASSWORD} {ACCESS} {REFRESH} {PUBLIC_KEY} https://private.invalid"
    )
    assert script.main() == 1
    if stage == "auth":
        copy.assert_not_called()
    assert_no_sensitive_output(capsys, caplog)


def test_echoing_getpass_fallback_is_refused(cli, monkeypatch, capsys, caplog):
    _, login, _, _ = cli

    def unsafe_getpass(_):
        warnings.warn("Password input may be echoed", script.GetPassWarning, stacklevel=2)
        return PASSWORD

    monkeypatch.setattr(script, "getpass", unsafe_getpass)
    assert script.main() == 1
    login.assert_not_called()
    assert_no_sensitive_output(capsys, caplog)


@pytest.mark.parametrize("interrupt", [EOFError, KeyboardInterrupt])
def test_cancel_does_not_login(cli, monkeypatch, interrupt, capsys, caplog):
    _, login, _, _ = cli
    monkeypatch.setattr(script, "getpass", MagicMock(side_effect=interrupt))
    assert script.main() == 1
    login.assert_not_called()
    assert_no_sensitive_output(capsys, caplog)


def test_windows_clipboard_uses_stdin_never_command_arguments(monkeypatch):
    monkeypatch.setattr(script.sys, "platform", "win32")
    process = MagicMock()
    monkeypatch.setattr(script.subprocess, "run", process)
    script.copy_access_token(ACCESS)
    args, kwargs = process.call_args
    assert ACCESS not in " ".join(args[0]) and REFRESH not in " ".join(args[0])
    assert kwargs["input"] == ACCESS
    assert kwargs["stdout"] == subprocess.DEVNULL and kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs.get("shell", False) is False
    assert "-NoProfile" in args[0] and "Hidden" in args[0]
    assert kwargs["check"] is True and kwargs["timeout"] == 10


def test_clipboard_flag_on_other_os_stops_before_prompt(cli, monkeypatch):
    _, login, copy, _ = cli
    enable_clipboard(monkeypatch)
    monkeypatch.setattr(script.sys, "platform", "linux")
    prompt = MagicMock()
    monkeypatch.setattr("builtins.input", prompt)
    assert script.main() == 1
    prompt.assert_not_called()
    login.assert_not_called()
    copy.assert_not_called()
