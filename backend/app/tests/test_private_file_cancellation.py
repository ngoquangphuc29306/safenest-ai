import asyncio
from threading import Event
from types import SimpleNamespace

import pytest

from app.api.private_files import complete_private_upload, file_admission
from app.core.config import RateLimitSettings
from app.core.private_file_config import PrivateFileSettings
from app.core.rate_limit import MemoryRateLimiter
from app.tests.test_listing_media import LISTING


@pytest.mark.asyncio
async def test_cancel_keeps_slot_until_thread_and_form_cleanup_finish(monkeypatch):
    entered = Event()
    finish = Event()
    closed = []

    class Form(dict):
        async def close(self):
            closed.append(True)

    async def read_form(request):
        return Form(file=object())

    monkeypatch.setattr("app.api.private_files.read_contract_form", read_form)
    settings = PrivateFileSettings(
        enabled=True,
        bucket="demo-proofs",
        ip_requests=100,
        ip_window_seconds=60,
        user_requests=100,
        user_window_seconds=60,
    )
    limiter = MemoryRateLimiter(RateLimitSettings())
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(verification_settings=settings, rate_limiter=limiter)
        )
    )

    def upload(file):
        entered.set()
        assert finish.wait(timeout=10)
        return "stored"

    async def route():
        async with file_admission(request, LISTING, "verification"):
            await complete_private_upload(request, upload)

    task = asyncio.create_task(route())
    try:
        assert await asyncio.to_thread(entered.wait, 10)
        task.cancel()
        # Yield cancellation processing without sleeping for a quota window.
        await asyncio.sleep(0)
        assert not task.done() and len(limiter._leases) == 1 and not closed
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not limiter._leases and closed == [True]
    finally:
        finish.set()
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
