"""Monotonic parent-owned budgets; no lease renewal or production policy defaults."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

Phase = Literal["work", "finalization", "cleanup"]


@dataclass(frozen=True)
class ReviewDeadline:
    started: float
    lease_seconds: float
    finalization_reserve: float
    cleanup_reserve: float
    safety_margin: float
    clock: Callable[[], float]

    @classmethod
    def start(
        cls, lease_seconds, *, finalization_reserve, cleanup_reserve, safety_margin, clock=None
    ):
        values = (lease_seconds, finalization_reserve, cleanup_reserve, safety_margin)
        if any(isinstance(x, bool) or not math.isfinite(x) or x < 0 for x in values):
            raise ValueError("Invalid review deadline budget")
        if lease_seconds <= finalization_reserve + cleanup_reserve + safety_margin:
            raise ValueError("Lease cannot cover reserved budgets")
        timer = clock or (lambda: time.monotonic())
        return cls(timer(), *values, timer)

    def expires_at(self, phase: Phase = "work") -> float:
        end = self.started + self.lease_seconds - self.safety_margin
        if phase == "work":
            return end - self.cleanup_reserve - self.finalization_reserve
        if phase == "finalization":
            return end - self.cleanup_reserve
        if phase == "cleanup":
            return end
        raise ValueError("Unknown review budget phase")

    def remaining(self, phase: Phase = "work", *, cap=None) -> float:
        remaining = self.expires_at(phase) - self.clock()
        if remaining <= 0:
            raise TimeoutError("Review deadline exhausted")
        if cap is not None:
            if isinstance(cap, bool) or not math.isfinite(cap) or cap <= 0:
                raise ValueError("Operation cap must be positive")
            remaining = min(remaining, cap)
        return remaining
