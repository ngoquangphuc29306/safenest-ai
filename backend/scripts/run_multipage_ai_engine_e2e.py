"""Bounded two-page live AI Engine evaluation; defaults to offline preparation."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse
from uuid import NAMESPACE_URL, uuid5

from app.core.config import GeminiEmbeddingSettings, GeminiOcrSettings, get_supabase_settings
from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider
from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
)
from app.integrations.ai.gemini_legal_reasoning import GeminiLegalReasoner, GeminiReasoningSettings
from app.integrations.ai.gemini_ocr import GeminiVisionOcrProvider
from app.integrations.ai.runtime import GeminiRuntime
from app.integrations.contract_files import validate_file
from app.integrations.supabase.client import get_supabase_client
from app.repositories.legal_vectors import SupabaseLegalVectorRepository
from app.schemas.extractions import ContractImageBatch, ContractImagePageInput
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.extractions import DigitalPdfExtractor, ExtractionRouter
from app.services.legal_retrieval import HybridRetrievalService
from app.services.mvp_contract_review import MvpContractReviewService
from scripts.run_ai_engine_live_mvp import EXPECTED_HOST, MODEL, load_approved_namespace

FIXTURES = Path(__file__).resolve().parents[1] / "tests/fixtures/contracts"
OUTPUT = FIXTURES / "review_output/2.0-2.2"
# Visual preflight: first image begins with title/Điều 1; second bears printed page 2 and continues Điều 2.
ORDERED_IMAGES = ((1, "2.0.jpg"), (2, "2.2.jpg"))
MAX_CLAUSES = 5
MAX_GEMINI_REQUESTS = 38  # 2 OCR + 5*2 query + 5*1*2*2 embedding + 3*2 reasoning.
MAX_ESTIMATED_GEMINI_COST_USD = 0.12
_COST_RESERVATION = {
    "ocr": (8192 * 0.25 + 8192 * 1.50) / 1_000_000,
    "legal_query_count_tokens": 2048 * 0.30 / 1_000_000,
    "legal_query_generation": (2048 * 0.30 + 384 * 2.50) / 1_000_000,
    "count_tokens": 7936 * 0.20 / 1_000_000,
    "embedding": 7936 * 0.20 / 1_000_000,
    "legal_reasoning_count_tokens": 2048 * 0.30 / 1_000_000,
    "legal_reasoning_generation": (2048 * 0.30 + 1024 * 2.50) / 1_000_000,
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare() -> tuple[ContractImageBatch, dict]:
    """Bind the visually confirmed page order and corpus namespace without network calls."""
    pages = []
    hashes = []
    for _page_number, filename in ORDERED_IMAGES:
        path = FIXTURES / filename
        content_type, _ = validate_file(path)
        if content_type != "image/jpeg":
            raise ValueError("input_image_type_invalid")
        hashes.append(_sha256(path))
    if len(set(hashes)) != len(hashes):
        raise ValueError("duplicate_source_image")
    contract_id = uuid5(NAMESPACE_URL, "safenest-private-e2e:" + ":".join(hashes))
    for (page_number, filename), source_hash in zip(ORDERED_IMAGES, hashes, strict=True):
        pages.append(ContractImagePageInput(
            contract_id=contract_id, page_number=page_number,
            source_path=FIXTURES / filename, image_reference=f"private-fixture-page-{page_number}",
            content_type="image/jpeg", expected_sha256=source_hash,
        ))
    batch = ContractImageBatch(contract_id=contract_id, order_confirmed=True,
                               expected_page_count=2, pages=pages)
    namespace = load_approved_namespace()
    preparation = {
        "status": "offline_prepared", "contract_id": str(contract_id),
        "page_order_basis": "visual_title_then_printed_page_2_and_article_continuation",
        "pages": [{"page_number": page.page_number, "image_sha256": page.expected_sha256}
                  for page in pages],
        "namespace_id": namespace.namespace_id, "expected_supabase_host": EXPECTED_HOST,
        "models": {"ocr": "gemini-3.1-flash-lite", "query_reasoning": MODEL,
                   "embedding": namespace.model_id},
        "limits": {"pages": 2, "clauses": MAX_CLAUSES,
                   "retrieval_queries_per_clause": 1, "rewrites_per_query": 1,
                   "reasoning_clauses": 3, "top_k_reasoning_references": 2,
                   "gemini_requests": MAX_GEMINI_REQUESTS,
                   "ocr_output_tokens_per_page": 8192,
                   "query_input_output_tokens": [2048, 384],
                   "reasoning_input_output_tokens": [2048, 1024],
                   "timeout_ms": 30000, "retries": 0,
                   "estimated_gemini_cost_ceiling_usd": MAX_ESTIMATED_GEMINI_COST_USD},
        "live_requests": 0,
    }
    return batch, preparation


def execute(*, run_id: str) -> dict:
    if not run_id.isascii() or not run_id.replace("_", "").isalnum() or len(run_id) > 32:
        raise ValueError("invalid_run_id")
    batch, preparation = prepare()
    namespace = load_approved_namespace()
    key = os.getenv("GEMINI_API_KEY", "").strip()
    ocr_settings = replace(GeminiOcrSettings.from_env(), max_attempts=1,
                           timeout_ms=30_000, max_output_tokens=8192)
    if any(os.getenv(name, "").strip() not in {"", MODEL} for name in (
        "GEMINI_LEGAL_QUERY_MODEL", "GEMINI_LEGAL_REASONING_MODEL",
    )):
        raise ValueError("legal_model_configuration_mismatch")
    query_settings = GeminiLegalQuerySettings(api_key=key, model=MODEL, max_attempts=1)
    reasoning_settings = GeminiReasoningSettings(api_key=key, model=MODEL)
    embedding_settings = replace(GeminiEmbeddingSettings.from_env(),
                                 live_requests_enabled=True, max_attempts=1,
                                 timeout_ms=30_000)
    if (not key or ocr_settings.model != "gemini-3.1-flash-lite"
            or query_settings.model != MODEL or reasoning_settings.model != MODEL
            or query_settings.api_key != key or reasoning_settings.api_key != key
            or embedding_settings.api_key != key
            or embedding_settings.model != namespace.model_id
            or embedding_settings.model_revision != namespace.model_revision
            or embedding_settings.output_dimensionality != namespace.output_dimensionality
            or embedding_settings.input_policy_version != namespace.input_policy_version
            or embedding_settings.usable_input_tokens != namespace.usable_input_tokens):
        raise ValueError("live_model_or_namespace_configuration_mismatch")
    supabase = get_supabase_settings()
    if not supabase.service_role_key or urlparse(supabase.url).hostname != EXPECTED_HOST:
        raise ValueError("supabase_project_configuration_mismatch")

    from google import genai
    from google.genai import types

    OUTPUT.mkdir(parents=True, exist_ok=True)
    ledger_path = OUTPUT / f"{run_id}_request_ledger.jsonl"
    result_path = OUTPUT / f"{run_id}_result.json"
    if result_path.exists() or ledger_path.exists():
        raise ValueError("run_artifact_already_exists")
    requested: list[str] = []
    events = []
    reserved_cost = 0.0
    with ledger_path.open("x", encoding="utf-8") as ledger:
        def reserve(operation: str) -> None:
            nonlocal reserved_cost
            forecast = _COST_RESERVATION.get(operation)
            if (forecast is None or len(requested) >= MAX_GEMINI_REQUESTS
                    or reserved_cost + forecast > MAX_ESTIMATED_GEMINI_COST_USD):
                raise ValueError("gemini_request_budget_exhausted")
            requested.append(operation)
            reserved_cost += forecast
            ledger.write(json.dumps({"attempt": len(requested), "operation": operation,
                                     "estimated_cost_reserved_usd": round(reserved_cost, 6)}) + "\n")
            ledger.flush()
            os.fsync(ledger.fileno())

        class BudgetedRuntime(GeminiRuntime):
            def request(self, call, **kwargs):
                if kwargs.get("operation") == "ocr":
                    kwargs["before_attempt"] = reserve
                return super().request(call, **kwargs)

        runtime = BudgetedRuntime.from_env()
        runtime.event_sink = events.append
        try:
            with genai.Client(vertexai=False, api_key=key,
                              http_options=types.HttpOptions(
                                  api_version="v1beta", timeout=30_000,
                                  retry_options=types.HttpRetryOptions(attempts=1),
                              )) as client:
                ocr = GeminiVisionOcrProvider(ocr_settings, runtime=runtime)
                ocr._client = client
                router = ExtractionRouter(DigitalPdfExtractor(40), ocr)
                extraction = router.extract_image_batch(batch)
                (OUTPUT / f"{run_id}_ocr.json").write_text(
                    extraction.model_dump_json(indent=2), encoding="utf-8",
                )
                clauses = extract_contract_clauses(extraction)
                (OUTPUT / f"{run_id}_clauses.json").write_text(
                    json.dumps([item.model_dump(mode="json") for item in clauses],
                               ensure_ascii=False, indent=2), encoding="utf-8",
                )
                if len(clauses) > MAX_CLAUSES:
                    raise ValueError("clause_budget_exceeded_after_ocr")

                repository = SupabaseLegalVectorRepository(get_supabase_client(), max_attempts=1)
                repository.preflight()
                rows = repository.client.table("legal_rag_namespaces").select(
                    "namespace_id,payload").eq("namespace_id", namespace.namespace_id).execute().data
                expected = {"namespace_id": namespace.namespace_id,
                            **namespace.model_dump(mode="json")}
                if not isinstance(rows, list) or len(rows) != 1 or rows[0].get("payload") != expected:
                    raise ValueError("live_namespace_row_mismatch")
                generator = GeminiLegalQueryGenerator(
                    replace(query_settings, max_attempts=1, timeout_ms=30_000),
                    client=client, runtime=runtime, on_request=reserve,
                )
                embedding = GeminiEmbeddingProvider(embedding_settings, runtime=runtime,
                                                    on_request=reserve)
                retrieval = HybridRetrievalService(namespace, embedding, repository)
                reasoner = GeminiLegalReasoner(reasoning_settings, client=client,
                                               runtime=runtime, on_request=reserve)
                report = MvpContractReviewService(
                    generator, retrieval, reasoner=reasoner,
                    max_retrieval_queries_per_clause=1, max_reasoning_clauses=3,
                ).review_clauses(clauses, contract_id=batch.contract_id,
                                 ocr_run_id=extraction.ocr_run_id)
                (OUTPUT / f"{run_id}_human_review.json").write_text(json.dumps({
                    "contract_id": str(batch.contract_id),
                    "ocr_run_id": str(extraction.ocr_run_id),
                    "status": "PENDING_HUMAN_REVIEW",
                    "semantic_correctness": None, "whole_clause_completeness": None,
                    "clauses": [{"clause_id": item.clause_id, "decision": None}
                                for item in report.items],
                }, ensure_ascii=False, indent=2), encoding="utf-8")
                result = {"status": "completed", "preparation": preparation,
                          "ocr_run_id": str(extraction.ocr_run_id),
                          "report": report.model_dump(mode="json")}
        except Exception as exc:
            result = {"status": "failed", "preparation": preparation,
                      "error_category": getattr(exc, "category", None) or type(exc).__name__}
        result["request_count"] = len(requested)
        result["estimated_cost_reserved_usd"] = round(reserved_cost, 6)
        result["telemetry"] = [{"model": event.model, "operation": event.operation,
                                "outcome": event.outcome, "http_status": event.http_status,
                                "input_tokens": event.input_token_count,
                                "output_tokens": event.output_token_count,
                                "latency_ms": event.latency_ms,
                                "cost_estimate_usd": event.cost_estimate_usd}
                               for event in events]
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": result["status"], "request_count": len(requested),
            "error_category": result.get("error_category"), "result_path": str(result_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-live-authorized", action="store_true")
    parser.add_argument("--run-id", default="multipage_e2e_20261101")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    if args.execute_live_authorized:
        print(json.dumps(execute(run_id=args.run_id), ensure_ascii=False))
    else:
        _, preparation = prepare()
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / "preparation.json").write_text(
            json.dumps(preparation, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(json.dumps({"status": "offline_prepared", "page_count": 2,
                          "request_cap": MAX_GEMINI_REQUESTS,
                          "estimated_cost_ceiling_usd": MAX_ESTIMATED_GEMINI_COST_USD}))


if __name__ == "__main__":
    main()
