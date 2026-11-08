"""Explicit local worker. Agent/tests never run this with real project credentials."""

import argparse
import os
from threading import Event
from urllib.parse import urlsplit

from supabase import ClientOptions, create_client

from app.core.config import get_supabase_settings
from app.core.review_config import ReviewSettings
from app.integrations.ai.factory import create_adapter
from app.integrations.ai.legal_rag_parent import retrieval_wiring_from_env
from app.integrations.supabase.contract_storage import ContractStorage
from app.integrations.supabase.errors import error_metadata
from app.repositories.reviews import ReviewRepository
from app.workers.contracts import ContractWorker
from app.workers.workspaces import recover_workspaces


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run review/deletion cycles explicitly; never started by the API"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--allow-demo", action="store_true", help="Acknowledge mock AI, not legal analysis"
    )
    mode.add_argument(
        "--allow-real-ai",
        action="store_true",
        help="Explicitly authorize the configured trusted adapter",
    )
    parser.add_argument(
        "--loop", action="store_true", help="Poll until Ctrl+C; default is one cycle"
    )
    parser.add_argument("--poll-seconds", type=int, default=2)
    args = parser.parse_args()
    if args.poll_seconds < 1:
        parser.error("--poll-seconds must be positive")
    phase = "configuration"
    try:
        adapter = create_adapter(
            demo=args.allow_demo,
            app_env=os.getenv("APP_ENV", "development"),
            factory=os.getenv("AI_ADAPTER_FACTORY", ""),
        )
        settings = ReviewSettings.from_env()
        if not settings.enabled:
            print("Worker disabled: review prototype is not enabled.")
            return 2
        config = get_supabase_settings()
        if not config.is_configured:
            print("Worker unavailable: Supabase configuration is incomplete.")
            return 2
        if args.allow_demo:
            target = urlsplit(config.url)
            if (
                target.scheme not in {"http", "https"}
                or target.hostname not in {"127.0.0.1", "localhost", "::1"}
                or target.username
                or target.password
                or target.query
                or target.fragment
            ):
                print("Mock worker requires an explicitly configured loopback Supabase target.")
                return 2
        phase = "workspace_recovery"
        recover_workspaces(apply=True)
        # Default OFF: None unless LEGAL_RAG_RETRIEVAL_ENABLED=true; then misconfiguration stops the worker (fail closed).
        phase = "retrieval_configuration"
        retrieval = retrieval_wiring_from_env(os.environ)
        phase = "sdk_initialization"
        client = create_client(
            config.url,
            config.service_role_key,
            options=ClientOptions(
                auto_refresh_token=False,
                persist_session=False,
                postgrest_client_timeout=10,
                storage_client_timeout=20,
            ),
        )
        worker = ContractWorker(
            ReviewRepository(client), ContractStorage(client), adapter, settings,
            retrieval_factory=retrieval.factory,
            retrieval_timeout_seconds=retrieval.retrieval_timeout_seconds,
        )
        mode_name = (
            "MOCK AI, not legal analysis" if args.allow_demo else "operator-selected adapter"
        )
        idle = Event()
        while True:
            phase = "review_cycle"
            review = worker.review_once()
            phase = "deletion_cycle"
            deletion = worker.deletion_once()
            if review or deletion or not args.loop:
                print(
                    f"Worker cycle complete: review_claimed={review}, deletion_claimed={deletion}. {mode_name}."
                )
            if not args.loop:
                break
            idle.wait(args.poll_seconds)
        return 0
    except KeyboardInterrupt:
        print("Worker stopped. Unfinished leases will be recovered after expiry.")
        return 0
    except Exception as exc:
        metadata = error_metadata(exc)
        print(
            "Worker failed. "
            f"phase={phase} "
            f"exception_type={metadata['exception_type']} "
            f"error_code={metadata['error_code'] or 'none'} "
            f"status_code={metadata['status_code'] or 'none'}. "
            "No provider details are displayed."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
