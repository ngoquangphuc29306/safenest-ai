"""Explicit LOCAL offline maintenance; dry run by default, never loads an .env file."""

import argparse
import os
import re
from urllib.parse import urlsplit
from uuid import UUID

from app.workers.upload_recovery import UploadRecovery


def local_configuration(expected_port: int):
    if os.getenv("PYTHON_DOTENV_DISABLED") != "1" or os.getenv("APP_ENV") not in {
        "development", "test"
    }:
        raise ValueError("Explicit local environment required")
    url = os.getenv("SUPABASE_URL", "")
    target = urlsplit(url)
    if (
        target.scheme != "http"
        or target.hostname not in {"127.0.0.1", "localhost", "::1"}
        or not 1 <= expected_port <= 65535
        or target.port != expected_port
        or target.username or target.password or target.query or target.fragment
        or target.path not in {"", "/"}
    ):
        raise ValueError("Explicit loopback target required")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not key:
        raise ValueError("Local service configuration required")
    buckets = {
        "contract": os.getenv("SUPABASE_PRIVATE_BUCKET", ""),
        "verification": os.getenv("VERIFICATION_PRIVATE_BUCKET", ""),
        "media": os.getenv("LISTING_MEDIA_PRIVATE_BUCKET", ""),
    }
    if buckets["contract"] != "contracts" or len(set(buckets.values())) != 3 or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,62}", bucket) for bucket in buckets.values()
    ):
        raise ValueError("Three distinct private buckets required")
    return url, key, buckets


class RecoveryStorage:
    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    def get_bucket(self):
        return self.client.storage.get_bucket(self.bucket)

    def remove(self, path):
        self.client.storage.from_(self.bucket).remove([path])


def main() -> int:
    parser = argparse.ArgumentParser(description="LOCAL offline pending-upload recovery")
    parser.add_argument("--expected-port", type=int, required=True)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-writers-stopped", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.limit <= 100 or (args.apply and not args.confirm_writers_stopped):
        parser.error("Apply requires stopped/drained writers; limit must be 1..100")
    try:
        # Validate BEFORE creating a client or sending even a single request.
        url, key, buckets = local_configuration(args.expected_port)
        from supabase import ClientOptions, create_client

        from app.repositories.reviews import ReviewRepository

        client = create_client(url, key, options=ClientOptions(
            auto_refresh_token=False, persist_session=False,
            postgrest_client_timeout=10, storage_client_timeout=20,
        ))
        repository = ReviewRepository(client)
        candidates = repository.rpc("list_upload_recovery_candidates", p_limit=args.limit)
        if not isinstance(candidates, list) or len(candidates) > args.limit:
            raise ValueError("Invalid recovery preview")
        # Check the WHOLE manifest before mutation. Do not print IDs, paths or filenames.
        selected = []
        for row in candidates:
            if not isinstance(row, dict) or set(row) != {"kind", "file_id"} or row["kind"] not in buckets:
                raise ValueError("Invalid recovery candidate")
            selected.append((row["kind"], UUID(row["file_id"])))
        if not args.apply:
            print(f"Dry run: candidates={len(selected)}. No database or Storage changes.")
            return 0
        worker = UploadRecovery(repository, lambda kind: RecoveryStorage(client, buckets[kind]))
        counts = dict.fromkeys(("completed", "skipped", "obsolete", "retry_required"), 0)
        for kind, file_id in selected:
            counts[worker.recover(kind, file_id)] += 1
        print("Local recovery: " + " ".join(f"{key}={value}" for key, value in counts.items()))
        return 1 if counts["obsolete"] or counts["retry_required"] else 0
    except Exception:
        print("Recovery unavailable or incomplete. Inspect the private journal using the runbook.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
