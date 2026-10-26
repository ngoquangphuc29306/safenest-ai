"""Upload API + real SDK/parsers with fake HTTP. No remote services or real credentials."""

import io
import json
import subprocess
from datetime import datetime
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter
from supabase import ClientOptions, create_client

from app.core.config import get_supabase_settings
from app.main import app

OWNER = "10000000-0000-4000-8000-000000000001"
TOKEN = "fake-user-access-token"
AUTH = {"Authorization": "Bearer " + TOKEN}


def file_bytes(kind="png", *, encrypted=False):
    target = io.BytesIO()
    if kind == "pdf":
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        if encrypted:
            writer.encrypt("fake-document-password")
        writer.write(target)
    else:
        Image.new("RGB", (2, 2), "white").save(target, format=kind.upper())
    return target.getvalue()


class FakeBackend:
    def __init__(self):
        self.requests = []
        self.rows = {}
        self.objects = set()
        self.fail = set()
        self.public = False
        self.auth_role = "authenticated"
        self.ambiguous_finalize = False
        self.storage_conflict = False

    def handle(self, request):
        self.requests.append(request)
        path = request.url.path
        method = request.method
        stage = ""
        if path == "/auth/v1/user":
            stage = "auth"
            if request.headers["authorization"] != "Bearer " + TOKEN:
                return httpx.Response(401, json={"msg": "raw-secret", "code": "bad_jwt"})
        else:
            # get_user(jwt) must not replace the singleton's service credential/session.
            assert request.headers["authorization"] == "Bearer fake-service-key"
        if path == "/storage/v1/bucket/contracts":
            stage = "bucket"
        if path.startswith("/storage/v1/object/contracts"):
            stage = "storage" if method == "POST" else "remove"
        if path == "/rest/v1/contracts":
            body = json.loads(request.content) if request.content else {}
            if method == "POST":
                stage = "reserve"
            elif method == "PATCH":
                stage = "finalize" if body["upload_status"] == "ready" else "cleanup_marker"
            elif method == "DELETE":
                stage = "discard"
        if stage in self.fail:
            if stage == "finalize" and self.ambiguous_finalize:
                contract_id = request.url.params["id"].removeprefix("eq.")
                self.rows[contract_id]["upload_status"] = "ready"
            raise httpx.ReadTimeout(
                "raw-secret https://private.invalid?key=raw-secret", request=request
            )
        if stage == "storage" and self.storage_conflict:
            self.objects.add(path.removeprefix("/storage/v1/object/contracts/"))
            return httpx.Response(
                409, json={"statusCode": "409", "error": "Duplicate", "message": "raw-secret"}
            )
        if stage == "auth":
            return httpx.Response(
                200,
                json={
                    "id": OWNER,
                    "aud": "authenticated",
                    "role": self.auth_role,
                    "app_metadata": {},
                    "user_metadata": {},
                    "created_at": "2026-10-26T00:00:00Z",
                },
            )
        if stage == "bucket":
            return httpx.Response(
                200,
                json={
                    "id": "contracts",
                    "name": "contracts",
                    "owner": "",
                    "public": self.public,
                    "created_at": "2026-10-26T00:00:00Z",
                    "updated_at": "2026-10-26T00:00:00Z",
                    "file_size_limit": None,
                    "allowed_mime_types": None,
                },
            )
        if stage == "storage":
            object_path = path.removeprefix("/storage/v1/object/contracts/")
            self.objects.add(object_path)
            assert request.headers["x-upsert"] == "false"
            return httpx.Response(200, json={"Key": "contracts/" + object_path})
        if stage == "remove":
            prefixes = json.loads(request.content)["prefixes"]
            assert len(prefixes) == 1
            self.objects.difference_update(prefixes)
            return httpx.Response(200, json=[])
        if stage == "reserve":
            assert body["owner_id"] == OWNER
            self.rows[body["id"]] = {
                **body,
                "upload_status": "pending",
                "deletion_status": "active",
                "created_at": "2026-10-26T00:00:00Z",
            }
            return httpx.Response(201, json=[self.rows[body["id"]]])
        if stage in {"finalize", "cleanup_marker", "discard"}:
            params = request.url.params
            contract_id = params["id"].removeprefix("eq.")
            assert params["owner_id"] == "eq." + OWNER
            if stage == "discard":
                assert self.rows[contract_id]["upload_status"] == "cleanup_required"
                del self.rows[contract_id]
                return httpx.Response(200, json=[])
            if stage == "finalize":
                assert params["upload_status"] == "eq.pending"
            self.rows[contract_id].update(body)
            return httpx.Response(200, json=[self.rows[contract_id]])
        raise AssertionError("Unexpected backend request")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    monkeypatch.setenv("SUPABASE_PRIVATE_BUCKET", "contracts")
    get_supabase_settings.cache_clear()
    backend = FakeBackend()
    with httpx.Client(transport=httpx.MockTransport(backend.handle)) as http:
        sdk = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http,
                auto_refresh_token=False,
                persist_session=False,
            ),
        )
        for module in (
            "app.core.security",
            "app.repositories.contracts",
            "app.integrations.supabase.contract_storage",
        ):
            monkeypatch.setattr(module + ".get_supabase_client", lambda: sdk)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            yield client, backend
    get_supabase_settings.cache_clear()


def upload(client, content=None, name="rental.png", content_type="image/png", headers=None):
    return client.post(
        "/api/v1/contracts",
        headers=AUTH if headers is None else headers,
        files={"file": (name, file_bytes() if content is None else content, content_type)},
    )


@pytest.mark.parametrize(
    "kind,mime,extension",
    [
        ("png", "image/png", "png"),
        ("jpeg", "image/jpeg", "jpg"),
        ("pdf", "application/pdf", "pdf"),
    ],
)
def test_valid_upload_uses_verified_owner_and_private_generated_path(api, kind, mime, extension):
    client, backend = api
    data = file_bytes(kind)
    response = upload(client, data, name="../../rental.bin", content_type="text/plain")
    assert response.status_code == 201
    result = response.json()
    contract_id = str(UUID(result["contract_id"]))
    assert result == {
        "contract_id": contract_id,
        "original_filename": "rental.bin",
        "detected_content_type": mime,
        "size_bytes": len(data),
        "deletion_status": "active",
        "created_at": "2026-10-26T00:00:00Z",
    }
    datetime.fromisoformat(result["created_at"])
    path = f"{OWNER}/{contract_id}/source.{extension}"
    assert backend.objects == {path}
    assert backend.rows[contract_id]["owner_id"] == OWNER
    assert backend.rows[contract_id]["upload_status"] == "ready"
    assert not any(
        key in response.text
        for key in (OWNER, "storage_path", "raw-secret", "http", "upload_status")
    )
    assert backend.requests[0].url.path == "/auth/v1/user"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic fake"},
        {"Authorization": "Bearer bad-user-token"},
        {"Authorization": "Bearer fake-service-key"},
        {"Authorization": "Bearer sb_secret_fake-key"},
    ],
)
def test_missing_or_invalid_authentication(api, headers):
    client, backend = api
    response = upload(client, headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert not backend.rows and not backend.objects
    assert all(r.url.path == "/auth/v1/user" for r in backend.requests)


def test_verified_service_role_is_not_a_user_login(api):
    client, backend = api
    backend.auth_role = "service_role"
    assert upload(client).status_code == 401
    assert not backend.rows


def test_auth_outage_is_not_unauthorized(api):
    client, backend = api
    backend.fail.add("auth")
    response = upload(client)
    assert response.status_code == 503
    assert "raw-secret" not in response.text
    assert not backend.rows


def test_empty_file(api):
    client, backend = api
    response = upload(client, b"")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "EMPTY_FILE"
    assert not backend.rows and not backend.objects


def test_exact_file_limit_is_accepted(api, monkeypatch):
    client, _ = api
    data = file_bytes()
    monkeypatch.setattr("app.integrations.contract_multipart.MAX_FILE_BYTES", len(data))
    assert upload(client, data).status_code == 201


@pytest.mark.parametrize(
    "content_type",
    [
        "multipart/form-data",
        "multipart/form-data; boundary=",
        "multipart/form-data; boundary=" + "a" * 201,
    ],
)
def test_bad_boundary_is_safe_400(api, content_type):
    client, backend = api
    response = client.post(
        "/api/v1/contracts", headers={**AUTH, "content-type": content_type}, content=b"bad"
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_MULTIPART"
    assert not backend.rows


@pytest.mark.parametrize(
    "content",
    [
        b"plain text",
        b"%PDF-1.7\ninvalid",
        b"\x89PNG\r\n\x1a\ninvalid",
        b"\xff\xd8\xffinvalid",
        b"PK\x03\x04not-a-pdf",
    ],
)
def test_spoofed_or_corrupt_file_rejected_by_content(api, content):
    client, backend = api
    response = upload(client, content, name="contract.pdf", content_type="application/pdf")
    assert response.status_code == 415
    assert not backend.rows and not backend.objects


def test_encrypted_pdf_rejected(api):
    client, backend = api
    assert upload(client, file_bytes("pdf", encrypted=True)).status_code == 415
    assert not backend.rows


@pytest.mark.parametrize("pages", [0, 501])
def test_pdf_page_guards(api, pages):
    client, backend = api
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=10, height=10)
    target = io.BytesIO()
    writer.write(target)
    assert upload(client, target.getvalue(), name="pages.pdf").status_code == 415
    assert not backend.rows


def test_actual_file_size_limit_and_temp_cleanup(api, monkeypatch):
    import tempfile

    client, backend = api
    handles = []
    original = tempfile.SpooledTemporaryFile

    def make_spool(*args, **kwargs):
        handle = original(*args, **kwargs)
        handles.append(handle)
        return handle

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", make_spool)
    monkeypatch.setattr("app.integrations.contract_multipart.MAX_FILE_BYTES", 100)
    response = upload(client, b"x" * 101)
    assert response.status_code == 413
    assert handles and all(handle.closed for handle in handles)
    assert not backend.rows


@pytest.mark.parametrize("declared_length", [None, "1"])
def test_stream_cap_enforced_without_trusting_content_length(api, monkeypatch, declared_length):
    client, backend = api
    monkeypatch.setattr("app.integrations.contract_multipart.MAX_REQUEST_BYTES", 100)
    headers = {**AUTH, "content-type": "multipart/form-data; boundary=demo"}
    if declared_length is not None:
        headers["content-length"] = declared_length
    response = client.post(
        "/api/v1/contracts", headers=headers, content=iter([b"x" * 60, b"y" * 60])
    )
    assert response.status_code == 413
    assert not backend.rows


def test_declared_too_large_request_not_parsed(api):
    client, backend = api
    response = client.post(
        "/api/v1/contracts",
        headers={
            **AUTH,
            "content-type": "multipart/form-data; boundary=demo",
            "content-length": "21037057",
        },
        content=b"",
    )
    assert response.status_code == 413
    assert not backend.rows


@pytest.mark.parametrize("case", ["owner", "second_file", "wrong_field", "json", "incomplete"])
def test_only_one_file_field_no_owner_from_request(api, case):
    client, backend = api
    if case == "owner":
        response = client.post(
            "/api/v1/contracts",
            headers=AUTH,
            data={"owner_id": "other-user"},
            files={"file": ("a.png", file_bytes())},
        )
    elif case == "second_file":
        response = client.post(
            "/api/v1/contracts",
            headers=AUTH,
            files=[("file", ("a.png", file_bytes())), ("file", ("b.png", file_bytes()))],
        )
    elif case == "wrong_field":
        response = client.post(
            "/api/v1/contracts", headers=AUTH, files={"document": ("a.png", file_bytes())}
        )
    elif case == "json":
        response = client.post(
            "/api/v1/contracts", headers=AUTH, json={"file": "not-a-file", "owner_id": OWNER}
        )
    else:
        response = client.post(
            "/api/v1/contracts",
            headers={**AUTH, "content-type": "multipart/form-data; boundary=demo"},
            content=b'--demo\r\nContent-Disposition: form-data; name="file"; filename="x"\r\n\r\ntruncated',
        )
    assert response.status_code in {400, 415, 422}
    assert not backend.rows and not backend.objects


@pytest.mark.parametrize("stage", ["bucket", "reserve", "storage", "finalize"])
def test_external_failures_never_report_partial_success(api, stage, caplog):
    client, backend = api
    backend.fail.add(stage)
    response = upload(client)
    assert response.status_code == 503
    assert "raw-secret" not in response.text and "private.invalid" not in response.text
    assert "raw-secret" not in caplog.text and "private.invalid" not in caplog.text
    assert not backend.objects and not backend.rows


def test_public_bucket_fails_before_creating_metadata(api):
    client, backend = api
    backend.public = True
    assert upload(client).status_code == 500
    assert not backend.objects and not backend.rows


@pytest.mark.parametrize("failure", ["remove", "cleanup_marker", "discard"])
def test_failed_compensation_keeps_durable_record(api, failure, caplog):
    client, backend = api
    backend.fail.update({"finalize", failure})
    response = upload(client)
    assert response.status_code == 503
    assert len(backend.rows) == 1
    row = next(iter(backend.rows.values()))
    assert row["upload_status"] == (
        "pending" if failure == "cleanup_marker" else "cleanup_required"
    )
    assert bool(backend.objects) == (failure != "discard")
    assert "contract_upload_" in caplog.text
    assert "raw-secret" not in caplog.text and OWNER not in response.text


def test_ambiguous_finalization_is_blocked_before_object_deletion(api):
    client, backend = api
    backend.fail.add("finalize")
    backend.ambiguous_finalize = True
    assert upload(client).status_code == 503
    assert not backend.rows and not backend.objects


def test_existing_storage_object_is_not_deleted_on_conflict(api):
    client, backend = api
    backend.storage_conflict = True
    response = upload(client)
    assert response.status_code == 500
    assert backend.objects
    assert next(iter(backend.rows.values()))["upload_status"] == "cleanup_required"
    assert not any(r.method == "DELETE" and "/storage/" in r.url.path for r in backend.requests)


def test_unavailable_db_after_ambiguous_commit_does_not_delete_live_object(api):
    client, backend = api
    backend.fail.update({"finalize", "cleanup_marker"})
    backend.ambiguous_finalize = True
    assert upload(client).status_code == 503
    assert len(backend.objects) == 1
    assert next(iter(backend.rows.values()))["upload_status"] == "ready"
    # Requires operational reconciliation, not a false success or destructive guess.


def test_validator_timeout_safe_and_before_storage(api, monkeypatch):
    client, backend = api

    def timeout(_):
        raise subprocess.TimeoutExpired("private-command", 10)

    monkeypatch.setattr("app.services.contracts.validate_file", timeout)
    assert upload(client).status_code == 415
    assert not backend.rows


def test_image_pixel_guard_local(tmp_path, monkeypatch):
    from app.integrations import contract_files

    path = tmp_path / "image.png"
    path.write_bytes(file_bytes())
    monkeypatch.setattr(contract_files, "MAX_IMAGE_PIXELS", 1)
    with pytest.raises(ValueError):
        contract_files.inspect_file(path)


def test_copy_is_bounded_even_for_non_http_callers(tmp_path, monkeypatch):
    from starlette.datastructures import UploadFile

    from app.services.contracts import ContractService

    class BoundedReader(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 64 * 1024
            return super().read(size)

    monkeypatch.setattr("app.services.contracts.MAX_FILE_BYTES", 10)
    source = UploadFile(BoundedReader(b"x" * 11), filename="too-big.png")
    from app.core.errors import ApiError

    with pytest.raises(ApiError) as caught:
        ContractService(None, None).upload_contract(UUID(OWNER), source)
    assert caught.value.status_code == 413


def test_upload_openapi_has_bearer_and_file_and_health_survives(api):
    client, _ = api
    operation = client.get("/openapi.json").json()["paths"]["/api/v1/contracts"]["post"]
    assert "multipart/form-data" in operation["requestBody"]["content"]
    assert operation["security"] == [{"HTTPBearer": []}]
    assert client.get("/health").json() == {"status": "ok"}
