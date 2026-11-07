"""Opt-in prototype; no implicit upload policy, corpus or real AI provider selection."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewSettings:
    enabled: bool = False
    corpus_version: str = ""
    ip_requests: int | None = None
    ip_window_seconds: int | None = None
    user_requests: int | None = None
    user_window_seconds: int | None = None
    max_attempts: int = 3
    lease_seconds: int = 180
    ai_timeout_seconds: int = 60
    schema_version: str = "1.0"  # report schema stamped on NEW reviews; 1.1 needs migration 0019 and a compatible worker

    def __post_init__(self):
        for name in ("max_attempts", "lease_seconds", "ai_timeout_seconds"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"REVIEW_{name.upper()} must be positive")
        if self.max_attempts > 10 or self.lease_seconds > 3600:
            raise ValueError("Worker settings exceed supported database bounds")
        if self.schema_version not in ("1.0", "1.1"):
            raise ValueError("REVIEW_SCHEMA_VERSION must be 1.0 or 1.1")
        if self.lease_seconds < 2 * self.ai_timeout_seconds + 60:
            raise ValueError("Lease must cover two candidate attempts and I/O cleanup")
        for name in ("ip_requests", "ip_window_seconds", "user_requests", "user_window_seconds"):
            value = getattr(self, name)
            if (self.enabled and value is None) or (
                value is not None and (type(value) is not int or value <= 0)
            ):
                raise ValueError(f"REVIEW_{name.upper()} requires an explicit positive value")
        if self.enabled and (not self.corpus_version.strip() or len(self.corpus_version) > 50):
            raise ValueError("REVIEW_CORPUS_VERSION is required when review API is enabled")

    @classmethod
    def from_env(cls):
        raw_enabled = os.getenv("MVP_REVIEW_API_ENABLED", "false").lower()
        if raw_enabled not in {"true", "false"}:
            raise ValueError("MVP_REVIEW_API_ENABLED must be true or false")
        values = {
            "enabled": raw_enabled == "true",
            "corpus_version": os.getenv("REVIEW_CORPUS_VERSION", ""),
            "schema_version": os.getenv("REVIEW_SCHEMA_VERSION", "1.0"),
        }
        for name in (
            "ip_requests",
            "ip_window_seconds",
            "user_requests",
            "user_window_seconds",
            "max_attempts",
            "lease_seconds",
            "ai_timeout_seconds",
        ):
            raw = os.getenv("REVIEW_" + name.upper())
            if raw is not None:
                try:
                    values[name] = int(raw)
                except ValueError:
                    raise ValueError(f"REVIEW_{name.upper()} must be an integer") from None
        return cls(**values)
