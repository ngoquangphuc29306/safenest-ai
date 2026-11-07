"""Opt-in file scopes; policy values must be explicitly selected, never copied from upload."""

import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PrivateFileSettings:
    enabled: bool = False
    bucket: str = ""
    ip_requests: int | None = None
    ip_window_seconds: int | None = None
    user_requests: int | None = None
    user_window_seconds: int | None = None
    per_user_slots: int = 1
    total_slots: int = 2
    busy_retry_seconds: int = 2

    def __post_init__(self):
        if self.enabled and (
            not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,62}", self.bucket) or self.bucket == "contracts"
        ):
            raise ValueError("A separate private file bucket must be configured")
        for name in ("ip_requests", "ip_window_seconds", "user_requests", "user_window_seconds"):
            value = getattr(self, name)
            if (self.enabled and value is None) or (
                value is not None and (type(value) is not int or value <= 0)
            ):
                raise ValueError(f"{name} requires an explicit positive value")
        for name in ("per_user_slots", "total_slots", "busy_retry_seconds"):
            if type(getattr(self, name)) is not int or getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")

    @classmethod
    def from_env(cls, prefix: str):
        raw = os.getenv(f"MVP_{prefix}_API_ENABLED", "false").lower()
        if raw not in {"true", "false"}:
            raise ValueError(f"MVP_{prefix}_API_ENABLED must be true or false")
        values = {"enabled": raw == "true", "bucket": os.getenv(f"{prefix}_PRIVATE_BUCKET", "")}
        for name in (
            "ip_requests",
            "ip_window_seconds",
            "user_requests",
            "user_window_seconds",
            "per_user_slots",
            "total_slots",
            "busy_retry_seconds",
        ):
            value = os.getenv(prefix + "_" + name.upper())
            if value is not None:
                try:
                    values[name] = int(value)
                except ValueError:
                    raise ValueError(f"{prefix}_{name.upper()} must be an integer") from None
        return cls(**values)
