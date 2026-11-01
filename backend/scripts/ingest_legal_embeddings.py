"""Phase 3C planner/worker. Dry-run by default; credentials come from process environment."""

from __future__ import annotations

import argparse
import json
import os
import signal
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

# Do not load local secret files during offline planning or implicitly opt in to live work.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from app.core.config import GeminiEmbeddingSettings, get_supabase_settings  # noqa: E402
from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider, SQLiteEmbeddingCache  # noqa: E402
from app.integrations.supabase.client import get_supabase_client  # noqa: E402
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository  # noqa: E402
from app.services.legal_ingestion import (  # noqa: E402
    LegalEmbeddingIngestionWorker,
    LegalIngestionError,
    dry_run_report,
    prepare_ingestion_plan,
    validate_destination,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/legal-corpus"))
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--environment", choices=["development", "production"], default="development")
    parser.add_argument("--sample-size", type=int, default=16, help="Deterministic sample size (10-100)")
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument(
        "--execution-batch-size", type=int, choices=range(1, 21), default=None,
        help="Runtime embedding batch size; does not alter the approved manifest identity",
    )
    parser.add_argument("--embedding-generation", default="phase3c-v1")
    parser.add_argument("--output", type=Path, default=Path(".tmp-legal-ingestion/manifest.json"))
    parser.add_argument("--all", action="store_true", help="Plan all eligible inputs; execution additionally needs --allow-bulk")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--allow-bulk", action="store_true")
    parser.add_argument("--allow-live-api", action="store_true")
    parser.add_argument("--allow-database-writes", action="store_true")
    parser.add_argument("--approved-manifest-sha256")
    parser.add_argument("--manifest-path", type=Path, help="Require the saved manifest to match the rebuilt plan")
    parser.add_argument("--load-env", action="store_true", help="Load local backend .env without displaying secrets")
    parser.add_argument("--telemetry-output", type=Path, help="Payload-free JSONL of Gemini attempts")
    args = parser.parse_args(argv)
    try:
        if args.load_env:
            from dotenv import dotenv_values

            for name, value in dotenv_values(".env").items():
                if value is not None:
                    os.environ.setdefault(name, value)
        if args.execute and args.all and not args.allow_bulk:
            raise LegalIngestionError("BULK_EXECUTION_NOT_AUTHORIZED")
        settings = GeminiEmbeddingSettings.from_env()
        plan = prepare_ingestion_plan(
            args.corpus, settings=settings, expected_host=args.expected_host,
            environment=args.environment, sample_size=None if args.all else args.sample_size,
            embedding_generation=args.embedding_generation, batch_size=args.batch_size,
        )
        report = dry_run_report(plan)
        if args.manifest_path:
            saved = json.loads(args.manifest_path.read_text(encoding="utf-8"))
            if saved.get("manifest_sha256") != plan.manifest_sha256 or saved.get("manifest") != plan.manifest():
                raise LegalIngestionError("SAVED_MANIFEST_MISMATCH")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not args.execute:
            print(json.dumps({k: v for k, v in report.items() if k != "manifest"}, ensure_ascii=False))
            return 0
        if (
            not args.allow_live_api or not args.allow_database_writes
            or os.getenv("LEGAL_INGEST_DB_WRITES_ENABLED", "").lower() != "true"
            or args.approved_manifest_sha256 != plan.manifest_sha256
        ):
            raise LegalIngestionError("EXPLICIT_EXECUTION_APPROVAL_REQUIRED")
        settings.require_live_configuration()
        db = get_supabase_settings()
        if not db.is_configured:
            raise LegalIngestionError("SUPABASE_CONFIGURATION_MISSING")
        validate_destination(db.url, plan.expected_host)
        stop = Event()
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        repository = SupabaseLegalVectorRepository(get_supabase_client())
        from google import genai
        from google.genai import types

        from app.integrations.ai.runtime import GeminiRuntime

        runtime = GeminiRuntime.from_env()
        if args.telemetry_output:
            args.telemetry_output.parent.mkdir(parents=True, exist_ok=True)

            def record_attempt(event):
                payload = {"timestamp_utc": datetime.now(UTC).isoformat(), **asdict(event)}
                with args.telemetry_output.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(payload, separators=(",", ":")) + "\n")

            runtime.event_sink = record_attempt
        google_client = genai.Client(
            api_key=settings.api_key,
            http_options=types.HttpOptions(
                timeout=settings.timeout_ms,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        provider = GeminiEmbeddingProvider(
            settings, client=google_client, runtime=runtime,
            cache_namespace=plan.namespace.namespace_id,
            cache=SQLiteEmbeddingCache(Path(settings.sqlite_cache_path or ".tmp-legal-ingestion/embedding-cache.sqlite3")),
        )
        summary = LegalEmbeddingIngestionWorker(repository, provider, cancelled=stop.is_set).run(
            plan, execute=True, allow_live_api=True, allow_database_writes=True,
            approved_manifest_sha256=args.approved_manifest_sha256, database_url=db.url,
            execution_batch_size=args.execution_batch_size,
        )
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary["status"] == "completed" else 2
    except (LegalIngestionError, LegalVectorStoreError) as exc:
        print(json.dumps({"status": "BLOCKED_OR_FAILED", "code": str(exc)}))
        return 2
    except Exception:
        # No traceback containing credentials or document text in an operational command.
        print(json.dumps({"status": "FAILED", "code": "INGESTION_CONFIGURATION_OR_INPUT_INVALID"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
