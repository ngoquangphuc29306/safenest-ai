"""Atomic success-only admission over mocked RPCs; fake clock, no provider/window sleeps."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from app.core.config import RateLimitSettings
from app.core.errors import ApiError
from app.core.rate_limit import MemoryRateLimiter
from app.services.contacts import ContactService

ACTOR = UUID("12000000-0000-4000-8000-000000000001")
LISTING = UUID("22000000-0000-4000-8000-000000000001")
ROW = {"listing_id": str(LISTING), "phone": "0900000000"}


def service(*, max_keys=10000):
    clock = [0.0]
    limiter = MemoryRateLimiter(RateLimitSettings(rate_limit_max_keys=max_keys), clock=lambda: clock[0])
    repository = SimpleNamespace(get=Mock(return_value=ROW))
    return ContactService(repository, limiter), repository, clock


def test_exhausted_quota_prevents_every_concurrent_rpc():
    contact, repository, _ = service()
    for _ in range(20):
        contact.get(ACTOR, LISTING)
    barrier = Barrier(32)

    def rejected(_):
        barrier.wait(timeout=10)
        with pytest.raises(ApiError) as caught:
            contact.get(ACTOR, LISTING)
        assert caught.value.status_code == 429 and caught.value.retry_after > 0

    with ThreadPoolExecutor(max_workers=32) as pool:
        list(pool.map(rejected, range(32)))
    assert repository.get.call_count == 20


def test_concurrent_pending_requests_reserve_before_rpc_and_do_not_expire():
    contact, repository, clock = service()
    release, full, rejected_all = Event(), Event(), Event()
    lock = Lock()
    calls, denials = [], []

    def rpc(*_):
        with lock:
            calls.append(True)
            if len(calls) == 20:
                full.set()
        assert release.wait(timeout=15), "Test controller did not release synthetic RPC"
        return ROW

    repository.get.side_effect = rpc

    def attempt(_):
        try:
            contact.get(ACTOR, LISTING)
            return 200
        except ApiError as exc:
            with lock:
                denials.append(exc.status_code)
                if len(denials) == 76:
                    rejected_all.set()
            return exc.status_code

    with ThreadPoolExecutor(max_workers=64) as pool:
        futures = [pool.submit(attempt, i) for i in range(96)]
        try:
            assert full.wait(timeout=10) and rejected_all.wait(timeout=10)
            clock[0] = 7200  # Even a very old pending RPC must keep its reservation.
            with pytest.raises(ApiError) as caught:
                contact.get(ACTOR, LISTING)
            assert caught.value.status_code == 429
            assert len(calls) == 20
        finally:
            release.set()
        results = [f.result(timeout=10) for f in futures]
    assert results.count(200) == 20 and results.count(429) == 76
    assert repository.get.call_count == 20
    assert not contact.limiter._success_reservations
    with pytest.raises(ApiError) as caught:
        contact.get(ACTOR, LISTING)
    assert caught.value.retry_after == 3600  # Window starts at successful completion.


@pytest.mark.parametrize("error", [ApiError(404,"RESOURCE_NOT_ACCESSIBLE","Unavailable"),
                                 RuntimeError("private-provider-error"), asyncio.CancelledError()])
def test_failed_or_cancelled_rpc_refunds_without_consuming_quota(error):
    contact, repository, _ = service()
    repository.get.side_effect = error
    expected = asyncio.CancelledError if isinstance(error, asyncio.CancelledError) else ApiError
    with pytest.raises(expected):
        contact.get(ACTOR, LISTING)
    assert not contact.limiter._success_reservations and not contact.limiter._success_windows
    repository.get.side_effect = None
    for _ in range(20):
        contact.get(ACTOR, LISTING)
    with pytest.raises(ApiError) as caught:
        contact.get(ACTOR, LISTING)
    assert caught.value.status_code == 429 and repository.get.call_count == 21


@pytest.mark.parametrize("row", [{}, {**ROW,"listing_id":"22000000-0000-4000-8000-000000000002"}])
def test_invalid_rpc_response_refunds_reservation(row):
    contact, repository, _ = service()
    repository.get.return_value = row
    with pytest.raises(ApiError):
        contact.get(ACTOR, LISTING)
    assert not contact.limiter._success_reservations and not contact.limiter._success_windows


def test_capacity_is_shared_and_failure_is_closed_before_rpc():
    contact, repository, clock = service(max_keys=1)
    contact.limiter.check_rate("other", "subject", limit=1, seconds=60)
    with pytest.raises(ApiError) as caught:
        contact.get(ACTOR, LISTING)
    assert caught.value.status_code == 503 and repository.get.call_count == 0
    clock[0] = 60
    contact.get(ACTOR, LISTING)
    with pytest.raises(ApiError) as caught:
        contact.limiter.check_rate("other", "new-subject", limit=1, seconds=60)
    assert caught.value.status_code == 503
    contact.limiter.mark_failed()
    with pytest.raises(ApiError) as caught:
        contact.get(ACTOR, LISTING)
    assert caught.value.status_code == 503 and repository.get.call_count == 1


def test_refund_and_commit_are_idempotent_and_expired_success_keys_are_reclaimed():
    contact, _, clock = service(max_keys=1)
    limiter = contact.limiter
    first = limiter.reserve_success("contact", "user", limit=1, seconds=3600)
    first.release()
    second = limiter.reserve_success("contact", "user", limit=1, seconds=3600)
    first.commit()
    first.release()
    with pytest.raises(ApiError):
        limiter.reserve_success("contact", "user", limit=1, seconds=3600)
    second.commit()
    second.commit()
    second.release()
    assert len(limiter._success_windows[("contact","user")].timestamps) == 1
    clock[0] = 3600
    limiter.reserve_success("contact", "other", limit=1, seconds=3600).release()
    assert not limiter._success_windows and not limiter._success_reservations


def test_unexpected_admission_failure_disables_limiter_and_never_calls_rpc(monkeypatch):
    contact, repository, _ = service()
    monkeypatch.setattr(contact.limiter,"_clock",Mock(side_effect=RuntimeError("private-provider-error")))
    with pytest.raises(ApiError) as caught:
        contact.get(ACTOR, LISTING)
    assert caught.value.status_code == 503 and repository.get.call_count == 0
    assert contact.limiter._failed


def test_success_commit_failure_is_closed_and_releases_pending_token(monkeypatch):
    contact, repository, _ = service()
    monkeypatch.setattr(contact.limiter,"_clock",Mock(side_effect=[0.0,RuntimeError("private-provider-error")]))
    with pytest.raises(ApiError) as caught:
        contact.get(ACTOR, LISTING)
    assert caught.value.status_code == 503 and repository.get.call_count == 1
    assert contact.limiter._failed and not contact.limiter._success_reservations


@pytest.mark.asyncio
async def test_cancelled_waiter_does_not_refund_while_rpc_thread_is_still_running():
    contact, repository, _ = service()
    for _ in range(19):
        contact.get(ACTOR, LISTING)
    entered, release, finished = Event(), Event(), Event()

    def slow_rpc(*_):
        entered.set()
        assert release.wait(timeout=10)
        raise ApiError(503,"DEPENDENCY_UNAVAILABLE","Unavailable")

    def running():
        try:
            contact.get(ACTOR, LISTING)
        except ApiError:
            pass
        finally:
            finished.set()

    repository.get.side_effect = slow_rpc
    pending = asyncio.create_task(asyncio.to_thread(running))
    try:
        assert await asyncio.to_thread(entered.wait,5)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        with pytest.raises(ApiError) as caught:
            contact.get(ACTOR, LISTING)
        assert caught.value.status_code == 429 and repository.get.call_count == 20
        assert len(contact.limiter._success_reservations) == 1
    finally:
        release.set()
        assert await asyncio.to_thread(finished.wait,5)
    assert not contact.limiter._success_reservations
    repository.get.side_effect = None
    contact.get(ACTOR, LISTING)  # Failed lookup refunded; this becomes success #20.
