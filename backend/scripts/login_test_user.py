"""Interactive login for an existing test user; never prints or writes credentials/tokens."""

import argparse
import base64
import json
import logging
import os
import re
import subprocess
import sys
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from supabase import ClientOptions, create_client
from supabase_auth import SyncMemoryStorage


def checked_config(settings, expected_host: str) -> tuple[str, str]:
    """Check destination before collecting credentials; accept only public API key types."""
    if not re.fullmatch(r"[A-Za-z0-9.-]+", expected_host):
        raise ValueError("Expected a hostname only")
    url = urlsplit(settings.url)
    if (
        url.scheme != "https"
        or url.hostname != expected_host.lower()
        or url.username is not None
        or url.password is not None
        or url.port not in (None, 443)
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ValueError("Development hostname mismatch or unsafe URL")
    key = settings.publishable_key or settings.anon_key
    if not isinstance(key, str) or not key.isascii() or len(key) > 16384:
        raise ValueError("Missing or invalid public key")
    if re.fullmatch(r"sb_publishable_[A-Za-z0-9_-]+", key):
        return settings.url, key
    # Role inspection ONLY rejects wrong legacy API key types; this is not user JWT verification.
    # The Auth server still validates the API key and email/password over HTTPS.
    parts = key.split(".")
    if len(parts) != 3 or not all(re.fullmatch(r"[A-Za-z0-9_-]+", part) for part in parts):
        raise ValueError("Only an anon or publishable key is allowed")
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        if not isinstance(payload, dict) or payload.get("role") != "anon":
            raise ValueError("Not an anon key")
    except Exception:
        raise ValueError("Only an anon or publishable key is allowed") from None
    return settings.url, key


def sign_in_existing_user(url: str, public_key: str, email: str, password: str) -> str:
    # A fresh public client, no singleton/service client import, no disk session store.
    # Redirects stay disabled so a provider redirect cannot forward credentials elsewhere.
    with httpx.Client(timeout=15, follow_redirects=False) as http:
        client = create_client(
            url,
            public_key,
            options=ClientOptions(
                httpx_client=http,
                persist_session=False,
                auto_refresh_token=False,
                storage=SyncMemoryStorage(),
            ),
        )
        response = client.auth.sign_in_with_password({"email": email, "password": password})
        if (
            response.session is None
            or response.user is None
            or response.user.role != "authenticated"
        ):
            raise ValueError("No authenticated user session")
        access_token = response.session.access_token
        if not isinstance(access_token, str) or not re.fullmatch(
            r"[A-Za-z0-9._~-]{1,16384}", access_token
        ):
            raise ValueError("Invalid access token response")
        # refresh_token is never returned, printed, persisted or sent to the clipboard.
        return access_token


def copy_access_token(access_token: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Windows clipboard is required")
    powershell = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    # Token goes ONLY over stdin, not shell source, argv, environment variables or a file.
    command = "$ErrorActionPreference = 'Stop'; $value = [Console]::In.ReadToEnd(); Set-Clipboard -Value $value"
    subprocess.run(
        [
            str(powershell),
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-Command",
            command,
        ],
        input=access_token,
        text=True,
        encoding="utf-8",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expected-host",
        required=True,
        help="Exact development hostname, without https:// or path",
    )
    parser.add_argument(
        "--copy-access-token",
        action="store_true",
        help="Copy ONLY access_token to the Windows clipboard",
    )
    args = parser.parse_args()
    previous_logging = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        from app.core.config import get_supabase_settings

        settings = get_supabase_settings()
        try:
            url, key = checked_config(settings, args.expected_host)
        except Exception:
            print("Stopped: check the development hostname and anon/publishable key configuration.")
            return 1
        if args.copy_access_token and sys.platform != "win32":
            print("Stopped: clipboard copying requires Windows.")
            return 1
        email = input("Existing test account email: ").strip()
        if not email or len(email) > 254 or "@" not in email or any(c.isspace() for c in email):
            print("Stopped: enter the email of an existing test account.")
            return 1
        with warnings.catch_warnings():
            # Refuse getpass's echoing fallback when run through a pipe/noninteractive console.
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Password (hidden): ")
        if not password or len(password) > 4096:
            print("Stopped: a password is required.")
            return 1
        access_token = sign_in_existing_user(url, key, email, password)
        password = ""
        if args.copy_access_token:
            try:
                copy_access_token(access_token)
            except Exception:
                print("Signed in, but clipboard copying failed. No token was printed or saved.")
                return 1
            print(
                "Signed in. Access token copied; paste it into Swagger Authorize. Refresh token was not copied."
            )
        else:
            print(
                "Signed in. Token was not printed, saved or copied. Use --copy-access-token to copy it."
            )
        return 0
    except (EOFError, KeyboardInterrupt):
        print("Login cancelled. No credentials or tokens were printed or saved.")
        return 1
    except Exception:
        print(
            "Login failed. Check credentials, account status and connectivity. Details are hidden."
        )
        return 1
    finally:
        logging.disable(previous_logging)


if __name__ == "__main__":
    raise SystemExit(main())
