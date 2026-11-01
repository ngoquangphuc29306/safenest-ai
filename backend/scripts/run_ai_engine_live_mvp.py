"""One-clause live AI Engine smoke test; all private payloads stay in ignored artifacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx

from app.core.config import GeminiEmbeddingSettings, get_supabase_settings
from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider
from app.integrations.ai.gemini_legal_queries import (
    _ISSUE_TYPES,
    _REFERENCE,
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    _Candidate,
)
from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningSettings,
    reasoning_transport_schema,
)
from app.integrations.ai.runtime import GeminiRuntime, ModelPricing
from app.integrations.supabase.client import get_supabase_client
from app.repositories.legal_vectors import SupabaseLegalVectorRepository
from app.schemas.contract_legal_queries import LegalQuery, LegalQueryGeneration
from app.schemas.legal_activation import payload_hash
from app.schemas.legal_ingestion import VectorNamespace
from app.services.legal_retrieval import HybridRetrievalService
from app.services.mvp_contract_review import MvpContractReviewService
from scripts.gemini_legacy_schema_control import ARTIFACT_DIRECTORY, load_reviewed_clause

MODEL = "gemini-3.5-flash-lite"
APPROVED_MANIFEST_SHA256 = "5010c311b1bb3d4dcdaf5f58f321d3f6fbfb4c983405270b2e07a9d6fe76f01b"
APPROVED_NAMESPACE_ID = "57c0396bfaa7d59abff73e84b605d262ba443232fe4d582cd3b1176e1cdcfe22"
EXPECTED_HOST = "fntbymywgrjrdghqmixp.supabase.co"
MAX_GEMINI_REQUESTS = 8
MAX_ESTIMATED_GEMINI_COST_USD = 0.02
PREFIX = "ai_engine_live_mvp_dieu6_20261101"
MANIFEST = Path(__file__).resolve().parents[1] / ".tmp-legal-ingestion/full-run-manifest.json"

# Google Developer API Standard text pricing, checked 2026-11-01; excludes Supabase billing.
_PRICE = {MODEL: ModelPricing(0.30, 2.50),
          "gemini-embedding-2": ModelPricing(0.20, None)}
_WORST_COST = {
    "legal_query_count_tokens": 2048 * 0.30 / 1_000_000,
    "legal_query_generation": (2048 * 0.30 + 384 * 2.50) / 1_000_000,
    "count_tokens": 7936 * 0.20 / 1_000_000,
    "embedding": 7936 * 0.20 / 1_000_000,
    "legal_reasoning_count_tokens": 2048 * 0.30 / 1_000_000,
    "legal_reasoning_generation": (2048 * 0.30 + 1024 * 2.50) / 1_000_000,
}


def load_approved_namespace() -> VectorNamespace:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest = data["manifest"]
    namespace = VectorNamespace.model_validate(manifest["namespace"])
    if (data["manifest_sha256"] != APPROVED_MANIFEST_SHA256
            or payload_hash(manifest) != APPROVED_MANIFEST_SHA256
            or manifest["namespace_id"] != namespace.namespace_id
            or namespace.namespace_id != APPROVED_NAMESPACE_ID
            or manifest["destination"] != {"host": EXPECTED_HOST, "environment": "development"}
            or namespace.model_id != "gemini-embedding-2" or namespace.dataset_kind != "corpus"):
        raise ValueError("approved_namespace_preflight_failed")
    return namespace


def verify_sdk_schema_offline() -> dict:
    """Check the installed SDK's actual JSON envelope with in-memory HTTP only."""
    from google import genai
    from google.genai import types

    seen = []

    def handle(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"candidates": [{
            "finishReason": "STOP", "content": {"role": "model", "parts": [{"text": "{}"}]},
        }]})

    with genai.Client(
        vertexai=False, api_key="offline-placeholder",
        http_options=types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com/", api_version="v1beta",
            timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"transport": httpx.MockTransport(handle)},
        ),
    ) as client:
        client.models.generate_content(
            model=MODEL, contents="offline-placeholder",
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=reasoning_transport_schema(),
                max_output_tokens=1024, temperature=None,
            ),
        )
    if len(seen) != 1 or not seen[0][0].endswith(f"/v1beta/models/{MODEL}:generateContent"):
        raise ValueError("reasoning_sdk_route_invalid")
    config = seen[0][1]["generationConfig"]
    if (config.get("responseJsonSchema") != reasoning_transport_schema()
            or config.get("responseMimeType") != "application/json"
            or config.get("maxOutputTokens") != 1024
            or "responseSchema" in config or "temperature" in config):
        raise ValueError("reasoning_sdk_schema_invalid")
    fingerprint = hashlib.sha256(json.dumps(config["responseJsonSchema"], sort_keys=True).encode()).hexdigest()
    return {"status": "pass", "api_version": "v1beta", "schema_sha256": fingerprint}


def prepare() -> tuple[object, dict, VectorNamespace, dict]:
    clause, binding = load_reviewed_clause(ARTIFACT_DIRECTORY)
    namespace = load_approved_namespace()
    sdk = verify_sdk_schema_offline()
    if clause.query_generation_blockers or len(clause.source_text) > 4000 or not all(
        segment.source_sha256 for segment in clause.source_segments
    ):
        raise ValueError("source_preflight_blocked")
    preparation = {
        **binding, "source_preflight": "pass", "sdk_mock": sdk,
        "namespace_id": namespace.namespace_id, "query_model": MODEL,
        "reasoning_model": MODEL, "embedding_model": namespace.model_id,
        "limits": {"clauses": 1, "retrieval_queries": 1, "rewrites_per_query": 1,
                   "gemini_requests": MAX_GEMINI_REQUESTS, "sdk_retries": 0,
                   "query_input_tokens": 2048, "query_output_tokens": 384,
                   "reasoning_input_tokens": 2048, "reasoning_output_tokens": 1024,
                   "estimated_gemini_cost_usd": MAX_ESTIMATED_GEMINI_COST_USD},
        "live_requests": 0,
    }
    return clause, binding, namespace, preparation


def _live_configuration(namespace: VectorNamespace):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("gemini_key_missing")
    for name in ("GEMINI_LEGAL_QUERY_MODEL", "GEMINI_LEGAL_REASONING_MODEL"):
        configured = os.getenv(name, "").strip()
        if configured and configured != MODEL:
            raise ValueError("legal_model_configuration_mismatch")
    query = GeminiLegalQuerySettings(api_key=key, model=MODEL, max_attempts=1)
    reasoning = GeminiReasoningSettings(api_key=key, model=MODEL)
    embedding = replace(GeminiEmbeddingSettings.from_env(),
                        live_requests_enabled=True, max_attempts=1)
    embedding.require_live_configuration()
    if (embedding.model != namespace.model_id or embedding.model_revision != namespace.model_revision
            or embedding.output_dimensionality != namespace.output_dimensionality
            or embedding.input_policy_version != namespace.input_policy_version
            or embedding.usable_input_tokens != namespace.usable_input_tokens):
        raise ValueError("embedding_namespace_configuration_mismatch")
    supabase = get_supabase_settings()
    if not supabase.service_role_key or urlparse(supabase.url).hostname != EXPECTED_HOST:
        raise ValueError("supabase_project_configuration_mismatch")
    return query, reasoning, embedding


def _saved_real_generator(clause, binding):
    """Reuse one earlier, real Gemini v1 response; never fabricate a query."""
    base = ARTIFACT_DIRECTORY / f"{PREFIX}_attempt2"
    saved = json.loads((ARTIFACT_DIRECTORY / f"{PREFIX}_attempt2_result.json").read_text(
        encoding="utf-8"))
    if any(str(saved.get(name)) != str(binding.get(name)) for name in (
        "contract_id", "ocr_run_id", "clause_id", "source_identity_sha256",
    )) or "QUERY_GENERATION_FAILED" in saved["report"]["review_flags"]:
        raise ValueError("saved_gemini_query_binding_invalid")
    raw = json.loads(Path(f"{base}_query_raw.json").read_text(encoding="utf-8"))
    candidate = _Candidate.model_validate_json(raw["response_text"])
    if (candidate.status != "ready" or not candidate.queries
            or any(tag not in _ISSUE_TYPES for tag in candidate.legal_issues)
            or any(_REFERENCE.search(text) for text in candidate.queries)):
        raise ValueError("saved_gemini_query_content_invalid")
    generation = LegalQueryGeneration(
        clause_id=clause.clause_id, status="ready", legal_issues=candidate.legal_issues,
        queries=[LegalQuery(text=text) for text in candidate.queries],
        review_flags=["SAVED_REAL_GEMINI_QUERY_REPLAY"],
    )

    class SavedRealGeminiGenerator:
        def generate(self, item):
            if item.clause_id != clause.clause_id or item.source_text != clause.source_text:
                raise ValueError("saved_gemini_query_source_changed")
            return generation

    return SavedRealGeminiGenerator()


def execute(*, suffix: str = "", replay_saved_generator: bool = False) -> dict:
    clause, binding, namespace, preparation = prepare()
    query_settings, reasoning_settings, embedding_settings = _live_configuration(namespace)
    if suffix and not re.fullmatch(r"[a-z0-9_]{1,20}", suffix):
        raise ValueError("invalid_run_suffix")
    prefix = PREFIX + (f"_{suffix}" if suffix else "")
    result_path = ARTIFACT_DIRECTORY / f"{prefix}_result.json"
    ledger_path = ARTIFACT_DIRECTORY / f"{prefix}_ledger.jsonl"
    if result_path.exists() or ledger_path.exists():
        raise ValueError("live_run_already_reserved")
    events = []
    requested = []
    reserved_cost = 0.0
    runtime = GeminiRuntime.from_env()
    runtime.model_pricing.update(_PRICE)
    runtime.event_sink = events.append

    with ledger_path.open("x", encoding="utf-8") as ledger:
        def reserve(operation):
            nonlocal reserved_cost
            forecast = _WORST_COST.get(operation)
            if (forecast is None or len(requested) >= MAX_GEMINI_REQUESTS
                    or reserved_cost + forecast > MAX_ESTIMATED_GEMINI_COST_USD):
                raise ValueError("live_gemini_budget_exhausted")
            requested.append(operation)
            reserved_cost += forecast
            ledger.write(json.dumps({"attempt": len(requested), "operation": operation}) + "\n")
            ledger.flush()

        try:
            from google import genai
            from google.genai import types

            google_client = genai.Client(
                vertexai=False, api_key=query_settings.api_key,
                http_options=types.HttpOptions(
                    api_version="v1beta", timeout=30_000,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )

            class CapturingModels:
                def __init__(self, label):
                    self.path = ARTIFACT_DIRECTORY / f"{prefix}_{label}_raw.json"

                def count_tokens(self, **kwargs):
                    return google_client.models.count_tokens(**kwargs)

                def generate_content(self, **kwargs):
                    response = google_client.models.generate_content(**kwargs)
                    self.path.write_text(json.dumps({
                        "response_text": response.text,
                        "finish_reasons": [str(getattr(item, "finish_reason", None))
                                           for item in (getattr(response, "candidates", None) or [])],
                    }, ensure_ascii=False), encoding="utf-8")
                    return response

            client = get_supabase_client()
            repository = SupabaseLegalVectorRepository(client, max_attempts=1)
            repository.preflight()
            rows = client.table("legal_rag_namespaces").select("namespace_id,payload").eq(
                "namespace_id", namespace.namespace_id).execute().data
            expected = {"namespace_id": namespace.namespace_id,
                        **namespace.model_dump(mode="json")}
            if not isinstance(rows, list) or len(rows) != 1 or rows[0].get("payload") != expected:
                raise ValueError("live_namespace_row_mismatch")
            generator = (_saved_real_generator(clause, binding) if replay_saved_generator else
                         GeminiLegalQueryGenerator(
                             query_settings, client=SimpleNamespace(models=CapturingModels("query")),
                             runtime=runtime, on_request=reserve,
                         ))
            embedding = GeminiEmbeddingProvider(embedding_settings, runtime=runtime,
                                                on_request=reserve)
            retrieval = HybridRetrievalService(namespace, embedding, repository)
            reasoner = GeminiLegalReasoner(
                reasoning_settings, client=SimpleNamespace(models=CapturingModels("reasoning")),
                runtime=runtime, on_request=reserve,
            )
            report = MvpContractReviewService(
                generator, retrieval, reasoner=reasoner, max_reasoning_clauses=1,
                max_retrieval_queries_per_clause=1,
            ).review_clauses([clause], contract_id=clause.contract_id,
                             ocr_run_id=binding["ocr_run_id"])
            item = report.items[0]
            payload = {**binding, "namespace_id": namespace.namespace_id,
                       "status": "completed", "report": report.model_dump(mode="json"),
                       "query_source": ("saved_real_gemini_attempt2" if replay_saved_generator
                                        else "live_gemini_current_run")}
            summary = {
                "status": "completed", "gemini_requests": len(requested),
                "operations": requested, "namespace_id": namespace.namespace_id,
                "retrieval_attempts": len([x for x in item.query_attempts
                                           if x.outcome in {"accepted_reference", "retry", "abstain"}]),
                "retrieved_candidates": item.retrieved_candidate_count,
                "validated_references": len(item.legal_references),
                "source_checked_references": len(item.reference_contexts),
                "reasoning_status": item.reasoning_status,
                "risk_count": len(item.potential_risks),
                "report_status": report.status, "review_flags": report.review_flags,
                "query_source": payload["query_source"],
            }
        except Exception as exc:
            category = getattr(exc, "category", None) or getattr(exc, "code", None)
            payload = {**binding, "namespace_id": namespace.namespace_id,
                       "status": "failed", "error_category": category or type(exc).__name__}
            summary = {"status": "failed", "gemini_requests": len(requested),
                       "operations": requested, "error_category": payload["error_category"]}
        usage = [{"model": event.model, "operation": event.operation,
                  "outcome": event.outcome, "http_status": event.http_status,
                  "error_category": event.error_category, "latency_ms": event.latency_ms,
                  "input_tokens": event.input_token_count,
                  "output_tokens": event.output_token_count,
                  "cost_estimate_usd": event.cost_estimate_usd,
                  "correlation_id": event.correlation_id} for event in events]
        payload["telemetry"] = usage
        payload["gemini_request_count"] = len(requested)
        payload["maximum_reserved_cost_usd"] = round(reserved_cost, 6)
        result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        summary["input_tokens_reported"] = sum(x["input_tokens"] or 0 for x in usage)
        summary["output_tokens_reported"] = sum(x["output_tokens"] or 0 for x in usage)
        summary["maximum_reserved_cost_usd"] = payload["maximum_reserved_cost_usd"]
        return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-live-authorized", action="store_true")
    parser.add_argument("--run-suffix", default="")
    parser.add_argument("--replay-saved-generator", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    if args.execute_live_authorized:
        print(json.dumps(execute(suffix=args.run_suffix,
                                 replay_saved_generator=args.replay_saved_generator), ensure_ascii=False))
    else:
        _clause, _binding, _namespace, preparation = prepare()
        path = ARTIFACT_DIRECTORY / f"{PREFIX}_preparation.json"
        path.write_text(json.dumps(preparation, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "offline_prepared", "source_preflight": "pass",
                          "sdk_mock": "pass", "namespace_id": preparation["namespace_id"],
                          "maximum_gemini_requests": MAX_GEMINI_REQUESTS,
                          "estimated_cost_cap_usd": MAX_ESTIMATED_GEMINI_COST_USD}))


if __name__ == "__main__":
    main()
