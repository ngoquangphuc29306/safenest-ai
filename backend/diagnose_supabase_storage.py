"""Read-only Storage metadata diagnostics; run manually from the backend folder."""

from __future__ import annotations

import logging
import os
from urllib.parse import urlsplit


def main() -> int:
    # Suppress SDK request logs, which may include URLs or other request details.
    logging.disable(logging.CRITICAL)

    # Inspect presence only, before config imports and load_dotenv runs.
    for name in ("SUPABASE_URL", "SUPABASE_PRIVATE_BUCKET"):
        print(f"{name} present before config import: {name in os.environ}")
    disabled = os.getenv("PYTHON_DOTENV_DISABLED", "").casefold()
    print("Dotenv loading disabled:", disabled in {"1", "true", "t", "yes", "y"})

    try:
        from app.core.config import get_supabase_settings
        from app.integrations.supabase.client import get_supabase_client

        settings = get_supabase_settings()
        print("Hostname:", urlsplit(settings.url).hostname)
        target = settings.private_bucket
        print("Target bucket:", repr(target))

        if settings.missing_fields or not target:
            print("Diagnostic stopped: required configuration is missing.")
            return 1

        buckets = get_supabase_client().storage.list_buckets()
        print("Bucket count:", len(buckets))
        for bucket in buckets:
            print(
                f"name={bucket.name!r}, id={bucket.id!r}, public={bucket.public!r}, "
                f"name_matches={bucket.name == target}, id_matches={bucket.id == target}"
            )
    except Exception:
        # Never print the exception, traceback, response body, or headers.
        print("Diagnostic failed; error details are hidden.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
