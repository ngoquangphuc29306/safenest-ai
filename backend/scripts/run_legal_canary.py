"""Execute only the approved Phase 3D canary; default mode is read-only preflight."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from collections import Counter
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from app.core.config import GeminiEmbeddingSettings, SupabaseSettings  # noqa: E402
from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider, SQLiteEmbeddingCache  # noqa: E402
from app.integrations.ai.runtime import GeminiRuntime  # noqa: E402
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository  # noqa: E402
from app.schemas.legal_activation import payload_hash  # noqa: E402
from app.schemas.legal_ingestion import IngestionPlan, VectorSearchRequest, validate_vector  # noqa: E402
from app.services.legal_ingestion import (  # noqa: E402
    LegalEmbeddingIngestionWorker,
    prepare_ingestion_plan,
    validate_destination,
)

HOST = "fntbymywgrjrdghqmixp.supabase.co"
APPROVED = "698996f6407f3449c83062fb15b81241cf68b0f0d703be30f0c3913ba574fef5"
MANIFEST = Path("../docs/ai/LEGAL_INGESTION_CANARY_MANIFEST.json")
OUTPUT = Path(".tmp-legal-ingestion/canary")


def require(condition, code):
    if not condition:
        raise ValueError(code)


def load_plan(settings):
    saved = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest = saved["manifest"]
    require(saved["manifest_sha256"] == payload_hash(manifest) == APPROVED, "MANIFEST_HASH_MISMATCH")
    require(len(manifest["items"]) == 100, "CANARY_SIZE_MISMATCH")
    full = prepare_ingestion_plan(
        Path("data/legal-corpus"), settings=settings, expected_host=HOST, sample_size=None,
        embedding_generation=manifest["namespace"]["embedding_generation"],
    )
    by_id = {item.chunk.chunk_id: item for item in full.items}
    selected = [by_id[row["chunk_id"]] for row in manifest["items"]]
    plan = IngestionPlan(
        namespace=full.namespace, expected_host=HOST, environment="development",
        documents={key: full.documents[key] for key in manifest["document_payload_sha256"]},
        contexts={key: full.contexts[key] for key in manifest["context_payload_sha256"]},
        items=selected, corpus_counts=full.corpus_counts, batch_size=manifest["batch_size"],
        max_api_requests=manifest["max_api_requests"],
        max_embedding_tokens=manifest["max_embedding_tokens"],
        price_usd_per_million_tokens=manifest["price_usd_per_million_tokens"],
    )
    require(plan.manifest() == manifest and plan.manifest_sha256 == APPROVED, "LIVE_SOURCE_PLAN_MISMATCH")
    require(plan.batch_size == 5 and plan.max_api_requests == 600, "BUDGET_MISMATCH")
    require(plan.max_embedding_tokens == 2_380_800, "TOKEN_BUDGET_MISMATCH")
    return plan


def rows(client, table, namespace):
    return client.table("legal_rag_" + table).select("*").eq("namespace_id", namespace).execute().data


def read_and_validate(client, plan):
    ns = plan.namespace.namespace_id
    stored_ns = rows(client, "namespaces", ns)
    require(len(stored_ns) == 1, "NAMESPACE_MISSING")
    require(stored_ns[0]["payload"] == {"namespace_id": ns, **plan.namespace.model_dump(mode="json")},
            "NAMESPACE_MISMATCH")
    expected = {item.chunk.chunk_id: item for item in plan.items}
    chunks = rows(client, "chunks", ns)
    embeddings = rows(client, "embeddings", ns)
    require(len(embeddings) == len({e["chunk_id"] for e in embeddings}), "DUPLICATE_EMBEDDINGS")
    require({c["chunk_id"] for c in chunks} <= set(expected), "OUTSIDE_CANARY_CHUNKS")
    for chunk in chunks:
        require(chunk["payload"] == expected[chunk["chunk_id"]].model_dump(mode="json"), "STORED_CHUNK_MISMATCH")
        require(chunk["input_sha256"] == expected[chunk["chunk_id"]].request.embedding_text_sha256,
                "STORED_INPUT_HASH_MISMATCH")
    for embedding in embeddings:
        item = expected[embedding["chunk_id"]]
        require(embedding["input_sha256"] == item.request.embedding_text_sha256, "VECTOR_INPUT_MISMATCH")
        vector = embedding["embedding"]
        if isinstance(vector, str):
            vector = json.loads(vector)
        validate_vector(vector)
        embedding["embedding"] = vector
        require(0 <= embedding["token_count"] <= plan.namespace.usable_input_tokens, "INVALID_TOKEN_COUNT")
    documents = rows(client, "documents", ns)
    contexts = rows(client, "contexts", ns)
    for doc in documents:
        require(doc["payload"] == plan.documents[doc["document_id"]], "DOCUMENT_PAYLOAD_MISMATCH")
    for context in contexts:
        require(context["payload"] == plan.contexts[context["context_id"]].model_dump(mode="json"),
                "CONTEXT_PAYLOAD_MISMATCH")
    return {
        "counts": {"documents": len(documents), "contexts": len(contexts),
                   "chunks": len(chunks), "embeddings": len(embeddings)},
        "embeddings": {e["chunk_id"]: e for e in embeddings},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--verify-only", action="store_true", help="Validate stored canary without API or writes")
    parser.add_argument("--check-idempotency", action="store_true", help="Replay completed run with a forbidden API client")
    parser.add_argument("--load-env", action="store_true", help="Load authorized local secrets without printing them")
    args = parser.parse_args()
    if args.load_env:
        from dotenv import dotenv_values
        for key, value in dotenv_values(".env").items():
            if value is not None:
                os.environ.setdefault(key, value)
    settings = GeminiEmbeddingSettings.from_env()
    require(settings.model == "gemini-embedding-2" and settings.output_dimensionality == 768,
            "MODEL_DIMENSION_MISMATCH")
    require(1 <= settings.max_attempts <= 3 and settings.timeout_ms <= 30_000, "RETRY_TIMEOUT_LIMIT")
    settings = replace(settings, live_requests_enabled=args.execute)
    db = SupabaseSettings()
    validate_destination(db.url, HOST)
    require(db.is_configured and bool(settings.api_key), "CREDENTIALS_MISSING")
    plan = load_plan(settings)
    from supabase import create_client
    client = create_client(db.url, db.service_role_key)
    repository = SupabaseLegalVectorRepository(client)
    repository.preflight()
    before = read_and_validate(client, plan)
    stage_c = json.loads(Path("../docs/ai/LEGAL_INGESTION_STAGE_C_MANIFEST.json").read_text(encoding="utf-8"))
    stage_ids = {r["chunk_id"] for r in stage_c["manifest"]["items"]}
    require(len(stage_ids) == 16 and stage_ids <= set(before["embeddings"]), "STAGE_C_REUSE_MISMATCH")
    runtime = GeminiRuntime.from_env()
    limit = runtime.model_limits.get(settings.model, runtime.default_limit)
    summary = {
        "manifest_sha256": plan.manifest_sha256, "namespace_id": plan.namespace.namespace_id,
        "host": HOST, "snapshot": plan.namespace.corpus_snapshot_sha256,
        "before": before["counts"], "selected": len(plan.items), "stage_c_reusable": 16,
        "new_embeddings_remaining": 100 - len(before["embeddings"]),
        "runtime_limits": asdict(limit), "batch_size": plan.batch_size,
        "request_cap": plan.max_api_requests, "token_cap": plan.max_embedding_tokens,
    }
    print(json.dumps({"preflight": summary}), flush=True)
    if args.check_idempotency:
        require(before["counts"] == {"documents": 20, "contexts": 73, "chunks": 100, "embeddings": 100},
                "CANARY_NOT_COMPLETE")

        class ForbiddenModels:
            calls = 0

            def count_tokens(self, **kwargs):
                self.calls += 1
                raise RuntimeError("IDEMPOTENCY_UNEXPECTED_API_CALL")

            embed_content = count_tokens

        forbidden = ForbiddenModels()
        no_api_provider = GeminiEmbeddingProvider(
            replace(settings, live_requests_enabled=True),
            client=SimpleNamespace(models=forbidden),
        )
        run = LegalEmbeddingIngestionWorker(repository, no_api_provider).run(
            plan, execute=True, allow_live_api=True, allow_database_writes=True,
            approved_manifest_sha256=APPROVED, database_url=db.url,
        )
        require(run["status"] == "completed" and forbidden.calls == 0, "IDEMPOTENCY_FAILED")
        require(read_and_validate(client, plan)["counts"] == before["counts"], "REPLAY_COUNTS_CHANGED")
        print(json.dumps({"idempotency": {"run": run, "gemini_requests": forbidden.calls}}), flush=True)
        return 0
    if not args.execute and not args.verify_only:
        return 0
    if args.verify_only:
        require(before["counts"] == {"documents": 20, "contexts": 73, "chunks": 100, "embeddings": 100},
                "FINAL_COUNTS_MISMATCH")
        searches = []
        for category in ("document", "appendix", "amendment_quote"):
            item = next(i for i in plan.items if i.chunk.scope_category == category)
            vector = before["embeddings"][item.chunk.chunk_id]["embedding"]
            for approximate in (False, True):
                result = repository.search(VectorSearchRequest(
                    namespace=plan.namespace, vector=vector, limit=5,
                    scope_category=category, approximate=approximate,
                ))
                require(bool(result) and abs(result[0]["distance"]) < 0.00001,
                        "SELF_SIMILARITY_FAILED")
                expected = {i.chunk.chunk_id: i.model_dump(mode="json") for i in plan.items}
                require(all(r["payload"] == expected[r["chunk_id"]] for r in result),
                        "SEARCH_METADATA_MISMATCH")
                searches.append({"scope": category, "approximate": approximate,
                                 "query_chunk_id": item.chunk.chunk_id,
                                 "matches": [{k: r[k] for k in ("chunk_id", "distance")} for r in result]})
        telemetry_path = OUTPUT / "attempts.jsonl"
        events = [json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()]
        require(all(e["run_id"] == plan.run_id for e in events), "TELEMETRY_RUN_MISMATCH")
        counts = Counter((e["operation"], e["outcome"]) for e in events)
        summary.update(searches=searches, attempts={str(k): v for k, v in counts.items()},
                       retries=sum(e["attempt"] > 1 for e in events),
                       embedding_input_tokens_verified=sum(
                           e["input_token_count"] or 0 for e in events
                           if e["operation"] == "embedding" and e["outcome"] == "success"
                       ))
        summary["latency_ms"] = {
            operation: {
                "median": statistics.median(values),
                "p95": sorted(values)[max(0, (len(values) * 95 + 99) // 100 - 1)],
                "max": max(values),
            }
            for operation in ("count_tokens", "embedding")
            if (values := [e["latency_ms"] for e in events if e["operation"] == operation])
        }
        summary["cost_estimate_usd_at_manifest_rate"] = (
            summary["embedding_input_tokens_verified"] * plan.price_usd_per_million_tokens / 1_000_000
        )
        print(json.dumps({"verification": summary}), flush=True)
        return 0
    OUTPUT.mkdir(parents=True, exist_ok=True)
    events = []
    telemetry_path = OUTPUT / "attempts.jsonl"

    def collect(event):
        record = {"timestamp_utc": datetime.now(UTC).isoformat(), **asdict(event)}
        with telemetry_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        events.append(record)
        if len(events) % 5 == 0 or event.outcome == "error":
            print(json.dumps({"attempts": len(events), "operation": event.operation,
                              "outcome": event.outcome, "category": event.error_category}), flush=True)

    runtime.event_sink = collect
    from google import genai
    from google.genai import types
    google_client = genai.Client(
        api_key=settings.api_key,
        http_options=types.HttpOptions(timeout=settings.timeout_ms, retry_options=types.HttpRetryOptions(attempts=1)),
    )
    provider = GeminiEmbeddingProvider(
        settings, client=google_client, runtime=runtime, cache_namespace=plan.namespace.namespace_id,
        cache=SQLiteEmbeddingCache(Path(".tmp-legal-ingestion/embedding-cache.sqlite3")),
    )
    options = dict(execute=True, allow_live_api=True, allow_database_writes=True,
                   approved_manifest_sha256=APPROVED, database_url=db.url)
    started = time.monotonic()
    run = LegalEmbeddingIngestionWorker(repository, provider).run(plan, **options)
    summary.update(run=run, elapsed_seconds=round(time.monotonic() - started, 3))
    (OUTPUT / "run-result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({"run": run}), flush=True)
    if run["status"] != "completed":
        return 2
    after = read_and_validate(client, plan)
    require(after["counts"] == {"documents": 20, "contexts": 73, "chunks": 100, "embeddings": 100},
            "FINAL_COUNTS_MISMATCH")
    for chunk_id, old in before["embeddings"].items():
        require(old == after["embeddings"][chunk_id], "EXISTING_VECTOR_CHANGED")

    class ForbiddenModels:
        calls = 0

        def count_tokens(self, **kwargs):
            self.calls += 1
            raise RuntimeError("IDEMPOTENCY_UNEXPECTED_API_CALL")

        embed_content = count_tokens

    forbidden = ForbiddenModels()
    no_api_provider = GeminiEmbeddingProvider(settings, client=SimpleNamespace(models=forbidden), runtime=runtime)
    repeat = LegalEmbeddingIngestionWorker(repository, no_api_provider).run(plan, **options)
    require(repeat["status"] == "completed" and forbidden.calls == 0, "IDEMPOTENCY_FAILED")
    require(read_and_validate(client, plan) == after, "REPEAT_CHANGED_STORED_DATA")
    searches = []
    for category in ("document", "appendix", "amendment_quote"):
        item = next(i for i in plan.items if i.chunk.scope_category == category)
        vector = after["embeddings"][item.chunk.chunk_id]["embedding"]
        for approximate in (False, True):
            result = repository.search(VectorSearchRequest(
                namespace=plan.namespace, vector=vector, limit=5,
                scope_category=category, approximate=approximate,
            ))
            require(bool(result) and abs(result[0]["distance"]) < 0.00001, "SELF_SIMILARITY_FAILED")
            expected = {i.chunk.chunk_id: i.model_dump(mode="json") for i in plan.items}
            require(all(r["payload"] == expected[r["chunk_id"]] for r in result), "SEARCH_METADATA_MISMATCH")
            searches.append({"scope": category, "approximate": approximate,
                             "query_chunk_id": item.chunk.chunk_id,
                             "matches": [{k: r[k] for k in ("chunk_id", "distance")} for r in result]})
    summary.update(after=after["counts"], idempotency_api_calls=forbidden.calls, searches=searches)
    # Include earlier interrupted attempts of this immutable run in final accounting.
    events = [json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()]
    require(all(e["run_id"] == plan.run_id for e in events), "TELEMETRY_RUN_MISMATCH")
    summary["new_embeddings_completed_total"] = 100 - len(stage_ids)
    summary["attempts"] = dict(Counter(e["operation"] for e in events))
    summary["retries"] = sum(e["attempt"] > 1 for e in events)
    summary["errors"] = dict(Counter(e["error_category"] for e in events if e["outcome"] == "error"))
    summary["latency_ms"] = {}
    for operation in summary["attempts"]:
        values = sorted(e["latency_ms"] for e in events if e["operation"] == operation)
        summary["latency_ms"][operation] = {"median": statistics.median(values),
                                            "p95": values[max(0, (len(values) * 95 + 99) // 100 - 1)],
                                            "max": max(values)}
    summary["embedding_input_tokens_verified"] = sum(
        e["token_count"] or 0 for e in events if e["operation"] == "embedding" and e["outcome"] == "success"
    )
    summary["cost_estimate_usd_at_manifest_rate"] = (
        summary["embedding_input_tokens_verified"] * plan.price_usd_per_million_tokens / 1_000_000
    )
    summary["decision"] = "GO_CANARY_COMPLETE"
    summary["timestamp_utc"] = datetime.now(UTC).isoformat()
    (OUTPUT / "run-result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Never print SDK/HTTP exception details or payloads.
        error = {"status": "STOPPED", "error_type": type(exc).__name__}
        if isinstance(exc, LegalVectorStoreError):
            error["code"] = exc.code
        print(json.dumps(error), flush=True)
        raise SystemExit(2) from None
