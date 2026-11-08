"""Per-report cost limits for Gemini risk selection (Full-Clause Screening, Task 10C).

Scope: only the risk-selection calls. OCR, Query Generator v1 and embeddings keep their own
limits. The numbers are a configurable starting point, always finite.

Transitional guarantee (until the ``count_tokens`` gate of Task 10D): a call starts only when
its worst case still fits (2 requests, the per-request input limit, the output allowance), and
real usage is charged afterwards. Input tokens of a failed call are not reported by the
provider layer yet, so a failure is charged the per-request input limit (never less).

A call whose observed usage is beyond its reservation (or pushes a limit over) is a
*violation*: the observed numbers are kept as they are (never clamped here), the caller must
not release that clause as complete, and ``can_start`` stays false for the rest of the report.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

REQUESTS_PER_CALL = 2  # one count_tokens + one generate_content
ENV_MAX_REQUESTS = "SAFENEST_SCREENING_MAX_REQUESTS"
ENV_MAX_INPUT_TOKENS = "SAFENEST_SCREENING_MAX_INPUT_TOKENS"
ENV_MAX_OUTPUT_TOKENS = "SAFENEST_SCREENING_MAX_OUTPUT_TOKENS"


def is_valid_count(value: object) -> bool:
    """A usage figure from the provider: a real non-negative integer (bool/float/str are not)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _positive_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class ScreeningLimits:
    max_requests: int = 60
    max_input_tokens: int = 60_000
    max_output_tokens: int = 30_720
    output_reserve_per_request: int = 1024

    def __post_init__(self) -> None:
        for name in ("max_requests", "max_input_tokens", "max_output_tokens",
                     "output_reserve_per_request"):
            _positive_int(name, getattr(self, name))

    @classmethod
    def from_environ(cls, environ: Mapping[str, str] | None = None) -> ScreeningLimits:
        env = os.environ if environ is None else environ
        values: dict[str, int] = {}
        for key, field in ((ENV_MAX_REQUESTS, "max_requests"),
                           (ENV_MAX_INPUT_TOKENS, "max_input_tokens"),
                           (ENV_MAX_OUTPUT_TOKENS, "max_output_tokens")):
            if key in env:
                try:
                    values[field] = int(env[key])
                except ValueError:
                    raise ValueError(f"{key} must be a positive integer") from None
        return cls(**values)


class ScreeningBudget:
    """Mutable usage of one report. Sequential use only (screening is sequential in the MVP).

    ``count_tokens`` is the authority on input size: ``admit`` receives the counted tokens of a
    prompt and decides, before anything is generated, whether they still fit. ``can_start`` only
    guards what is known before counting (requests, some input and the output allowance left).
    """

    def __init__(self, limits: ScreeningLimits, *, input_reserve_per_request: int):
        self.limits = limits
        self.input_reserve = _positive_int("input_reserve_per_request", input_reserve_per_request)
        self.requests_used = 0
        self.input_tokens_used = 0
        self.output_tokens_used = 0
        self.violations: list[str] = []
        self.closed = False   # set when admit refuses: nothing more fits

    def _violate(self, *names: str) -> None:
        self.violations.extend(name for name in names if name not in self.violations)

    def can_start(self, requests_cap: int = REQUESTS_PER_CALL) -> bool:
        """True when one more call may begin: ``requests_cap`` requests, some input and the
        output allowance are left, nothing was refused and no call broke its reservation."""
        limits = self.limits
        return (not self.violations and not self.closed and not self.overran()
                and self.requests_used + requests_cap <= limits.max_requests
                and self.input_tokens_used < limits.max_input_tokens
                and self.output_tokens_used + limits.output_reserve_per_request
                <= limits.max_output_tokens)

    def admit(self, counted_input_tokens: int) -> bool:
        """Decide, from the counted tokens, whether the call may generate. A refusal closes the
        budget; an invalid count fails closed."""
        if not is_valid_count(counted_input_tokens):
            self._violate("invalid_usage")
            self.closed = True
            return False
        limits = self.limits
        fits = (self.input_tokens_used + counted_input_tokens <= limits.max_input_tokens
                and self.output_tokens_used + limits.output_reserve_per_request
                <= limits.max_output_tokens)
        if not fits:
            self.closed = True
        return fits

    def charge_success(self, result, requests_cap: int = REQUESTS_PER_CALL) -> bool:
        """Charge observed usage; True when the call broke its reservation or a limit.

        Usage that is not valid, or that cannot belong to a success (fewer than the two requests
        a count and a generate need), fails closed: it can never lower a counter, the call is
        charged as a whole unknown call and the budget stops (``invalid_usage``).
        """
        observed = getattr(result, "observed_input_tokens", None)
        if not (is_valid_count(result.request_count) and result.request_count >= REQUESTS_PER_CALL
                and is_valid_count(result.input_tokens)
                and (observed is None or is_valid_count(observed))
                and (result.output_tokens is None or is_valid_count(result.output_tokens))):
            self._charge_whole_call("invalid_usage")
            return True
        before = len(self.violations)
        charged_input = max(result.input_tokens, observed or 0)
        if result.request_count > requests_cap:
            self._violate("request_count")
        if charged_input > self.input_reserve:
            self._violate("input_tokens")
        if result.output_tokens is not None and result.output_tokens > self.limits.output_reserve_per_request:
            self._violate("output_tokens")
        self.requests_used += result.request_count
        self.input_tokens_used += charged_input
        self.output_tokens_used += (
            result.output_tokens if result.output_tokens is not None
            else self.limits.output_reserve_per_request
        )
        self._check_limits()
        return len(self.violations) > before

    def charge_failure(self, request_count: int | None, *, counted_input_tokens: int | None = None,
                       generated: bool | None = None, preflight: bool = False,
                       requests_cap: int = REQUESTS_PER_CALL) -> None:
        """Charge a failed call by what it did.

        ``generated`` says whether ``generate_content`` was started: input is then charged at the
        counted tokens (the input limit when they are unknown) and the output allowance is spent;
        a call that stopped at count or admit costs only its requests. ``None`` (unknown, also
        for ``request_count=None``) is charged as a whole call. ``preflight`` is a failure before
        any request, which is the only case where zero requests is consistent.
        """
        if (request_count is not None and not is_valid_count(request_count)) or (
                counted_input_tokens is not None and not is_valid_count(counted_input_tokens)):
            self._charge_whole_call("invalid_usage")
            return
        if request_count == 0 and preflight and counted_input_tokens is None:
            return
        if request_count == 0 or (counted_input_tokens is not None and not request_count):
            self._charge_whole_call("inconsistent_usage")
            return
        made = REQUESTS_PER_CALL if request_count is None else request_count
        if made > requests_cap:
            self._violate("request_count")
        self.requests_used += made
        if generated is None:      # no branch information: charge the worst case of what ran
            if made >= 1:
                self.input_tokens_used += self.input_reserve
            if made >= REQUESTS_PER_CALL:
                self.output_tokens_used += self.limits.output_reserve_per_request
        elif generated:
            charged = self.input_reserve if counted_input_tokens is None else counted_input_tokens
            if charged > self.input_reserve:
                self._violate("input_tokens")
            self.input_tokens_used += charged
            self.output_tokens_used += self.limits.output_reserve_per_request
        self._check_limits()

    def _charge_whole_call(self, violation: str) -> None:
        self._violate(violation)
        self.requests_used += REQUESTS_PER_CALL
        self.input_tokens_used += self.input_reserve
        self.output_tokens_used += self.limits.output_reserve_per_request
        self._check_limits()

    def _check_limits(self) -> None:
        limits = self.limits
        if self.requests_used > limits.max_requests:
            self._violate("requests_limit")
        if self.input_tokens_used > limits.max_input_tokens:
            self._violate("input_limit")
        if self.output_tokens_used > limits.max_output_tokens:
            self._violate("output_limit")

    def overran(self) -> bool:
        limits = self.limits
        return (self.requests_used > limits.max_requests
                or self.input_tokens_used > limits.max_input_tokens
                or self.output_tokens_used > limits.max_output_tokens)
