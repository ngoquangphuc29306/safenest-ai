"""HTTP + pinned SDK over fake transport and fake Storage. SQL proof is separate."""

import io
import json
import logging
from copy import deepcopy
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from supabase import ClientOptions, create_client

from app.api.v1.endpoints.verifications import get_verification_service
from app.core.config import get_supabase_settings
from app.core.private_file_config import PrivateFileSettings
from app.main import app
from app.repositories.verifications import VerificationRepository
from app.services.verifications import VerificationService
from app.tests.test_accounts_listings import AUTH, NOW, OWNER, FakeBackend

ROOT = "/api/v1/landlord/verification-cases"
ADMIN_AUTH = {"Authorization": "Bearer demo-admin"}


class ProofBackend(FakeBackend):
    def __init__(self):
        super().__init__()
        self.cases = {}
        self.files = {}
        self.transitions = []
        self.fail_ready = False

    def handle(self, request):
        name = request.url.path.rsplit("/", 1)[-1]
        if name not in {
            "verification_case_command",
            "list_verification_cases",
            "prepare_verification_document",
            "transition_verification_document",
            "get_verification_document",
        }:
            return super().handle(request)
        self.requests.append(request)
        assert request.headers["authorization"] == "Bearer fake-service-key"
        if self.error:
            return self.fail(self.error)
        p = json.loads(request.content)
        c = self.cases.get(p.get("p_case_id"))
        if name == "list_verification_cases":
            return httpx.Response(200, json=list(self.cases.values()))
        if name == "verification_case_command" and p["p_action"] == "create":
            c = {
                "id": str(uuid4()),
                "type": p["p_type"],
                "status": "draft",
                "submission_count": 0,
                "reviewed_at": None,
                "decision_reason": None,
                "created_at": NOW,
                "updated_at": NOW,
                "documents": [],
            }
            if p["p_type"] == "rental":
                c["listing_id"] = p["p_listing_id"]
            self.cases[c["id"]] = c
        if c is None or (
            p["p_actor_id"] != OWNER
            and p.get("p_action") not in {"decision", "reopen", "admin_get"}
            and not p.get("p_admin")
        ):
            return self.fail("P0002")
        if name == "verification_case_command":
            if p["p_action"] == "submit":
                c.update(status="pending", submission_count=c["submission_count"] + 1)
            return httpx.Response(200, json=c)
        if name == "prepare_verification_document":
            ext = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[
                p["p_content_type"]
            ]
            row = {
                "file_id": p["p_file_id"],
                "owner_id": p["p_actor_id"],
                "resource_id": c["id"],
                "original_filename": p["p_original_filename"],
                "detected_content_type": p["p_content_type"],
                "size_bytes": p["p_size_bytes"],
                "upload_status": "pending",
                "created_at": NOW,
                "storage_path": f"{p['p_actor_id']}/{c['id']}/{p['p_file_id']}/source.{ext}",
            }
            self.files[row["file_id"]] = row
            return httpx.Response(200, json=row)
        row = self.files.get(p["p_file_id"])
        if row is None:
            return self.fail("P0002")
        if name == "transition_verification_document":
            status = p["p_status"]
            self.transitions.append(status)
            if status == "ready" and self.fail_ready:
                return self.fail("PGRST000")
            if status == "discard":
                del self.files[row["file_id"]]
                return httpx.Response(200, json=None)
            row["upload_status"] = status
        return httpx.Response(200, json=row)


class FakeStorage:
    def __init__(self):
        self.objects = {}
        self.fail_upload = False
        self.fail_remove = False
        self.calls = []

    def ensure_private(self):
        self.calls.append("private")

    def upload(self, path, file, content_type):
        self.objects[path] = file.read_bytes()
        self.calls.append("upload")
        if self.fail_upload:
            raise httpx.ReadTimeout("sensitive-provider-error")

    def remove(self, path):
        self.calls.append("remove")
        if self.fail_remove:
            raise httpx.ReadTimeout("sensitive-provider-error")
        self.objects.pop(path, None)

    def download(self, path, expected_size):
        result = self.objects[path]
        assert len(result) == expected_size
        return result


def png():
    source = io.BytesIO()
    Image.new("RGB", (2, 2)).save(source, format="PNG")
    return source.getvalue()


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    get_supabase_settings.cache_clear()
    fake = ProofBackend()
    storage = FakeStorage()
    old = app.dependency_overrides.copy()
    with httpx.Client(transport=httpx.MockTransport(fake.handle)) as http:
        sdk = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http, auto_refresh_token=False, persist_session=False
            ),
        )
        for module in (
            "app.core.security",
            "app.repositories.accounts",
            "app.repositories.verifications",
        ):
            monkeypatch.setattr(module + ".get_supabase_client", lambda: sdk)
        app.dependency_overrides[get_verification_service] = lambda: VerificationService(
            VerificationRepository(), storage
        )
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            app.state.verification_settings = PrivateFileSettings(
                enabled=True,
                bucket="demo-proofs",
                ip_requests=100,
                ip_window_seconds=60,
                user_requests=100,
                user_window_seconds=60,
            )
            yield client, fake, storage
    app.dependency_overrides.clear()
    app.dependency_overrides.update(old)
    get_supabase_settings.cache_clear()


def create(client):
    response = client.post(ROOT, headers=AUTH)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload(client, case_id, data=None):
    return client.post(
        f"{ROOT}/{case_id}/documents",
        headers=AUTH,
        files={"file": ("untrusted.pdf", png() if data is None else data, "text/plain")},
    )


def test_owner_flow_private_metadata_and_download(api):
    client, fake, storage = api
    case_id = create(client)
    response = upload(client, case_id)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["detected_content_type"] == "image/png"
    assert not {"owner_id", "resource_id", "storage_path"} & row.keys()
    assert fake.transitions == ["ready"] and len(storage.objects) == 1
    response = client.get(f"{ROOT}/{case_id}/documents/{row['file_id']}/content", headers=AUTH)
    assert response.status_code == 200 and response.content == png()
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == 'attachment; filename="document.png"'
    assert client.post(f"{ROOT}/{case_id}/submit", headers=AUTH).json()["submission_count"] == 1


@pytest.mark.parametrize("data,expected", [(b"", 422), (b"fake pdf", 415)])
def test_invalid_file_never_calls_storage_or_reserves(api, data, expected):
    client, fake, storage = api
    case_id = create(client)
    assert upload(client, case_id, data).status_code == expected
    assert not fake.files and not storage.calls


@pytest.mark.parametrize("token,status", [("", 401), ("demo-other", 403), ("demo-owner", 403)])
def test_auth_role_boundary(api, token, status):
    client, fake, storage = api
    headers = {"Authorization": "Bearer " + token} if token else {}
    path = ROOT if token != "demo-owner" else "/api/v1/admin/verification-cases?type=identity"
    assert client.get(path, headers=headers).status_code == status
    assert not storage.calls


def test_owner_and_listing_binding_defense(api):
    client, fake, storage = api
    case_id = create(client)
    fake.roles["11000000-0000-4000-8000-000000000002"] = ["landlord"]
    response = client.get(f"{ROOT}/{case_id}", headers={"Authorization": "Bearer demo-other"})
    assert response.status_code == 404
    fake.cases[case_id]["id"] = str(uuid4())
    assert client.get(f"{ROOT}/{case_id}", headers=AUTH).status_code == 500
    assert not storage.calls


@pytest.mark.parametrize("failure", ["storage", "database"])
def test_partial_failure_blocks_metadata_then_removes_object(api, failure):
    client, fake, storage = api
    case_id = create(client)
    if failure == "storage":
        storage.fail_upload = True
    else:
        fake.fail_ready = True
    response = upload(client, case_id)
    assert response.status_code == 503, response.text
    assert fake.transitions[-2:] == ["cleanup_required", "discard"]
    assert not storage.objects and not fake.files
    assert "sensitive-provider-error" not in response.text


def test_failed_compensation_keeps_reconciliation_record(api, caplog):
    client, fake, storage = api
    case_id = create(client)
    storage.fail_upload = True
    storage.fail_remove = True
    # Earlier direct inspect_file tests disable logging (the validator normally runs in
    # a child). Explicitly scope logger state here; do not depend on suite ordering.
    previous = logging.root.manager.disable
    logging.disable(logging.NOTSET)
    try:
        assert upload(client, case_id).status_code == 503
    finally:
        logging.disable(previous)
    assert next(iter(fake.files.values()))["upload_status"] == "cleanup_required"
    assert "private_file_reconciliation_required" in caplog.text
    assert "sensitive-provider-error" not in caplog.text and "source.png" not in caplog.text


def test_feature_off_and_ip_quota_before_auth(api):
    client, fake, storage = api
    app.state.verification_settings = PrivateFileSettings()
    path = f"{ROOT}/{uuid4()}/documents"
    assert client.post(path, content=b"bad").status_code == 503
    app.state.verification_settings = PrivateFileSettings(
        enabled=True,
        bucket="demo-proofs",
        ip_requests=1,
        ip_window_seconds=60,
        user_requests=1,
        user_window_seconds=60,
    )
    assert client.post(path, content=b"bad").status_code == 401
    before = len(fake.requests)
    response = client.post(path, headers=AUTH, content=b"bad")
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
    assert response.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    UUID(response.json()["error"]["request_id"])
    assert len(fake.requests) == before and not storage.calls


def test_user_quota_before_multipart_and_role_metadata_not_trusted(api):
    client, fake, storage = api
    case_id = create(client)
    app.state.verification_settings = PrivateFileSettings(
        enabled=True,
        bucket="demo-proofs",
        ip_requests=100,
        ip_window_seconds=60,
        user_requests=1,
        user_window_seconds=60,
    )
    assert (
        client.post(f"{ROOT}/{case_id}/documents", headers=AUTH, content=b"bad").status_code == 415
    )
    assert upload(client, case_id).status_code == 429
    assert not storage.calls and not fake.files


@pytest.mark.parametrize(
    "values",
    [
        {"enabled": True},
        {"enabled": True, "bucket": "contracts"},
        {"enabled": True, "bucket": "demo-proofs", "ip_requests": 0},
        {"total_slots": 0},
    ],
)
def test_invalid_private_file_config(values):
    with pytest.raises(ValueError):
        PrivateFileSettings(**values)


def test_admin_decision_reason_and_private_response_validation(api):
    client, fake, _ = api
    case_id = create(client)
    path = f"/api/v1/admin/verification-cases/{case_id}/decision?type=identity"
    assert client.post(path, headers=ADMIN_AUTH, json={"decision": "rejected"}).status_code == 422
    assert (
        client.post(
            path, headers=ADMIN_AUTH, json={"decision": "verified", "owner_id": OWNER}
        ).status_code
        == 422
    )
    before = deepcopy(fake.cases[case_id])
    assert client.post(path, headers=ADMIN_AUTH, json={"decision": "verified"}).status_code == 200
    assert fake.cases[case_id] == before  # Fake transport does not claim SQL transition proof.
