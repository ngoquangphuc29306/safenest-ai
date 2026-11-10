"""Effective AI tuning, computed the same way in the parent and in the isolated child.

The parent captures ``effective_settings()`` when it builds the real adapter (an invalid value fails there, at startup)
and the child compares what it actually reads against that snapshot before any provider call. A mismatch stops the
review instead of silently running with defaults. Values are numbers and flags only, never credentials.
"""

from __future__ import annotations

from app.integrations.ai.runtime import GeminiRuntime
from app.services.legal_lexical_query import source_grounded_lexical_enabled
from app.services.screening_budget import ScreeningLimits


class ChildConfigMismatch(RuntimeError):
    """The child's effective settings differ from the approved parent snapshot (names only, no values)."""


def effective_settings() -> dict:
    """Read the settings from the current process environment. Raises ValueError on an invalid value."""
    limits = ScreeningLimits.from_environ()
    runtime = GeminiRuntime.from_env()
    return {
        "screening.max_requests": limits.max_requests,
        "screening.max_input_tokens": limits.max_input_tokens,
        "screening.max_output_tokens": limits.max_output_tokens,
        "runtime.rpm": runtime.default_limit.requests_per_minute,
        "runtime.tpm": runtime.default_limit.tokens_per_minute,
        "runtime.max_concurrency": runtime.max_concurrency,
        "runtime.count_tokens_rpm": runtime.count_tokens_limit.requests_per_minute,
        "runtime.model_limits": sorted(
            (model, limit.requests_per_minute, limit.tokens_per_minute) for model, limit in runtime.model_limits.items()),
        "runtime.pricing": sorted(
            (model, price.input_usd_per_million_tokens, price.output_usd_per_million_tokens)
            for model, price in runtime.model_pricing.items()),
        "runtime.input_price": runtime.input_price_per_million,
        "runtime.output_price": runtime.output_price_per_million,
        "lexical.source_grounded": source_grounded_lexical_enabled(),
    }


def verify_child_settings(expected: dict) -> None:
    actual = effective_settings()
    differing = sorted(key for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key))
    if differing:
        raise ChildConfigMismatch("AI_CHILD_CONFIG_MISMATCH: " + ",".join(differing))
