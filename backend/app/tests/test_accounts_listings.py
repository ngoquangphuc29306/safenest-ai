"""HTTP plus the real pinned SDK over mocked HTTP. Does not execute SQL/RLS."""

import json
from copy import deepcopy
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from supabase import ClientOptions, create_client

from app.core.config import get_supabase_settings
from app.main import app

OWNER = "11000000-0000-4000-8000-000000000001"
OTHER = "11000000-0000-4000-8000-000000000002"
ADMIN = "11000000-0000-4000-8000-000000000003"
NOW = "2026-10-29T00:00:00Z"
AUTH = {"Authorization": "Bearer demo-owner"}
DRAFT = {
    "title": "[DEMO] Room",
    "address_line": "Private address",
    "province": "[DEMO]",
    "rent_vnd": 3000000,
    "deposit_vnd": None,
    "area_m2": "20.50",
    "availability": "available",
}


class FakeBackend:
    def __init__(self):
        self.roles = {OWNER: ["landlord"], OTHER: ["tenant"], ADMIN: ["admin"]}
        self.profiles = {
            u: {"user_id": u, "full_name": None, "phone": None, "phone_sharing_consent_at": None}
            for u in self.roles
        }
        self.listings = {}
        self.requests = []
        self.error = None

    def handle(self, request):
        self.requests.append(request)
        path = request.url.path
        if path == "/auth/v1/user":
            actor = {
                "Bearer demo-owner": OWNER,
                "Bearer demo-other": OTHER,
                "Bearer demo-admin": ADMIN,
            }.get(request.headers.get("authorization"))
            if actor is None:
                return httpx.Response(
                    401, json={"msg": "private-provider-error", "code": "bad_jwt"}
                )
            return httpx.Response(
                200,
                json={
                    "id": actor,
                    "role": "authenticated",
                    "aud": "authenticated",
                    "created_at": NOW,
                    "app_metadata": {},
                    "user_metadata": {"role": "admin"},
                },
            )
        assert request.headers["authorization"] == "Bearer fake-service-key"
        if self.error:
            if self.error == "network":
                raise httpx.ConnectError("private-provider-error", request=request)
            return self.fail(self.error)
        if path.endswith("/profiles"):
            actor = request.url.params["user_id"].removeprefix("eq.")
            return httpx.Response(200, json=[self.profiles[actor]])
        if path.endswith("/user_roles"):
            actor = request.url.params["user_id"].removeprefix("eq.")
            return httpx.Response(
                200, json=[{"user_id": actor, "role": role} for role in self.roles[actor]]
            )
        name = path.rsplit("/", 1)[-1]
        p = json.loads(request.content)
        actor = p["p_actor_id"]
        if name == "update_my_profile":
            patch = p["p_patch"]
            row = self.profiles[actor]
            if "phone" in patch and row["phone"] != patch["phone"]:
                row["phone_sharing_consent_at"] = None
            row.update({k: v for k, v in patch.items() if k in {"full_name", "phone"}})
            if "phone_sharing_consent" in patch:
                row["phone_sharing_consent_at"] = NOW if patch["phone_sharing_consent"] else None
            return httpx.Response(200, json=None)
        if name == "activate_my_role":
            assert p["p_role"] in {"tenant", "landlord"}
            if p["p_role"] not in self.roles[actor]:
                self.roles[actor].append(p["p_role"])
            return httpx.Response(200, json=None)
        if name == "create_my_listing":
            identifier = str(uuid4())
            listing = {
                "id": identifier,
                "landlord_id": actor,
                "landlord_visibility": "hidden",
                "current_public_version_id": None,
                "admin_blocked": False,
                "created_at": NOW,
                "versions": [self.version(p["p_content"], 1)],
            }
            self.listings[identifier] = listing
            return httpx.Response(200, json=listing)
        if name == "list_my_listings":
            rows = [
                listing for listing in self.listings.values() if listing["landlord_id"] == actor
            ]
            return httpx.Response(200, json=rows[p["p_offset"] : p["p_offset"] + p["p_limit"]])
        if name == "get_listing_moderation_queue":
            rows = [
                {
                    "id": v["id"],
                    "listing_id": listing["id"],
                    "version_number": v["version_number"],
                    "status": v["status"],
                    "title": v["title"],
                    "submitted_at": NOW,
                }
                for listing in self.listings.values()
                for v in listing["versions"]
                if v["status"] == p["p_status"]
            ]
            return httpx.Response(200, json=rows)
        if name == "get_listing_moderation_version":
            assert "admin" in self.roles[actor]
            for listing in self.listings.values():
                for version in listing["versions"]:
                    if version["id"] == p["p_version_id"]:
                        return httpx.Response(200, json=version)
            return self.fail("P0002")
        if name in {"moderate_listing_version", "set_listing_admin_block"}:
            assert "admin" in self.roles[actor]
            if name == "set_listing_admin_block":
                self.listings[p["p_listing_id"]]["admin_blocked"] = p["p_hidden"]
            else:
                for listing in self.listings.values():
                    for version in listing["versions"]:
                        if version["id"] == p["p_version_id"]:
                            version["status"] = (
                                "approved" if p["p_decision"] == "approved" else "rejected"
                            )
                            if version["status"] == "approved":
                                listing["current_public_version_id"] = version["id"]
            return httpx.Response(200, json=None)
        listing = self.listings.get(p["p_listing_id"])
        if not listing or listing["landlord_id"] != actor:
            return self.fail("P0002")
        if name == "list_my_listing_versions":
            rows = sorted(listing["versions"], key=lambda row: row["version_number"], reverse=True)
            return httpx.Response(200, json=rows[p["p_offset"] : p["p_offset"] + p["p_limit"]])
        if name == "create_my_listing_version":
            listing["versions"].append(self.version(p["p_content"], len(listing["versions"]) + 1))
        if name == "set_my_listing_visibility":
            listing["landlord_visibility"] = "visible" if p["p_visible"] else "hidden"
        if name in {"patch_my_listing_version", "submit_my_listing_version"}:
            version = next((v for v in listing["versions"] if v["id"] == p["p_version_id"]), None)
            if version is None:
                return self.fail("P0002")
            if version["status"] != "draft":
                return self.fail("23514")
            if name == "patch_my_listing_version":
                merged = {**version, **p["p_patch"]}
                if (merged.get("latitude") is None) != (merged.get("longitude") is None):
                    return self.fail("22023")  # Migration 0013 validates merged NEW in SQL.
                version.update(p["p_patch"])
            else:
                version["status"] = "pending_review"
        return httpx.Response(200, json=listing)

    @staticmethod
    def version(content, number):
        return {
            "id": str(uuid4()),
            "version_number": number,
            "status": "draft",
            "description": "",
            "amenities": [],
            "images": [],
            "costs": [],
            "storage_path": "private-object-path",
            **deepcopy(content),
        }

    @staticmethod
    def fail(code):
        return httpx.Response(
            400,
            json={
                "code": code,
                "message": "private-provider-error",
                "details": "private-object-path",
                "hint": "private-provider-error",
            },
        )


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service-key")
    get_supabase_settings.cache_clear()
    fake = FakeBackend()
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
            "app.repositories.listings",
        ):
            monkeypatch.setattr(module + ".get_supabase_client", lambda: sdk)
        with TestClient(app) as client:
            yield client, fake
    get_supabase_settings.cache_clear()


@pytest.mark.parametrize("initial,patch,expected", [
    ({}, {"latitude": 10}, 422),
    ({}, {"longitude": 106}, 422),
    ({}, {"latitude": 10, "longitude": 106}, 200),
    ({"latitude": 10, "longitude": 106}, {"latitude": 11}, 200),
    ({"latitude": 10, "longitude": 106}, {"longitude": 107}, 200),
    ({"latitude": 10, "longitude": 106}, {"latitude": None}, 422),
    ({"latitude": 10, "longitude": 106}, {"longitude": None}, 422),
    ({"latitude": 10, "longitude": 106}, {"latitude": None, "longitude": None}, 200),
    ({"latitude": 10, "longitude": 106}, {"title": "[DEMO] changed"}, 200),
])
def test_coordinate_patch_uses_merged_snapshot_without_service_read(api, initial, patch, expected):
    client, fake = api
    listing = client.post("/api/v1/landlord/listings", json={**DRAFT, **initial}, headers=AUTH).json()
    identifier = listing["id"]
    version_id = listing["versions"][0]["id"]
    before = deepcopy(fake.listings[identifier])
    fake.requests.clear()
    response = client.patch(f"/api/v1/landlord/listings/{identifier}/versions/{version_id}",
                            headers=AUTH, json=patch)
    assert response.status_code == expected
    rpc = [r for r in fake.requests if "/rest/v1/rpc/" in r.url.path]
    assert len(rpc) == 1 and rpc[0].url.path.endswith("/patch_my_listing_version")
    sent = json.loads(rpc[0].content)["p_patch"]
    assert set(sent) == set(patch)  # Omitted is distinct from explicit null.
    for key, value in patch.items():
        if key in {"latitude", "longitude"} and value is not None:
            assert Decimal(sent[key]) == Decimal(value)
        else:
            assert sent[key] == value
    if expected == 422:
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert response.json()["error"]["request_id"]
        assert "private-provider-error" not in response.text
        assert fake.listings[identifier] == before
    else:
        row = response.json()["versions"][0]
        assert (row.get("latitude") is None) == (row.get("longitude") is None)


def create(client):
    response = client.post("/api/v1/landlord/listings", json=DRAFT, headers=AUTH)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    "path", ["/api/v1/me", "/api/v1/landlord/listings", "/api/v1/admin/listing-versions"]
)
def test_missing_auth(api, path):
    client, _ = api
    response = client.get(path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_roles_are_database_authority_not_user_metadata(api):
    client, fake = api
    response = client.get("/api/v1/me", headers=AUTH)
    assert response.json()["roles"] == ["landlord"]
    assert client.get("/api/v1/admin/listing-versions", headers=AUTH).status_code == 403
    assert (
        client.get(
            "/api/v1/landlord/listings", headers={"Authorization": "Bearer demo-admin"}
        ).status_code
        == 403
    )
    assert fake.roles[OWNER] == ["landlord"]


@pytest.mark.parametrize(
    "payload", [{"role": "admin"}, {"role": "landlord", "user_id": OTHER}, {"role": "bogus"}]
)
def test_cannot_escalate_role_or_choose_owner(api, payload):
    client, fake = api
    assert client.post("/api/v1/me/roles", json=payload, headers=AUTH).status_code == 422
    assert "admin" not in fake.roles[OWNER]


def test_activate_role_is_repeatable_and_actor_scoped(api):
    client, fake = api
    for _ in range(2):
        response = client.post("/api/v1/me/roles", json={"role": "tenant"}, headers=AUTH)
        assert response.status_code == 200
    assert fake.roles[OWNER] == ["landlord", "tenant"]
    calls = [
        json.loads(r.content) for r in fake.requests if r.url.path.endswith("/activate_my_role")
    ]
    assert all(p == {"p_actor_id": OWNER, "p_role": "tenant"} for p in calls)


def test_profile_patch_uses_server_consent_and_resets_on_phone_change(api):
    client, fake = api
    response = client.patch(
        "/api/v1/me", json={"phone": "0900000000", "phone_sharing_consent": True}, headers=AUTH
    )
    assert response.status_code == 200
    assert response.json()["phone_sharing_consent_at"] is not None
    response = client.patch("/api/v1/me", json={"phone": "0900000001"}, headers=AUTH)
    assert response.json()["phone_sharing_consent_at"] is None
    assert fake.profiles[OTHER]["phone"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {"roles": ["admin"]},
        {"user_id": OTHER},
        {"phone": "javascript:bad"},
        {"phone_sharing_consent_at": NOW},
        {"phone_sharing_consent": "true"},
    ],
)
def test_profile_rejects_unapproved_fields(api, payload):
    client, _ = api
    assert client.patch("/api/v1/me", json=payload, headers=AUTH).status_code == 422


def test_listing_draft_submit_immutable_new_version_and_privacy(api):
    client, fake = api
    listing = create(client)
    identifier = listing["id"]
    version = listing["versions"][0]["id"]
    assert listing["landlord_visibility"] == "hidden"
    assert "private-object-path" not in json.dumps(listing)
    assert "landlord_id" not in listing
    url = f"/api/v1/landlord/listings/{identifier}/versions/{version}"
    patch = {
        "deposit_vnd": None,
        "costs": [{"cost_type": "water", "disclosure_status": "unknown", "amount_vnd": None}],
    }
    assert client.patch(url, json=patch, headers=AUTH).status_code == 200
    assert client.post(url + "/submit", headers=AUTH).status_code == 200
    assert client.patch(url, json={"title": "new"}, headers=AUTH).status_code == 409
    assert client.post(url + "/submit", headers=AUTH).status_code == 409
    response = client.post(
        f"/api/v1/landlord/listings/{identifier}/versions", json=DRAFT, headers=AUTH
    )
    assert response.status_code == 201
    assert len(fake.listings[identifier]["versions"]) == 2


def test_listing_ownership_hidden_and_admin_block_are_separate(api):
    client, fake = api
    listing = create(client)
    identifier = listing["id"]
    fake.roles[OTHER] = ["landlord"]
    for suffix, method in [("", "get"), ("/show", "post"), ("/hide", "post")]:
        response = getattr(client, method)(
            f"/api/v1/landlord/listings/{identifier}" + suffix,
            headers={"Authorization": "Bearer demo-other"},
        )
        assert response.status_code == 404
    fake.listings[identifier]["admin_blocked"] = True
    response = client.post(f"/api/v1/landlord/listings/{identifier}/show", headers=AUTH)
    assert response.json()["admin_blocked"] is True
    assert response.json()["landlord_visibility"] == "visible"


@pytest.mark.parametrize(
    "extra",
    [
        {"landlord_id": OTHER},
        {"status": "approved"},
        {"current_public_version_id": str(uuid4())},
        {"rent_vnd": -1},
        {"area_m2": 0},
        {"latitude": 10},
        {"costs": [{"cost_type": "water", "disclosure_status": "unknown", "amount_vnd": 0}]},
        {"images": [{"storage_path": "other/source.jpg", "display_order": 0}]},
    ],
)
def test_listing_rejects_authority_fields_and_invalid_costs(api, extra):
    client, fake = api
    assert (
        client.post("/api/v1/landlord/listings", json={**DRAFT, **extra}, headers=AUTH).status_code
        == 422
    )
    assert not fake.listings


@pytest.mark.parametrize("new_version", [False, True], ids=["create-listing", "new-version"])
@pytest.mark.parametrize("count,expected", [(20, 201), (21, 422)])
def test_listing_post_amenities_limit(api, new_version, count, expected):
    client, fake = api
    path = "/api/v1/landlord/listings"
    if new_version:
        listing = create(client)
        path += f"/{listing['id']}/versions"
    before = deepcopy(fake.listings)
    requests_before = len(fake.requests)
    amenities = [f"amenity {i}" for i in range(count)]
    response = client.post(path, json={**DRAFT, "amenities": amenities}, headers=AUTH)
    assert response.status_code == expected
    if expected == 201:
        assert response.json()["versions"][-1]["amenities"] == amenities
    else:
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        UUID(response.json()["error"]["request_id"])
        assert fake.listings == before
        assert not any("/rpc/" in r.url.path for r in fake.requests[requests_before:])


@pytest.mark.parametrize("count,expected", [(0, 200), (20, 200), (21, 422)])
def test_listing_patch_amenities_limit(api, count, expected):
    client, fake = api
    listing = create(client)
    path = f"/api/v1/landlord/listings/{listing['id']}/versions/{listing['versions'][0]['id']}"
    before = deepcopy(fake.listings)
    requests_before = len(fake.requests)
    amenities = [f"amenity {i}" for i in range(count)]
    response = client.patch(path, json={"amenities": amenities}, headers=AUTH)
    assert response.status_code == expected
    if expected == 200:
        assert response.json()["versions"][0]["amenities"] == amenities
        writes = [
            json.loads(r.content) for r in fake.requests[requests_before:]
            if r.url.path.endswith("/patch_my_listing_version")
        ]
        assert len(writes) == 1 and writes[0]["p_patch"] == {"amenities": amenities}
    else:
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        UUID(response.json()["error"]["request_id"])
        assert fake.listings == before
        assert not any("/rpc/" in r.url.path for r in fake.requests[requests_before:])


def test_listing_patch_without_amenities_preserves_existing_value(api):
    client, fake = api
    amenities = [f"amenity {i}" for i in range(20)]
    listing = client.post(
        "/api/v1/landlord/listings", json={**DRAFT, "amenities": amenities}, headers=AUTH
    ).json()
    path = f"/api/v1/landlord/listings/{listing['id']}/versions/{listing['versions'][0]['id']}"
    response = client.patch(path, json={"title": "[DEMO] Updated title"}, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["versions"][0]["amenities"] == amenities
    writes = [
        json.loads(r.content) for r in fake.requests
        if r.url.path.endswith("/patch_my_listing_version")
    ]
    assert writes[-1]["p_patch"] == {"title": "[DEMO] Updated title"}


def test_listing_pagination_limit_and_offset(api):
    client, _ = api
    for _ in range(3):
        create(client)
    response = client.get("/api/v1/landlord/listings?limit=1&offset=1", headers=AUTH)
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert response.json()["has_more"] is True
    assert client.get("/api/v1/landlord/listings?limit=101", headers=AUTH).status_code == 422
    assert "versions" not in response.json()["items"][0]


def test_listing_version_pagination_owner_and_response_whitelist(api):
    client, fake = api
    listing = create(client)
    for _ in range(2):
        assert (
            client.post(
                f"/api/v1/landlord/listings/{listing['id']}/versions", json=DRAFT, headers=AUTH
            ).status_code
            == 201
        )
    path = f"/api/v1/landlord/listings/{listing['id']}/versions"
    response = client.get(path + "?limit=1&offset=1", headers=AUTH)
    assert response.status_code == 200
    page = response.json()
    assert page["has_more"] is True and page["items"][0]["version_number"] == 2
    assert "storage_path" not in response.text and "private-object-path" not in response.text
    assert client.get(path + "?limit=101", headers=AUTH).status_code == 422
    fake.roles[OTHER] = ["landlord"]
    assert client.get(path, headers={"Authorization": "Bearer demo-other"}).status_code == 404


@pytest.mark.parametrize("decision", ["rejected", "needs_more_info"])
def test_admin_reason_required_and_role_checked(api, decision):
    client, _ = api
    listing = create(client)
    version = listing["versions"][0]["id"]
    url = f"/api/v1/admin/listing-versions/{version}/moderation"
    assert client.post(url, json={"decision": "approved"}, headers=AUTH).status_code == 403
    assert (
        client.post(
            url, json={"decision": decision}, headers={"Authorization": "Bearer demo-admin"}
        ).status_code
        == 422
    )


def test_admin_moderation_and_emergency_block_calls_verified_actor(api):
    client, fake = api
    listing = create(client)
    identifier = listing["id"]
    version = listing["versions"][0]["id"]
    client.post(f"/api/v1/landlord/listings/{identifier}/versions/{version}/submit", headers=AUTH)
    admin = {"Authorization": "Bearer demo-admin"}
    assert len(client.get("/api/v1/admin/listing-versions", headers=admin).json()["items"]) == 1
    assert (
        client.post(
            f"/api/v1/admin/listing-versions/{version}/moderation",
            json={"decision": "approved"},
            headers=admin,
        ).status_code
        == 204
    )
    for action in ("emergency-hide", "emergency-unhide"):
        assert (
            client.post(
                f"/api/v1/admin/listings/{identifier}/{action}",
                json={"reason": "[DEMO] moderation"},
                headers=admin,
            ).status_code
            == 204
        )
    calls = [
        json.loads(r.content)
        for r in fake.requests
        if r.url.path.endswith("/set_listing_admin_block")
    ]
    assert all(p["p_actor_id"] == ADMIN for p in calls)


@pytest.mark.parametrize(
    "error,status",
    [("network", 503), ("42501", 403), ("P0002", 404), ("23514", 409), ("XX000", 500)],
)
def test_database_failures_are_safe_and_not_empty_success(api, error, status):
    client, fake = api
    fake.error = error
    response = client.get("/api/v1/landlord/listings", headers=AUTH)
    assert response.status_code == status
    assert "private-provider-error" not in response.text
    assert "private-object-path" not in response.text
    UUID(response.json()["error"]["request_id"])


@pytest.mark.parametrize("amount", [True, 3.5, "3000000"])
def test_vnd_write_requires_an_exact_json_integer(api, amount):
    client, _ = api
    response = client.post(
        "/api/v1/landlord/listings", json={**DRAFT, "rent_vnd": amount}, headers=AUTH
    )
    assert response.status_code == 422


def test_wrong_listing_identity_in_repository_response_fails_closed(api, monkeypatch):
    client, fake = api
    listing = create(client)
    wrong = {**fake.listings[listing["id"]], "id": str(uuid4())}
    monkeypatch.setattr(
        "app.repositories.listings.ListingRepository.get_owned", lambda *args: wrong
    )
    response = client.get(f"/api/v1/landlord/listings/{listing['id']}", headers=AUTH)
    assert response.status_code == 500
    assert "Private address" not in response.text


def test_admin_can_inspect_snapshot_but_landlord_cannot_use_admin_detail(api):
    client, _ = api
    listing = create(client)
    version = listing["versions"][0]["id"]
    url = f"/api/v1/admin/listing-versions/{version}"
    assert client.get(url, headers=AUTH).status_code == 403
    response = client.get(url, headers={"Authorization": "Bearer demo-admin"})
    assert response.status_code == 200
    assert response.json()["address_line"] == "Private address"
    assert "private-object-path" not in response.text
