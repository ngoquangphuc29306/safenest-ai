"""Fake-clock admission tests. Auth/storage are mocked; no remote operations or window sleeps."""

import asyncio
import io
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields, replace
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from app.api.v1.endpoints.contracts import get_contract_service
from app.core.config import RateLimitSettings
from app.core.errors import ApiError
from app.core.rate_limit import UPLOAD_SCOPE, MemoryRateLimiter
from app.main import app
from app.schemas.contracts import ContractCreated

OWNER = UUID("10000000-0000-4000-8000-000000000001")
OTHER = UUID("10000000-0000-4000-8000-000000000002")
THIRD = UUID("10000000-0000-4000-8000-000000000003")
BODY = b'--demo\r\nContent-Disposition: form-data; name="file"; filename="sample.jpg"\r\n\r\nx\r\n--demo--\r\n'


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def created():
    return ContractCreated(
        contract_id="40000000-0000-4000-8000-000000000001",
        original_filename="sample.jpg",
        detected_content_type="image/jpeg",
        size_bytes=1,
        deletion_status="active",
        created_at="2026-10-26T00:00:00Z",
    )


def check(limiter, subject="a", *, limit=2, seconds=60, scope="test"):
    limiter.check_rate(scope, subject, limit=limit, seconds=seconds)


def acquire(limiter, subject="a", *, per_user=1, total=2, scope=UPLOAD_SCOPE):
    return limiter.acquire_slot(scope, subject, per_user=per_user, total=total, retry_after=2)


def test_sliding_window_boundary_rounding_and_rejections_do_not_extend_window():
    clock = Clock()
    limiter = MemoryRateLimiter(RateLimitSettings(), clock=clock)
    check(limiter)
    clock.advance(10)
    check(limiter)
    with pytest.raises(ApiError) as caught:
        check(limiter)
    assert caught.value.status_code == 429 and caught.value.retry_after == 50
    clock.advance(49.1)
    with pytest.raises(ApiError) as caught:
        check(limiter)
    assert caught.value.retry_after == 1
    clock.advance(0.9)
    check(limiter)  # Exactly the oldest timestamp + 60; only the oldest request expires.
    with pytest.raises(ApiError) as caught:
        check(limiter)
    assert caught.value.retry_after == 10


def test_subject_and_scope_are_independent():
    limiter = MemoryRateLimiter(RateLimitSettings(), clock=Clock())
    check(limiter, limit=1)
    check(limiter, "b", limit=1)
    check(limiter, scope="future_review", limit=1)
    with pytest.raises(ApiError):
        check(limiter, limit=1)


def test_expiration_is_lazy_capacity_is_bounded_and_live_keys_cannot_be_evicted():
    clock = Clock()
    limiter = MemoryRateLimiter(RateLimitSettings(rate_limit_max_keys=2), clock=clock)
    check(limiter, "a", limit=1)
    check(limiter, "b", limit=1)
    for subject in ("c", "d", "e"):
        with pytest.raises(ApiError) as caught:
            check(limiter, subject, limit=1)
        assert caught.value.status_code == 503
    with pytest.raises(ApiError) as caught:
        check(limiter, "a", limit=1)
    assert caught.value.status_code == 429  # Capacity attempts never reset a live quota.
    clock.advance(60)
    for index in range(20):
        check(limiter, str(index), limit=1)
        clock.advance(60)
    assert len(limiter._windows) <= 2


def test_rate_check_and_append_are_atomic_across_threads():
    limiter = MemoryRateLimiter(RateLimitSettings(), clock=Clock())
    barrier = Barrier(16)

    def attempt(_):
        barrier.wait(timeout=5)
        try:
            check(limiter, limit=5)
            return 200
        except ApiError as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=16) as pool:
        outcomes = list(pool.map(attempt, range(16)))
    assert outcomes.count(200) == 5 and outcomes.count(429) == 11


@pytest.mark.parametrize("same_user,expected", [(True, 1), (False, 2)])
def test_slot_limits_are_atomic_across_threads_and_release_is_idempotent(same_user, expected):
    limiter = MemoryRateLimiter(RateLimitSettings(), clock=Clock())
    barrier = Barrier(12)

    def attempt(index):
        barrier.wait(timeout=5)
        try:
            return acquire(limiter, "one-user" if same_user else str(index))
        except ApiError as exc:
            assert exc.status_code == 429 and exc.retry_after == 2
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        leases = [lease for lease in pool.map(attempt, range(12)) if lease]
    assert len(leases) == expected
    for lease in leases:
        lease.release()
        lease.release()
    first = acquire(limiter, "one-user")
    leases[0].release()  # Old tokens cannot release a later holder's slot.
    with pytest.raises(ApiError):
        acquire(limiter, "one-user")
    first.release()
    assert not limiter._leases and not limiter._active_users and not limiter._active_scopes


def test_window_expiration_never_releases_active_upload_slots():
    clock = Clock()
    limiter = MemoryRateLimiter(RateLimitSettings(rate_limit_max_keys=1), clock=clock)
    check(limiter)
    lease = acquire(limiter)
    clock.advance(600)
    check(limiter, "new-subject")
    with pytest.raises(ApiError):
        acquire(limiter)
    lease.release()
    acquire(limiter).release()


@pytest.mark.parametrize("field", [field.name for field in fields(RateLimitSettings)])
@pytest.mark.parametrize("value", ["0", "-1", "not-an-integer"])
def test_bad_config_stops_startup_without_echoing_values(monkeypatch, field, value):
    monkeypatch.setenv(field.upper(), value)
    with pytest.raises(ValueError) as caught, TestClient(app):
        pass
    assert field.upper() in str(caught.value)
    assert "not-an-integer" not in str(caught.value)


def test_environment_overrides_defaults(monkeypatch):
    monkeypatch.setenv("UPLOAD_USER_REQUESTS", "7")
    monkeypatch.setenv("PREAUTH_IP_WINDOW_SECONDS", "90")
    config = RateLimitSettings.from_env()
    assert config.upload_user_requests == 7 and config.preauth_ip_window_seconds == 90
    assert config.upload_max_inflight_total == 2


@pytest.fixture
async def admission(monkeypatch):
    clock = Clock()
    for field in fields(RateLimitSettings):
        monkeypatch.delenv(field.name.upper(), raising=False)
    users = {"fake-a": OWNER, "fake-a-rotated": OWNER, "fake-b": OTHER, "fake-c": THIRD}
    auth = MagicMock(
        side_effect=lambda token: SimpleNamespace(
            user=SimpleNamespace(role="authenticated", id=users[token])
        )
    )
    sdk = SimpleNamespace(auth=SimpleNamespace(get_user=auth))
    monkeypatch.setattr("app.core.security.get_supabase_client", lambda: sdk)
    monkeypatch.setattr(
        "app.core.security.get_supabase_settings",
        lambda: SimpleNamespace(service_role_key="fake-service-key"),
    )
    service = SimpleNamespace(upload_contract=MagicMock(return_value=created()))
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_contract_service] = lambda: service
    async with app.router.lifespan_context(app):
        limiter = MemoryRateLimiter(RateLimitSettings(), clock=clock)
        app.state.rate_limiter = limiter
        try:
            yield SimpleNamespace(limiter=limiter, clock=clock, auth=auth, service=service)
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)


async def request(
    *,
    token=None,
    body=BODY,
    ip="127.0.0.1",
    extra_headers=(),
    method="POST",
    path="/api/v1/contracts",
    root_path="",
    receive_hook=None,
):
    headers = [(b"content-type", b"multipart/form-data; boundary=demo"), *extra_headers]
    if token is not None:
        headers.append((b"authorization", ("Bearer " + token).encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": root_path,
        "headers": headers,
        "client": (ip, 50000) if ip is not None else None,
        "server": ("localhost", 8000),
    }
    messages = []
    reads = []

    async def receive():
        reads.append(True)
        if receive_hook:
            return await receive_hook()
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    data = b"".join(
        message.get("body", b"") for message in messages if message["type"] == "http.response.body"
    )
    return SimpleNamespace(
        status=start["status"], headers=dict(start["headers"]), json=json.loads(data), reads=reads
    )


def assert_error(response, status, code, retry=None):
    assert response.status == status
    assert set(response.json) == {"error"}
    error = response.json["error"]
    assert set(error) == {"code", "message", "request_id", "details"}
    assert error["code"] == code and error["details"] == {}
    UUID(error["request_id"])
    if retry is not None:
        assert int(response.headers[b"retry-after"]) == retry > 0


async def test_ip_gate_blocks_before_auth_and_body_ignoring_spoofed_headers(admission):
    # Missing credentials never call Supabase, but do consume the IP budget.
    for index in range(60):
        response = await request(extra_headers=[(b"x-forwarded-for", f"192.0.2.{index}".encode())])
        assert_error(response, 401, "AUTHENTICATION_REQUIRED")
        assert response.headers[b"www-authenticate"] == b"Bearer"
        assert not response.reads
    response = await request(token="fake-a")
    assert_error(response, 429, "RATE_LIMIT_EXCEEDED", 60)
    assert not response.reads
    admission.auth.assert_not_called()
    admission.clock.advance(60)
    assert (await request()).status == 401


async def test_verified_uuid_quota_is_shared_across_tokens_and_failures_count(admission):
    for _ in range(5):
        assert_error(await request(token="fake-a", body=b"bad"), 400, "INVALID_MULTIPART")
    denied = await request(token="fake-a-rotated")
    assert_error(denied, 429, "RATE_LIMIT_EXCEEDED", 60)
    assert not denied.reads and admission.auth.call_count == 6
    assert (await request(token="fake-b")).status == 201
    admission.clock.advance(60)
    assert (await request(token="fake-a")).status == 201


async def test_server_root_path_cannot_bypass_pre_auth_gate(admission):
    app.state.rate_limiter = MemoryRateLimiter(
        replace(admission.limiter.settings, preauth_ip_requests=1), clock=admission.clock
    )
    options = {"path": "/backend/api/v1/contracts", "root_path": "/backend"}
    assert (await request(**options)).status == 401
    response = await request(token="fake-a", **options)
    assert_error(response, 429, "RATE_LIMIT_EXCEEDED", 60)
    assert not response.reads
    admission.auth.assert_not_called()


async def test_ip_normalization_and_unrelated_routes(admission):
    app.state.rate_limiter = MemoryRateLimiter(
        replace(admission.limiter.settings, preauth_ip_requests=1), clock=admission.clock
    )
    assert (await request()).status == 401
    assert_error(await request(ip="::ffff:127.0.0.1"), 429, "RATE_LIMIT_EXCEEDED", 60)
    assert (await request(method="GET", path="/health")).status == 200
    assert (await request(method="GET", path="/openapi.json")).status == 200
    # An unrelated unknown route is untouched by upload admission. Review now has its own policy.
    assert (await request(path="/api/v1/future-operation")).status == 404


@pytest.mark.parametrize("ip", [None, "not-an-ip"])
async def test_unknown_ip_fails_closed_without_auth_or_body(admission, ip):
    response = await request(token="fake-a", ip=ip)
    assert_error(response, 503, "DEPENDENCY_UNAVAILABLE")
    assert not response.reads
    admission.auth.assert_not_called()


async def test_full_store_does_not_clear_existing_ip_quota(admission):
    app.state.rate_limiter = MemoryRateLimiter(
        replace(admission.limiter.settings, rate_limit_max_keys=1, preauth_ip_requests=1),
        clock=admission.clock,
    )
    assert (await request()).status == 401
    blocked = await request(ip="192.0.2.2", token="fake-a")
    assert_error(blocked, 503, "DEPENDENCY_UNAVAILABLE")
    assert not blocked.reads
    assert_error(await request(), 429, "RATE_LIMIT_EXCEEDED", 60)
    admission.auth.assert_not_called()


async def test_store_fault_is_safe_and_disables_subsequent_admission(
    admission, monkeypatch, caplog
):
    original = admission.limiter.check_rate
    monkeypatch.setattr(
        admission.limiter,
        "check_rate",
        MagicMock(side_effect=RuntimeError("fake-a secret-response")),
    )
    response = await request(token="fake-a")
    assert_error(response, 503, "DEPENDENCY_UNAVAILABLE")
    assert not response.reads
    admission.auth.assert_not_called()
    assert "secret-response" not in caplog.text and "fake-a" not in caplog.text
    monkeypatch.setattr(admission.limiter, "check_rate", original)
    assert (await request()).status == 503


@pytest.mark.parametrize("failure", ["check_rate", "acquire_slot"])
async def test_postauth_store_fault_prevents_body_and_upload(admission, monkeypatch, failure):
    target = getattr(admission.limiter, failure)

    def fail(*args, **kwargs):
        if failure == "check_rate" and args[0].endswith(":ip"):
            return target(*args, **kwargs)
        raise RuntimeError("hidden-provider-details")

    monkeypatch.setattr(admission.limiter, failure, fail)
    response = await request(token="fake-a")
    assert_error(response, 503, "DEPENDENCY_UNAVAILABLE")
    assert not response.reads and admission.auth.call_count == 1
    admission.service.upload_contract.assert_not_called()


async def test_release_failure_preserves_completed_response_and_blocks_new_work(
    admission, monkeypatch, caplog
):
    monkeypatch.setattr(
        admission.limiter, "release", MagicMock(side_effect=RuntimeError("hidden-provider-details"))
    )
    assert (await request(token="fake-a")).status == 201
    assert (await request(token="fake-b")).status == 503
    assert "hidden-provider-details" not in caplog.text


async def test_http_slot_limits_hold_work_until_completion(admission):
    loop = asyncio.get_running_loop()
    started = {OWNER: asyncio.Event(), OTHER: asyncio.Event()}
    finish = Event()

    def blocking(owner, _):
        loop.call_soon_threadsafe(started[owner].set)
        assert finish.wait(timeout=5)
        return created()

    admission.service.upload_contract.side_effect = blocking
    tasks = [asyncio.create_task(request(token="fake-a"))]
    try:
        await asyncio.wait_for(started[OWNER].wait(), 5)
        denied = await request(token="fake-a")
        assert_error(denied, 429, "RATE_LIMIT_EXCEEDED", 2)
        assert not denied.reads
        tasks.append(asyncio.create_task(request(token="fake-b")))
        await asyncio.wait_for(started[OTHER].wait(), 5)
        denied = await request(token="fake-c")
        assert_error(denied, 429, "RATE_LIMIT_EXCEEDED", 2)
        assert not denied.reads
    finally:
        finish.set()
        # Real, uncached Windows ACL checks make two serialized workspace cleanups
        # exceed 5s. This bounds a test deadlock, not a product/SLA timeout; keep all
        # admission/active-slot assertions above and require actual completion below.
        results = await asyncio.wait_for(asyncio.gather(*tasks), 30)
    assert all(result.status == 201 for result in results)
    assert not admission.limiter._leases


@pytest.mark.parametrize("worker_fails", [False, True])
async def test_native_cancel_keeps_slot_through_real_thread_subprocess_and_async_cleanup(
    admission, monkeypatch, worker_fails
):
    loop = asyncio.get_running_loop()
    started, cleanup_started, cleanup_allowed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    finish = Event()
    released = MagicMock(wraps=admission.limiter.release)
    monkeypatch.setattr(admission.limiter, "release", released)

    class Form(dict):
        async def close(self):
            cleanup_started.set()
            await cleanup_allowed.wait()
            self["file"].file.close()

    form = Form(file=UploadFile(io.BytesIO(b"x"), filename="sample.jpg"))

    async def read_form(_):
        return form

    monkeypatch.setattr("app.api.v1.endpoints.contracts.read_contract_form", read_form)

    def worker(*_):
        # A real local child process waits for input; no files, remote calls or time-window sleep.
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys; print('ready', flush=True); sys.stdin.buffer.read(1)",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            assert process.stdout.readline().strip() == b"ready"
            loop.call_soon_threadsafe(started.set)
            assert finish.wait(timeout=5)
            process.communicate(input=b"x", timeout=5)
            if worker_fails:
                raise RuntimeError("private-worker-error")
            return created()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)

    admission.service.upload_contract.side_effect = worker
    task = asyncio.create_task(request(token="fake-a"))
    try:
        await asyncio.wait_for(started.wait(), 5)
        task.cancel()
        assert_error(await request(token="fake-a"), 429, "RATE_LIMIT_EXCEEDED", 2)
        assert not task.done()
        released.assert_not_called()
        finish.set()
        await asyncio.wait_for(cleanup_started.wait(), 5)
        task.cancel()  # Repeated cancellation must not bypass asynchronous file cleanup.
        assert_error(await request(token="fake-a"), 429, "RATE_LIMIT_EXCEEDED", 2)
        released.assert_not_called()
    finally:
        finish.set()
        cleanup_allowed.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 5)
    released.assert_called_once()
    assert form["file"].file.closed and not admission.limiter._leases
    acquire(admission.limiter, str(OWNER)).release()


async def test_disconnect_during_multipart_closes_spool_and_releases_once(admission, monkeypatch):
    import tempfile

    handles = []
    original = tempfile.SpooledTemporaryFile

    def spool(*args, **kwargs):
        handle = original(*args, **kwargs)
        handles.append(handle)
        return handle

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", spool)
    release = MagicMock(wraps=admission.limiter.release)
    monkeypatch.setattr(admission.limiter, "release", release)
    chunks = iter(
        [
            {"type": "http.request", "body": BODY[:-12], "more_body": True},
            {"type": "http.disconnect"},
        ]
    )

    async def receive():
        return next(chunks)

    response = await request(token="fake-a", receive_hook=receive)
    assert_error(response, 400, "INVALID_MULTIPART")
    assert handles and all(handle.closed for handle in handles)
    release.assert_called_once()
    admission.service.upload_contract.assert_not_called()
    assert not admission.limiter._leases


async def test_anyio_cancel_scope_does_not_release_a_running_thread(admission):
    loop = asyncio.get_running_loop()
    started, completed = asyncio.Event(), asyncio.Event()
    finish = Event()

    def worker(*_):
        loop.call_soon_threadsafe(started.set)
        assert finish.wait(timeout=5)
        return created()

    admission.service.upload_contract.side_effect = worker

    async def run():
        try:
            await request(token="fake-a")
        finally:
            completed.set()

    async with anyio.create_task_group() as group:
        group.start_soon(run)
        await asyncio.wait_for(started.wait(), 5)
        group.cancel_scope.cancel()
        with anyio.CancelScope(shield=True):
            try:
                denied = await request(token="fake-a")
                assert_error(denied, 429, "RATE_LIMIT_EXCEEDED", 2)
                assert not completed.is_set()
            finally:
                finish.set()
            await asyncio.wait_for(completed.wait(), 5)
    assert not admission.limiter._leases


def test_new_lifespan_resets_quota_and_openapi_documents_retry_header(monkeypatch):
    monkeypatch.setenv("PREAUTH_IP_REQUESTS", "1")
    for _ in range(2):
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            first = client.post("/api/v1/contracts")
            assert first.status_code == 401
            assert client.post("/api/v1/contracts").status_code == 429
            operation = client.get("/openapi.json").json()["paths"]["/api/v1/contracts"]["post"]
            assert operation["responses"]["429"]["headers"]["Retry-After"]["schema"]["minimum"] == 1
