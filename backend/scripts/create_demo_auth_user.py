"""Create ONE new dedicated Auth user, only when a developer runs this command.

Never selects or upgrades an existing user. See seeds/README.md before running.
"""

import argparse
import logging
from getpass import getpass
from urllib.parse import urlsplit

DEMO_SET = "safenest-rooms-v1"


def create_demo_user(client, *, email: str, password: str, role: str):
    if role not in {"landlord", "admin"}:
        raise ValueError("Unsupported demo role")
    # Only app_metadata (set by Auth admin) is trusted by the SQL seed.
    # This is a demo label, NOT an application role grant or an Auth admin claim.
    return client.auth.admin.create_user(
        {
            "email": email,
            "password": password,
            "email_confirm": True,
            "app_metadata": {"safenest_demo_set": DEMO_SET, "safenest_demo_role": role},
        }
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True, help="A NEW dedicated test email")
    parser.add_argument("--role", required=True, choices=("landlord", "admin"))
    parser.add_argument(
        "--expected-host", required=True, help="Hostname of the development project"
    )
    parser.add_argument("--confirm-new-demo-user", action="store_true")
    args = parser.parse_args()
    if not args.confirm_new_demo_user:
        parser.error("Explicit --confirm-new-demo-user is required; use only development accounts")
    logging.disable(logging.CRITICAL)
    try:
        from app.core.config import get_supabase_settings
        from app.integrations.supabase.client import get_supabase_client

        settings = get_supabase_settings()
        if not settings.is_configured or urlsplit(settings.url).hostname != args.expected_host:
            print("Stopped: missing configuration or development hostname does not match.")
            return 1
        password = getpass("New DEMO account password (hidden): ")
        if len(password) < 12 or password != getpass("Repeat password (hidden): "):
            print("Stopped: passwords must match and contain at least 12 characters.")
            return 1
        response = create_demo_user(
            get_supabase_client(), email=args.email, password=password, role=args.role
        )
        if response.user is None:
            print("Creation could not be confirmed. Check Auth Users before retrying.")
            return 1
        print(f"Created new DEMO {args.role}; Auth UUID: {response.user.id}")
        return 0
    except Exception:
        print(
            "Creation failed; details hidden. Check Auth Users before retrying; no existing user was updated."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
