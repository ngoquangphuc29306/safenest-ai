"""One-shot, synthetic-only Gemini Embedding 2 live smoke test."""

from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from zoneinfo import ZoneInfo

from app.core.config import GeminiEmbeddingSettings, get_gemini_embedding_settings
from app.services.legal_embedding_input import build_query_embedding_text

SYNTHETIC_QUERY = "Người thuê nhà muốn tìm hiểu quyền và nghĩa vụ trong hợp đồng thuê nhà."
PAID_STANDARD_PRICE_USD_PER_MILLION_TOKENS = 0.20
REPORT_PATH = Path("../docs/ai/GEMINI_EMBEDDING_LIVE_SMOKE_TEST.md")


def _status_code(error: Exception) -> int | None:
    response = getattr(error, "response", None)
    value = (
        getattr(error, "code", None)
        or getattr(error, "status_code", None)
        or getattr(response, "status_code", None)
    )
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _error_category(error: Exception) -> str:
    code = _status_code(error)
    safe_text = str(error).lower()
    if code in {401, 403} or any(
        marker in safe_text
        for marker in ("api_key_invalid", "invalid api key", "unauthorized", "permission denied")
    ):
        return "AUTHORIZATION_ERROR"
    if code == 429:
        return "QUOTA_OR_RATE_LIMIT_ERROR"
    if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower():
        return "TIMEOUT"
    if code in {400, 404} or any(
        marker in safe_text for marker in ("unsupported", "not supported", "unimplemented")
    ):
        return "UNSUPPORTED_MODEL_OPERATION"
    return "PROVIDER_ERROR"


def _usage_count(response: object) -> int | None:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        usage = getattr(response, "usageMetadata", None)
    if usage is None:
        return None
    for name in ("prompt_token_count", "promptTokenCount", "total_token_count", "totalTokenCount"):
        value = getattr(usage, name, None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def run_smoke(
    settings: GeminiEmbeddingSettings,
    client: object,
    *,
    verified_token_count: int | None = None,
) -> dict:
    """Use exactly one fixed synthetic query; never consumes parser/corpus inputs."""
    if settings.model != "gemini-embedding-2" or settings.output_dimensionality != 768:
        raise RuntimeError("smoke_test_model_or_dimension_mismatch")
    settings.require_live_configuration()

    final_text = build_query_embedding_text(SYNTHETIC_QUERY)
    report = {
        "status": "STARTED",
        "timestamp": datetime.now(UTC).astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).isoformat(),
        "sdk_version": version("google-genai"),
        "model": settings.model,
        "dimension": settings.output_dimensionality,
        "query_format": "task: search result | query: {content}",
        "count_tokens": {"status": "NOT_ATTEMPTED", "count": None, "error_category": None},
        "embedding": {
            "status": "NOT_ATTEMPTED",
            "returned_embeddings": None,
            "dimension": None,
            "all_values_finite": None,
            "norm": None,
            "auto_truncate": "UNSUPPORTED_IN_GEMINI_DEVELOPER_API; omitted",
            "task_type_sent": False,
            "error_category": None,
        },
        "usage_prompt_tokens": None,
        "token_usage_matches_count": None,
        "approx_paid_standard_cost_usd": None,
        "request_attempts_this_invocation": {"count_tokens": 0, "embed_content": 0},
        "cumulative_smoke_request_attempts": {"count_tokens": 0, "embed_content": 0},
        "count_tokens_reused_from_prior_smoke": verified_token_count is not None,
        "supabase_used": False,
        "vector_saved": False,
    }

    if verified_token_count is not None:
        if (
            isinstance(verified_token_count, bool)
            or verified_token_count < 0
            or verified_token_count > settings.usable_input_tokens
        ):
            raise ValueError("prior_synthetic_token_count_invalid_or_over_budget")
        report["count_tokens"] = {
            "status": "SUPPORTED",
            "count": verified_token_count,
            "error_category": None,
            "reused_from_prior_attempt": True,
        }
        report["cumulative_smoke_request_attempts"]["count_tokens"] = 1
    else:
        report["request_attempts_this_invocation"]["count_tokens"] = 1
        try:
            count_response = client.models.count_tokens(model=settings.model, contents=final_text)
            count = getattr(count_response, "total_tokens", None)
            if count is None:
                count = getattr(count_response, "totalTokens", None)
            if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                report["count_tokens"] = {"status": "SUPPORTED", "count": count, "error_category": None}
            else:
                report["count_tokens"] = {
                    "status": "INVALID_RESPONSE",
                    "count": None,
                    "error_category": "INVALID_TOKEN_COUNT_RESPONSE",
                }
            report["cumulative_smoke_request_attempts"]["count_tokens"] = 1
        except Exception as error:
            category = _error_category(error)
            report["cumulative_smoke_request_attempts"]["count_tokens"] = 1
            report["count_tokens"] = {
                "status": "UNSUPPORTED" if category == "UNSUPPORTED_MODEL_OPERATION" else "FAILED",
                "count": None,
                "error_category": category,
                "error_type": type(error).__name__,
                "status_code": _status_code(error),
            }
            report["status"] = "BLOCKED_AFTER_COUNT_FAILURE"
            return report

        if report["count_tokens"]["status"] != "SUPPORTED":
            report["status"] = "BLOCKED_AFTER_INVALID_COUNT_RESPONSE"
            return report

    try:
        from google.genai import types

        report["request_attempts_this_invocation"]["embed_content"] = 1
        report["cumulative_smoke_request_attempts"]["embed_content"] = 1
        embed_response = client.models.embed_content(
            model=settings.model,
            contents=final_text,
            # The exact query has a successful model token count and is within budget.
            # auto_truncate is unsupported on the Gemini Developer API SDK transport.
            config=types.EmbedContentConfig(output_dimensionality=settings.output_dimensionality),
        )
    except Exception as error:
        report["embedding"].update(
            {
                "status": "FAILED",
                "error_category": _error_category(error),
                "error_type": type(error).__name__,
                "status_code": _status_code(error),
            }
        )
        report["status"] = "EMBEDDING_FAILED"
        return report

    embeddings = getattr(embed_response, "embeddings", None)
    report["embedding"]["returned_embeddings"] = len(embeddings) if embeddings is not None else 0
    if not embeddings or len(embeddings) != 1:
        report["embedding"]["status"] = "INVALID_EMBEDDING_COUNT"
        report["status"] = "EMBEDDING_INVALID"
        return report

    values = getattr(embeddings[0], "values", None)
    valid_values = isinstance(values, (list, tuple)) and all(
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        for value in values
    )
    report["embedding"]["all_values_finite"] = valid_values
    report["embedding"]["dimension"] = len(values) if valid_values else None
    norm = math.sqrt(sum(float(value) ** 2 for value in values)) if valid_values else 0.0
    report["embedding"]["norm"] = round(norm, 8) if valid_values else None
    usage_count = _usage_count(embed_response)
    report["usage_prompt_tokens"] = usage_count
    count = report["count_tokens"]["count"]
    report["token_usage_matches_count"] = (
        usage_count == count if usage_count is not None and count is not None else None
    )
    measured_tokens = usage_count if usage_count is not None else count
    if measured_tokens is not None:
        report["approx_paid_standard_cost_usd"] = round(
            measured_tokens / 1_000_000 * PAID_STANDARD_PRICE_USD_PER_MILLION_TOKENS,
            10,
        )

    if not valid_values or len(values) != settings.output_dimensionality or norm <= 0:
        report["embedding"]["status"] = "INVALID_VECTOR"
        report["status"] = "EMBEDDING_INVALID"
        return report
    report["embedding"]["status"] = "SUCCESS"
    report["status"] = "SUCCESS"
    return report


def render_report(result: dict) -> str:
    count = result["count_tokens"]
    embedding = result["embedding"]
    return f"""# Gemini Embedding Live Smoke Test

**Status: {result['status']}**

## Run

- Timestamp: `{result['timestamp']}` (Asia/Saigon)
- SDK: `google-genai {result['sdk_version']}`
- Model / dimension: `{result['model']}` / {result['dimension']}
- Synthetic query: `{SYNTHETIC_QUERY}`
- Final query format: `{result['query_format']}`
- Request attempts this invocation: `{result['request_attempts_this_invocation']}`
- Cumulative smoke request attempts: `{result['cumulative_smoke_request_attempts']}`
- Supabase used: no; vector saved: no

## Token counting

- API support/result: `{count['status']}`
- Count: `{count['count']}`
- Error category/type: `{count.get('error_category')}` / `{count.get('error_type')}`

## Embedding

- Result: `{embedding['status']}`
- Returned embeddings: `{embedding['returned_embeddings']}`
- Vector dimension: `{embedding['dimension']}`
- All values finite: `{embedding['all_values_finite']}`
- L2 norm: `{embedding['norm']}`
- `auto_truncate`: `{embedding['auto_truncate']}`; `task_type` sent: no
- Exact-input token count must be verified and within the configured budget before embedding.
- Usage prompt tokens: `{result['usage_prompt_tokens']}`
- Usage matches count_tokens: `{result['token_usage_matches_count']}`
- Approximate paid Standard-tier cost: `{result['approx_paid_standard_cost_usd']}` USD (if token usage was returned; estimate only)
- The vector itself was not written to disk or printed.

## API errors

- Count error: `{count.get('error_category')}` (`{count.get('error_type')}`, status `{count.get('status_code')}`)
- Embedding error: `{embedding.get('error_category')}` (`{embedding.get('error_type')}`, status `{embedding.get('status_code')}`)

## Tests and remaining blockers

The separate mocked provider suite should be run with the report. A successful synthetic request verifies API connectivity and output shape only; it does not verify corpus token counts, legal eligibility, production retrieval, or bulk embedding readiness.
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    parser.add_argument(
        "--reuse-verified-count",
        type=int,
        help="Reuse the successful token count for this fixed synthetic query; do not call countTokens again.",
    )
    args = parser.parse_args()
    settings = get_gemini_embedding_settings()
    settings.require_live_configuration()

    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=settings.api_key,
        http_options=types.HttpOptions(
            timeout=settings.timeout_ms,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    result = run_smoke(settings, client, verified_token_count=args.reuse_verified_count)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_report(result), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "SUCCESS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
