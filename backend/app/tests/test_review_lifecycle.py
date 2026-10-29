"""Real HTTP/SDK with a fake transactional RPC server; NOT PostgreSQL/RLS proof."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from supabase import ClientOptions, create_client

from app.core.config import get_supabase_settings
from app.core.review_config import ReviewSettings
from app.main import app
from app.tests.test_accounts_listings import AUTH, NOW, OTHER, OWNER, FakeBackend

CONTRACT = "41000000-0000-4000-8000-000000000001"
OTHER_CONTRACT = "41000000-0000-4000-8000-000000000002"


class LifecycleBackend(FakeBackend):
    def __init__(self):
        super().__init__()
        self.contracts = {
            identifier: {
                "contract_id": identifier,
                "owner_id": owner,
                "original_filename": "[DEMO].jpg",
                "detected_content_type": "image/jpeg",
                "size_bytes": 3,
                "deletion_status": "active",
                "created_at": NOW,
                "storage_path": "private-object-path",
            }
            for identifier, owner in [(CONTRACT, OWNER), (OTHER_CONTRACT, OTHER)]
        }
        self.reviews = {}
        self.keys = {}
        self.deletions = {}
        self.lock = Lock()
        self.auth_calls = 0

    def handle(self, request):
        if request.url.path == "/auth/v1/user":
            self.auth_calls += 1
        name = request.url.path.rsplit("/", 1)[-1]
        if name not in {
            "get_my_contract",
            "list_my_contracts",
            "create_contract_review",
            "get_my_review",
            "request_contract_deletion",
            "get_my_deletion_request",
            "list_my_contract_reviews",
        }:
            return super().handle(request)
        self.requests.append(request)
        assert request.headers["authorization"] == "Bearer fake-service-key"
        if self.error:
            if self.error == "network":
                raise httpx.ReadTimeout("private-provider-error", request=request)
            return self.fail(self.error)
        with self.lock:
            return self.rpc(name, json.loads(request.content))

    def accessible(self, actor, contract):
        row = self.contracts.get(contract)
        return (
            row if row and row["owner_id"] == actor and row["deletion_status"] == "active" else None
        )

    def rpc(self, name, p):
        actor = p["p_actor_id"]
        identifier = p.get("p_contract_id")
        if name == "list_my_contracts":
            rows = [c for c in self.contracts.values() if self.accessible(actor, c["contract_id"])]
            return httpx.Response(200, json=rows[p["p_offset"] : p["p_offset"] + p["p_limit"]])
        if name == "get_my_deletion_request":
            data = self.deletions.get(p["p_deletion_id"])
            if data is None or data["owner_id"] != actor:
                return self.fail("P0002")
            return httpx.Response(200, json={k: v for k, v in data.items() if k != "owner_id"})
        if name == "get_my_review":
            review = self.reviews.get(p["p_review_id"])
            if (
                review is None
                or review["owner_id"] != actor
                or not self.accessible(actor, review["contract_id"])
            ):
                return self.fail("P0002")
            return httpx.Response(200, json=self.public_review(review))
        row = self.accessible(actor, identifier)
        if name == "request_contract_deletion":
            previous = next(
                (
                    d
                    for d in self.deletions.values()
                    if d["owner_id"] == actor
                    and d.get("deletion_request_id") == self.keys.get(("delete", identifier, actor))
                ),
                None,
            )
            if previous:
                return httpx.Response(200, json=previous["deletion_request_id"])
        if row is None:
            return self.fail("P0002")
        if name == "get_my_contract":
            return httpx.Response(200, json=row)
        if name == "list_my_contract_reviews":
            rows = [
                self.public_review(r)
                for r in self.reviews.values()
                if r["owner_id"] == actor and r["contract_id"] == identifier
            ]
            return httpx.Response(200, json=rows[p["p_offset"] : p["p_offset"] + p["p_limit"]])
        if name == "request_contract_deletion":
            deletion_id = str(uuid4())
            row["deletion_status"] = "deletion_requested"
            self.deletions[deletion_id] = {
                "deletion_request_id": deletion_id,
                "owner_id": actor,
                "status": "accepted",
                "accepted_at": NOW,
                "completed_at": None,
                "error_code": None,
            }
            self.keys[("delete", identifier, actor)] = deletion_id
            return httpx.Response(200, json=deletion_id)
        key = (actor, p["p_key_hash"])
        assert len(p["p_key_hash"]) == len(p["p_fingerprint"]) == 64
        old = self.keys.get(key)
        if old:
            if old[0] != p["p_fingerprint"]:
                return self.fail("SN001")
            return httpx.Response(
                200, json={"created": False, "review": self.public_review(self.reviews[old[1]])}
            )
        review_id = str(uuid4())
        review = {
            "review_id": review_id,
            "contract_id": identifier,
            "owner_id": actor,
            "status": "queued",
            "error_code": None,
            "created_at": NOW,
            "started_at": None,
            "completed_at": None,
            "report": None,
        }
        self.reviews[review_id] = review
        self.keys[key] = (p["p_fingerprint"], review_id)
        return httpx.Response(200, json={"created": True, "review": self.public_review(review)})

    @staticmethod
    def public_review(review):
        return {k: v for k, v in review.items() if k != "owner_id"}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    monkeypatch.setenv("MVP_REVIEW_API_ENABLED", "true")
    monkeypatch.setenv("REVIEW_CORPUS_VERSION", "demo-corpus-v1")
    for name, value in {
        "IP_REQUESTS": 60,
        "IP_WINDOW_SECONDS": 60,
        "USER_REQUESTS": 100,
        "USER_WINDOW_SECONDS": 60,
    }.items():
        monkeypatch.setenv("REVIEW_" + name, str(value))
    get_supabase_settings.cache_clear()
    fake = LifecycleBackend()
    with httpx.Client(transport=httpx.MockTransport(fake.handle)) as http:
        sdk = create_client(
            "https://example.supabase.co",
            "fake-service-key",
            options=ClientOptions(
                httpx_client=http, auto_refresh_token=False, persist_session=False
            ),
        )
        monkeypatch.setattr("app.core.security.get_supabase_client", lambda: sdk)
        monkeypatch.setattr("app.repositories.reviews.get_supabase_client", lambda: sdk)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            yield client, fake
    get_supabase_settings.cache_clear()


def create(client, *, contract=CONTRACT, key=None, auth=AUTH):
    return client.post(
        f"/api/v1/contracts/{contract}/reviews",
        json={},
        headers={**auth, "Idempotency-Key": str(key or uuid4())},
    )


def test_create_replay_current_state_and_one_rpc_per_request(api):
    client, fake = api
    key = uuid4()
    first = create(client, key=key)
    assert first.status_code == 202
    review_id = first.json()["review_id"]
    assert first.headers["location"] == f"/api/v1/reviews/{review_id}"
    fake.reviews[review_id].update(status="failed", error_code="PIPELINE_ERROR", completed_at=NOW)
    second = create(client, key=key)
    assert second.status_code == 200
    assert second.json()["review_id"] == review_id
    assert second.json()["status"] == "failed"
    assert len(fake.reviews) == 1
    payloads = [
        json.loads(r.content)
        for r in fake.requests
        if r.url.path.endswith("/create_contract_review")
    ]
    assert len(payloads) == 2 and all(p["p_actor_id"] == OWNER for p in payloads)
    assert payloads[0]["p_key_hash"] == hashlib.sha256(str(key).encode()).hexdigest()
    assert str(key) not in json.dumps(payloads)


def test_same_key_different_contract_conflicts_and_new_key_is_explicit_rerun(api):
    client, fake = api
    fake.contracts[OTHER_CONTRACT]["owner_id"] = OWNER
    key = uuid4()
    assert create(client, key=key).status_code == 202
    conflict = create(client, key=key, contract=OTHER_CONTRACT)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert create(client).status_code == 202
    assert len(fake.reviews) == 2


def test_concurrent_retry_http_uses_same_atomic_rpc(api):
    client, fake = api
    key = uuid4()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: create(client, key=key), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 202]
    assert len({r.json()["review_id"] for r in responses}) == 1
    assert len(fake.reviews) == 1


@pytest.mark.parametrize("auth", [{}, {"Authorization": "Bearer bad-token"}])
def test_missing_or_bad_auth_no_review_write(api, auth):
    client, fake = api
    assert create(client, auth=auth).status_code == 401
    assert not fake.reviews


@pytest.mark.parametrize(
    "payload", [{"owner_id": OTHER}, {"corpus_version": "other"}, {"model": "fake"}, []]
)
def test_review_create_cannot_choose_authority_fields(api, payload):
    client, fake = api
    response = client.post(
        f"/api/v1/contracts/{CONTRACT}/reviews",
        json=payload,
        headers={**AUTH, "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 422
    assert not fake.reviews


@pytest.mark.parametrize("key", [None, "abc", "00000000-0000-0000-0000-000000000000"])
def test_idempotency_key_required_and_prototype_format_checked(api, key):
    client, fake = api
    headers = dict(AUTH)
    if key is not None:
        headers["Idempotency-Key"] = key
    assert (
        client.post(f"/api/v1/contracts/{CONTRACT}/reviews", json={}, headers=headers).status_code
        == 422
    )
    assert not fake.reviews


@pytest.mark.parametrize("token", ["demo-other", "demo-admin"])
def test_idor_admin_is_not_contract_owner(api, token):
    client, _ = api
    review_id = create(client).json()["review_id"]
    auth = {"Authorization": "Bearer " + token}
    for path in [
        f"/api/v1/contracts/{CONTRACT}",
        f"/api/v1/reviews/{review_id}",
        f"/api/v1/contracts/{CONTRACT}/reviews",
    ]:
        assert client.get(path, headers=auth).status_code == 404
    assert client.delete(f"/api/v1/contracts/{CONTRACT}", headers=auth).status_code == 404
    assert create(client, auth=auth).status_code == 404


def test_deletion_immediately_blocks_reads_history_and_new_work_before_cleanup(api):
    client, fake = api
    review_id = create(client).json()["review_id"]
    response = client.delete(f"/api/v1/contracts/{CONTRACT}", headers=AUTH)
    assert response.status_code == 202
    deletion_id = response.json()["deletion_request_id"]
    assert fake.contracts[CONTRACT]["storage_path"]  # Physical cleanup has NOT happened.
    for path in [
        f"/api/v1/contracts/{CONTRACT}",
        f"/api/v1/reviews/{review_id}",
        f"/api/v1/contracts/{CONTRACT}/reviews",
    ]:
        assert client.get(path, headers=AUTH).status_code == 404
    assert create(client).status_code == 404
    assert (
        client.get(f"/api/v1/deletion-requests/{deletion_id}", headers=AUTH).json()["status"]
        == "accepted"
    )
    assert (
        client.get(
            f"/api/v1/deletion-requests/{deletion_id}",
            headers={"Authorization": "Bearer demo-other"},
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/contracts/{CONTRACT}", headers=AUTH).json()["deletion_request_id"]
        == deletion_id
    )


def test_contract_list_metadata_and_history_are_bounded_and_private(api):
    client, _ = api
    for _ in range(3):
        create(client)
    response = client.get("/api/v1/contracts", headers=AUTH)
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert "owner_id" not in response.text and "private-object-path" not in response.text
    response = client.get(f"/api/v1/contracts/{CONTRACT}/reviews?limit=1&offset=1", headers=AUTH)
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert response.json()["has_more"] is True


def test_failed_review_is_http_200_business_state(api):
    client, fake = api
    review_id = create(client).json()["review_id"]
    fake.reviews[review_id].update(
        status="failed", error_code="SCHEMA_VALIDATION_FAILED", completed_at=NOW
    )
    response = client.get(f"/api/v1/reviews/{review_id}", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["report"] is None
    assert response.json()["error_code"] == "SCHEMA_VALIDATION_FAILED"


def test_ip_limit_precedes_auth_and_user_limit_has_retry_after(api):
    client, fake = api
    app.state.review_settings = ReviewSettings(
        enabled=True,
        corpus_version="demo",
        ip_requests=1,
        ip_window_seconds=60,
        user_requests=10,
        user_window_seconds=60,
    )
    assert create(client).status_code == 202
    before = fake.auth_calls
    response = create(client)
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
    assert fake.auth_calls == before
    UUID(response.json()["error"]["request_id"])


def test_user_limit_is_independent_of_upload_slots(api):
    client, _ = api
    app.state.review_settings = ReviewSettings(
        enabled=True,
        corpus_version="demo",
        ip_requests=60,
        ip_window_seconds=60,
        user_requests=1,
        user_window_seconds=60,
    )
    assert create(client).status_code == 202
    response = create(client)
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
    assert not app.state.rate_limiter._leases


@pytest.mark.parametrize("error,status", [("network", 503), ("XX000", 500)])
def test_database_error_is_safe_not_404_or_empty(api, error, status):
    client, fake = api
    fake.error = error
    response = create(client)
    assert response.status_code == status
    assert "private-provider-error" not in response.text


def test_feature_off_is_explicit_not_fake_success(api):
    client, _ = api
    app.state.review_settings = ReviewSettings()
    assert create(client).status_code == 503


def test_enabled_review_requires_explicit_policy_and_valid_worker_lease():
    with pytest.raises(ValueError):
        ReviewSettings(enabled=True, corpus_version="demo")
    with pytest.raises(ValueError):
        ReviewSettings(lease_seconds=60, ai_timeout_seconds=60)
