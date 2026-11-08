"""Bounded, thread-safe sliding windows and independent in-flight leases for one process."""

from __future__ import annotations

import logging
import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from fastapi import Request

from app.core.config import RateLimitSettings
from app.core.errors import ApiError

logger = logging.getLogger(__name__)
UPLOAD_SCOPE = "contract_upload"


def limiter_unavailable() -> ApiError:
    return ApiError(503, "DEPENDENCY_UNAVAILABLE", "Request admission is temporarily unavailable.")


def limit_exceeded(retry_after: int) -> ApiError:
    return ApiError(
        429, "RATE_LIMIT_EXCEEDED", "Too many requests. Try again later.", retry_after=retry_after
    )


@dataclass
class _Window:
    seconds: int
    timestamps: deque[float]


@dataclass
class _SuccessWindow:
    seconds: int
    timestamps: deque[float]
    pending: set[UUID]


@dataclass(frozen=True)
class SuccessReservation:
    limiter: MemoryRateLimiter
    token: UUID

    def commit(self) -> None:
        self.limiter.finish_success(self.token, successful=True)

    def release(self) -> None:
        self.limiter.finish_success(self.token, successful=False)


@dataclass(frozen=True)
class UploadLease:
    limiter: MemoryRateLimiter
    token: UUID

    def release(self) -> None:
        self.limiter.release(self.token)


class MemoryRateLimiter:
    """Quota keys expire on access/allocation; live windows are never evicted for capacity."""

    def __init__(self, settings: RateLimitSettings, *, clock: Callable[[], float] = monotonic):
        self.settings = settings
        self._clock = clock
        self._lock = Lock()
        self._windows: dict[tuple[str, str], _Window] = {}
        self._success_windows: dict[tuple[str, str], _SuccessWindow] = {}
        self._success_reservations: dict[UUID, tuple[str, str]] = {}
        self._leases: dict[UUID, tuple[str, str]] = {}
        self._active_users: dict[tuple[str, str], int] = {}
        self._active_scopes: dict[str, int] = {}
        self._failed = False

    def mark_failed(self) -> None:
        with self._lock:
            self._failed = True

    def _ensure_available(self) -> None:
        if self._failed:
            raise limiter_unavailable()

    def _prune_windows(self, now: float) -> None:
        for key, window in list(self._windows.items()):
            if window.timestamps[-1] + window.seconds <= now:
                del self._windows[key]
        for key, window in list(self._success_windows.items()):
            while window.timestamps and window.timestamps[0] <= now - window.seconds:
                window.timestamps.popleft()
            # An in-flight RPC retains its reservation even across a window boundary.
            if not window.pending and not window.timestamps:
                del self._success_windows[key]

    def _ensure_key_capacity(self) -> None:
        if len(self._windows) + len(self._success_windows) >= self.settings.rate_limit_max_keys:
            logger.warning("rate_limit_key_capacity_reached")
            raise limiter_unavailable()

    def check_rate(self, scope: str, subject: str, *, limit: int, seconds: int) -> None:
        with self._lock:
            self._ensure_available()
            now = self._clock()
            key = (scope, subject)
            window = self._windows.get(key)
            if window is None:
                # Expiration is based on the last admitted request, never the latest rejection.
                self._prune_windows(now)
                self._ensure_key_capacity()
                window = _Window(seconds, deque())
                self._windows[key] = window
            if window.seconds != seconds:
                # Policies cannot be changed in a live process by mutating a scope's window.
                raise ValueError("Inconsistent rate-limit scope")
            while window.timestamps and window.timestamps[0] <= now - seconds:
                window.timestamps.popleft()
            if len(window.timestamps) >= limit:
                raise limit_exceeded(max(1, math.ceil(window.timestamps[0] + seconds - now)))
            window.timestamps.append(now)

    def reserve_success(
        self, scope: str, subject: str, *, limit: int, seconds: int
    ) -> SuccessReservation:
        """Atomically admit before a sensitive RPC; count only validated successes.

        Pending reservations consume capacity, not successful-request timestamps.
        They are released by the running operation, never by a TTL or cancellation
        of a different waiter. Counters/reservations are local to this process.
        """
        with self._lock:
            self._ensure_available()
            now = self._clock()
            self._prune_windows(now)
            key = (scope, subject)
            window = self._success_windows.get(key)
            if window is None:
                self._ensure_key_capacity()
                window = _SuccessWindow(seconds, deque(), set())
                self._success_windows[key] = window
            if window.seconds != seconds:
                raise ValueError("Inconsistent successful-request scope")
            if len(window.timestamps) + len(window.pending) >= limit:
                retry = math.ceil(window.timestamps[0] + seconds - now) if window.timestamps else 1
                raise limit_exceeded(max(1, retry))
            token = uuid4()
            window.pending.add(token)
            self._success_reservations[token] = key
            return SuccessReservation(self, token)

    def finish_success(self, token: UUID, *, successful: bool) -> None:
        with self._lock:
            key = self._success_reservations.get(token)
            if key is None:
                return  # Duplicate/old finalizers must not affect a later request.
            window = self._success_windows[key]
            if successful:
                self._ensure_available()
                now = self._clock()
            del self._success_reservations[token]
            window.pending.remove(token)
            if successful:
                window.timestamps.append(now)
            elif not window.pending and not window.timestamps:
                del self._success_windows[key]

    def acquire_slot(
        self, scope: str, subject: str, *, per_user: int, total: int, retry_after: int
    ) -> UploadLease:
        with self._lock:
            self._ensure_available()
            key = (scope, subject)
            if (
                self._active_users.get(key, 0) >= per_user
                or self._active_scopes.get(scope, 0) >= total
            ):
                raise limit_exceeded(retry_after)
            token = uuid4()
            self._leases[token] = key
            self._active_users[key] = self._active_users.get(key, 0) + 1
            self._active_scopes[scope] = self._active_scopes.get(scope, 0) + 1
            return UploadLease(self, token)

    def release(self, token: UUID) -> None:
        # No health check: existing work must be able to release even if admission is disabled.
        with self._lock:
            key = self._leases.pop(token, None)
            if key is None:
                return  # Duplicate finalization must never free somebody else's slot.
            scope, _ = key
            self._active_users[key] -= 1
            if not self._active_users[key]:
                del self._active_users[key]
            self._active_scopes[scope] -= 1
            if not self._active_scopes[scope]:
                del self._active_scopes[scope]


def get_rate_limiter(request: Request) -> MemoryRateLimiter:
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        raise limiter_unavailable()
    return limiter
